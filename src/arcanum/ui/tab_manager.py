"""Gestionnaire d'onglets flexible d'Arcanum (mode horizontal/vertical + îlots d'onglets)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.storage import SessionTab
from arcanum.core.workspaces import WORKSPACE_COLOR_PALETTE
from arcanum.themes.manager import Theme
from arcanum.ui.icons import make_icon
from arcanum.ui.web_view import ArcanumWebView
from arcanum.ui.webview2_view import ArcanumWebView2, is_webview2_available


@dataclass
class TabGroup:
    """Îlot / groupe d'onglets coloré et rétractable (façon Opera Tab Islands)."""

    id: str
    name: str
    color: str
    collapsed: bool = False


class _TabGroupDialog(QDialog):
    """Petit dialogue pour créer ou renommer un îlot d'onglets."""

    def __init__(self, *, existing: TabGroup | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            "Modifier l'îlot d'onglets" if existing else "Nouvel îlot / groupe d'onglets"
        )
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(existing.name if existing else "", self)
        self.name_edit.setPlaceholderText("Ex: Recherche, Docs, Vidéos...")
        form.addRow("Nom de l'îlot :", self.name_edit)

        self.color_combo = QComboBox(self)
        for label, hex_code in WORKSPACE_COLOR_PALETTE:
            self.color_combo.addItem(f"{label} ({hex_code})", hex_code)
        if existing:
            idx = self.color_combo.findData(existing.color)
            if idx >= 0:
                self.color_combo.setCurrentIndex(idx)
        form.addRow("Couleur :", self.color_combo)
        layout.addLayout(form)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel_btn = QPushButton("Annuler", self)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        ok_btn = QPushButton("Valider", self)
        ok_btn.setProperty("accent", True)
        ok_btn.clicked.connect(self.accept)
        footer.addWidget(ok_btn)
        layout.addLayout(footer)

    def values(self) -> tuple[str, str]:
        name = self.name_edit.text().strip() or "Îlot"
        color = str(self.color_combo.currentData() or "#6366F1")
        return name, color


class _ArcanumTabBar(QTabBar):
    """QTabBar personnalisé qui centre au pixel près le bouton X de chaque onglet."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setExpanding(False)
        self.setMovable(True)
        self.setTabsClosable(False)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setDocumentMode(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._pinned_flags: list[bool] = []

    def set_pinned_flags(self, flags: list[bool]) -> None:
        """Indique quels onglets (par indice visible) sont épinglés donc compacts."""
        self._pinned_flags = list(flags)

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802 (Qt API)
        base = super().tabSizeHint(index)
        if 0 <= index < len(self._pinned_flags) and self._pinned_flags[index]:
            return QSize(48, base.height())
        return base

    def reposition_close_buttons(self) -> None:
        """Aligne chaque bouton de fermeture X au centre vertical et à 8 px du bord droit."""
        for idx in range(self.count()):
            if idx < len(self._pinned_flags) and self._pinned_flags[idx]:
                icon_btn = self.tabButton(idx, QTabBar.ButtonPosition.LeftSide)
                if icon_btn is not None:
                    prect = self.tabRect(idx)
                    px = prect.x() + (prect.width() - icon_btn.width()) // 2
                    py = prect.y() + (prect.height() - icon_btn.height()) // 2
                    if icon_btn.x() != px or icon_btn.y() != py:
                        icon_btn.move(px, py)
                continue
            btn = self.tabButton(idx, QTabBar.ButtonPosition.RightSide)
            if btn is None:
                continue
            rect = self.tabRect(idx)
            bw, bh = btn.width(), btn.height()
            # Tenir compte de la marge droite (2 px) du QTabBar::tab
            x = rect.x() + rect.width() - bw - 8
            y = rect.y() + (rect.height() - bh) // 2
            if btn.x() != x or btn.y() != y:
                btn.move(x, y)

    def tabInserted(self, index: int) -> None:  # noqa: N802 (Qt API)
        super().tabInserted(index)
        self.reposition_close_buttons()

    def tabRemoved(self, index: int) -> None:  # noqa: N802 (Qt API)
        super().tabRemoved(index)
        self.reposition_close_buttons()

    def tabLayoutChange(self) -> None:  # noqa: N802 (Qt API)
        super().tabLayoutChange()
        self.reposition_close_buttons()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self.reposition_close_buttons()


class TabManager(QWidget):
    """Orchestre les onglets d'un espace : mode horizontal/vertical + îlots d'onglets."""

    current_view_changed = Signal(object)  # ArcanumWebView | None
    tab_created = Signal(object)  # ArcanumWebView
    tab_closed = Signal(str)  # closed URL
    all_tabs_closed = Signal()

    def __init__(
        self,
        profile: QWebEngineProfile,
        *,
        workspace_id: str = "personal",
        default_zoom: float = 1.0,
        javascript_enabled: bool = True,
        smooth_scrolling: bool = True,
        webgl_enabled: bool = True,
        webgl_policy: Callable[[str], bool] | None = None,
        password_manager_enabled: bool = False,
        tab_position: str = "top",
        on_new_tab_url: Callable[[], str] | None = None,
        internal_html_provider: Callable[[str], str] | None = None,
        blocker: Any = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.profile = profile
        self.workspace_id = workspace_id
        self.default_zoom = default_zoom
        self.javascript_enabled = javascript_enabled
        self.smooth_scrolling = smooth_scrolling
        self.webgl_enabled = webgl_enabled
        self.webgl_policy = webgl_policy
        self.password_manager_enabled = password_manager_enabled
        self._tab_position = tab_position if tab_position in ("top", "left") else "top"
        self._on_new_tab_url = on_new_tab_url or (lambda: "arcanum://newtab")
        self._internal_html_provider = internal_html_provider
        self._blocker = blocker

        self._views: list[ArcanumWebView] = []
        self._visible_views: list[ArcanumWebView] = []
        self._groups: dict[str, TabGroup] = {}
        self._closed_history: list[str] = []
        self._syncing = False
        self._theme: Theme | None = None

        self._build_ui()
        self.set_tab_position(self._tab_position)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Barre d'îlots / groupes d'onglets (affichée dès qu'au moins 1 îlot existe) ---
        self.islands_bar = QWidget(self)
        self.islands_bar.setObjectName("IslandsBar")
        self.islands_layout = QHBoxLayout(self.islands_bar)
        self.islands_layout.setContentsMargins(8, 3, 8, 3)
        self.islands_layout.setSpacing(6)
        self.islands_bar.setVisible(False)
        root.addWidget(self.islands_bar)

        # --- Bandeau horizontal (mode "top") ---
        self.top_strip = QWidget(self)
        top_layout = QHBoxLayout(self.top_strip)
        top_layout.setContentsMargins(6, 2, 6, 0)
        top_layout.setSpacing(4)

        self.tab_bar = _ArcanumTabBar(self.top_strip)
        self.tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tab_bar.currentChanged.connect(self._on_top_tab_changed)
        self.tab_bar.tabMoved.connect(self._on_top_tab_moved)
        self.tab_bar.customContextMenuRequested.connect(self._show_top_tab_context_menu)
        top_layout.addWidget(self.tab_bar, 0, Qt.AlignmentFlag.AlignVCenter)

        self.top_new_tab_btn = QToolButton(self.top_strip)
        self.top_new_tab_btn.setObjectName("NewTabButton")
        self.top_new_tab_btn.setFixedSize(28, 28)
        self.top_new_tab_btn.setToolTip("Nouvel onglet (Ctrl+T)")
        self.top_new_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.top_new_tab_btn.clicked.connect(lambda: self.add_tab(self._on_new_tab_url()))
        top_layout.addWidget(self.top_new_tab_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        top_layout.addStretch(1)

        root.addWidget(self.top_strip)

        # --- Corps : panneau vertical optionnel + pile de vues web ---
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.vertical_strip = QWidget(self)
        self.vertical_strip.setObjectName("VerticalTabStrip")
        self.vertical_strip.setFixedWidth(220)
        v_layout = QVBoxLayout(self.vertical_strip)
        v_layout.setContentsMargins(8, 8, 8, 8)
        v_layout.setSpacing(6)

        self.vertical_new_tab_btn = QPushButton("+ Nouvel onglet", self.vertical_strip)
        self.vertical_new_tab_btn.clicked.connect(lambda: self.add_tab(self._on_new_tab_url()))
        v_layout.addWidget(self.vertical_new_tab_btn)

        self.vertical_list = QListWidget(self.vertical_strip)
        self.vertical_list.setObjectName("VerticalTabList")
        self.vertical_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.vertical_list.currentRowChanged.connect(self._on_vertical_tab_changed)
        self.vertical_list.customContextMenuRequested.connect(self._show_vertical_tab_context_menu)
        v_layout.addWidget(self.vertical_list, 1)

        body.addWidget(self.vertical_strip)

        self.stack = QStackedWidget(self)
        body.addWidget(self.stack, 1)

        root.addLayout(body, 1)

    def apply_theme(self, theme: Theme) -> None:
        """Met à jour les icônes selon le thème courant."""
        self._theme = theme
        fg = theme.color("text_primary")
        self.top_new_tab_btn.setIcon(make_icon("plus", fg, 16))
        self._rebuild_tab_strips()

    @property
    def tab_position(self) -> str:
        return self._tab_position

    def set_tab_position(self, position: str) -> None:
        self._tab_position = "left" if position == "left" else "top"
        self.top_strip.setVisible(self._tab_position == "top")
        self.vertical_strip.setVisible(self._tab_position == "left")

    def toggle_tab_position(self) -> str:
        new_pos = "left" if self._tab_position == "top" else "top"
        self.set_tab_position(new_pos)
        return new_pos

    def count(self) -> int:
        return len(self._views)

    def views(self) -> list[ArcanumWebView]:
        return list(self._views)

    def groups(self) -> list[TabGroup]:
        return list(self._groups.values())

    def current_view(self) -> ArcanumWebView | ArcanumWebView2 | None:
        widget = self.stack.currentWidget()
        return widget if isinstance(widget, (ArcanumWebView, ArcanumWebView2)) else None

    def current_index(self) -> int:
        view = self.current_view()
        if view is not None and view in self._views:
            return self._views.index(view)
        return -1

    def view_at(self, index: int) -> ArcanumWebView | None:
        if 0 <= index < len(self._views):
            return self._views[index]
        return None

    def set_current_index(self, index: int) -> None:
        """Sélectionne l'onglet à l'indice global ``index`` (déplie son îlot si réduit)."""
        if not (0 <= index < len(self._views)):
            return
        view = self._views[index]

        # Si l'onglet appartient à un îlot réduit, le déplier pour le rendre visible
        if view.group_id and view.group_id in self._groups and self._groups[view.group_id].collapsed:
            self._groups[view.group_id].collapsed = False
            self._rebuild_tab_strips()

        self._syncing = True
        try:
            self.stack.setCurrentWidget(view)
            if view in self._visible_views:
                vis_idx = self._visible_views.index(view)
                self.tab_bar.setCurrentIndex(vis_idx)
                self.vertical_list.setCurrentRow(vis_idx)
        finally:
            self._syncing = False

        if view.pending_url:
            target = view.pending_url
            view.pending_url = ""
            view.load(QUrl(target))
        self.current_view_changed.emit(view)

    def next_tab(self) -> None:
        if self._views:
            self.set_current_index((self.current_index() + 1) % len(self._views))

    def prev_tab(self) -> None:
        if self._views:
            self.set_current_index((self.current_index() - 1) % len(self._views))

    def _create_popup_view(self, _window_type: QWebEnginePage.WebWindowType) -> ArcanumWebView:
        return self.add_tab("", switch=True)

    def add_tab(
        self,
        url: str = "arcanum://newtab",
        *,
        switch: bool = True,
        pinned: bool = False,
        lazy: bool = False,
        initial_title: str = "",
        group_id: str = "",
    ) -> ArcanumWebView:
        """Crée un nouvel onglet (optionnellement rattaché à un îlot ``group_id``)."""
        if is_webview2_available():
            view: Any = ArcanumWebView2(
                self.profile,
                internal_html_provider=self._internal_html_provider,
                blocker=self._blocker,
                on_create_window=self._create_popup_view,
                default_zoom=self.default_zoom,
                javascript_enabled=self.javascript_enabled,
                smooth_scrolling=self.smooth_scrolling,
                webgl_enabled=self.webgl_enabled,
                webgl_policy=self.webgl_policy,
                password_manager_enabled=self.password_manager_enabled,
                parent=self.stack,
            )
        else:
            view = ArcanumWebView(
                self.profile,
                on_create_window=self._create_popup_view,
                default_zoom=self.default_zoom,
                javascript_enabled=self.javascript_enabled,
                smooth_scrolling=self.smooth_scrolling,
                webgl_enabled=self.webgl_enabled,
                webgl_policy=self.webgl_policy,
                password_manager_enabled=self.password_manager_enabled,
                parent=self.stack,
            )
        view.workspace_id = self.workspace_id
        view.pinned = pinned
        if group_id and group_id in self._groups:
            view.group_id = group_id
        if initial_title:
            view.pending_title = initial_title

        self._views.append(view)
        if pinned:
            self._stabilize_pinned_order()
        self.stack.addWidget(view)

        view.titleChanged.connect(lambda _t, v=view: self._refresh_tab_label(v))
        view.iconChanged.connect(lambda icon, v=view: self._refresh_tab_icon(v, icon))
        view.open_link_in_new_tab_requested.connect(
            lambda qurl, focus: self.add_tab(qurl.toString(), switch=focus, group_id=view.group_id)
        )

        self._rebuild_tab_strips()
        self.tab_created.emit(view)

        if url:
            if lazy and not switch:
                view.pending_url = url
            else:
                view.load(QUrl(url))

        if switch or len(self._views) == 1:
            self.set_current_index(self._views.index(view))

        return view

    def close_tab(self, index: int, *, force: bool = False) -> None:
        """Ferme un onglet par son indice global."""
        if not (0 <= index < len(self._views)):
            return
        view = self._views[index]
        if view.pinned and not force:
            return

        closed_url = view.pending_url or view.url().toString()
        if closed_url and closed_url != "arcanum://newtab":
            self._closed_history.append(closed_url)
            if len(self._closed_history) > 30:
                self._closed_history.pop(0)

        was_current = view is self.current_view()
        old_group_id = view.group_id

        self._views.pop(index)
        self.stack.removeWidget(view)
        view.deleteLater()

        if old_group_id:
            self._cleanup_empty_group(old_group_id)

        self._rebuild_tab_strips()
        self.tab_closed.emit(closed_url)

        if not self._views:
            self.all_tabs_closed.emit()
            return

        if was_current:
            new_idx = min(index, len(self._views) - 1)
            self.set_current_index(new_idx)

    def reopen_last_closed_tab(self) -> ArcanumWebView | None:
        if not self._closed_history:
            return None
        url = self._closed_history.pop()
        return self.add_tab(url, switch=True)

    def duplicate_tab(self, index: int) -> ArcanumWebView | None:
        view = self.view_at(index)
        if view is None:
            return None
        target = view.pending_url or view.url().toString()
        return self.add_tab(target, switch=True, group_id=view.group_id)

    def toggle_pin_tab(self, index: int) -> None:
        view = self.view_at(index)
        if view is None:
            return
        view.pinned = not view.pinned
        self._stabilize_pinned_order()
        self._rebuild_tab_strips()

    def _stabilize_pinned_order(self) -> None:
        """Regroupe les onglets épinglés au début (ordre relatif conservé)."""
        pinned = [v for v in self._views if v.pinned]
        others = [v for v in self._views if not v.pinned]
        self._views[:] = pinned + others

    def _make_pinned_icon(self, view: ArcanumWebView) -> QLabel:
        """Pastille compacte (icône du site ou initiale) pour un onglet épinglé."""
        lbl = QLabel(self.tab_bar)
        lbl.setFixedSize(24, 24)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        icon = view.icon()
        if not icon.isNull():
            lbl.setPixmap(icon.pixmap(18, 18))
        else:
            title = (view.title() or view.pending_title or "•").strip()
            lbl.setText((title[:1] or "•").upper())
            lbl.setStyleSheet("font-weight: 700; font-size: 13px;")
        return lbl

    def toggle_mute_tab(self, index: int) -> None:
        view = self.view_at(index)
        if view is None:
            return
        view.toggle_mute()
        self._refresh_tab_label(view)

    # ------------------------------------------------------------------ #
    # Îlots / Groupes d'onglets (Tab Islands)                             #
    # ------------------------------------------------------------------ #
    def create_group(
        self,
        name: str,
        color: str = "#6366F1",
        *,
        group_id: str | None = None,
        collapsed: bool = False,
    ) -> TabGroup:
        """Crée (ou récupère) un îlot d'onglets dans cet espace."""
        gid = group_id or f"grp_{uuid.uuid4().hex[:8]}"
        if gid in self._groups:
            return self._groups[gid]
        group = TabGroup(id=gid, name=name.strip() or "Îlot", color=color, collapsed=collapsed)
        self._groups[gid] = group
        self._rebuild_islands_bar()
        return group

    def assign_tab_to_group(self, index: int, group_id: str) -> None:
        """Ajoute un onglet à un îlot existant."""
        view = self.view_at(index)
        if view is None or group_id not in self._groups:
            return
        old_gid = view.group_id
        view.group_id = group_id
        if old_gid and old_gid != group_id:
            self._cleanup_empty_group(old_gid)
        self._rebuild_tab_strips()

    def remove_tab_from_group(self, index: int) -> None:
        """Retire un onglet de son îlot."""
        view = self.view_at(index)
        if view is None or not view.group_id:
            return
        old_gid = view.group_id
        view.group_id = ""
        self._cleanup_empty_group(old_gid)
        self._rebuild_tab_strips()

    def toggle_group_collapsed(self, group_id: str) -> bool:
        """Réduit ou déplie un îlot d'onglets."""
        group = self._groups.get(group_id)
        if group is None:
            return False
        group.collapsed = not group.collapsed
        self._rebuild_tab_strips()
        return group.collapsed

    def ungroup_island(self, group_id: str) -> None:
        """Dissocie tous les onglets d'un îlot sans les fermer."""
        if group_id not in self._groups:
            return
        for view in self._views:
            if view.group_id == group_id:
                view.group_id = ""
        self._groups.pop(group_id, None)
        self._rebuild_tab_strips()

    def close_island(self, group_id: str) -> None:
        """Ferme tous les onglets appartenant à un îlot."""
        for idx in range(len(self._views) - 1, -1, -1):
            if self._views[idx].group_id == group_id:
                self.close_tab(idx, force=True)
        self._groups.pop(group_id, None)
        self._rebuild_tab_strips()

    def _cleanup_empty_group(self, group_id: str) -> None:
        if group_id and not any(v.group_id == group_id for v in self._views):
            self._groups.pop(group_id, None)

    def _group_members(self, group_id: str) -> list[ArcanumWebView]:
        return [v for v in self._views if v.group_id == group_id]

    def _rebuild_islands_bar(self) -> None:
        while self.islands_layout.count():
            item = self.islands_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        active_groups = [g for g in self._groups.values() if self._group_members(g.id)]
        self.islands_bar.setVisible(bool(active_groups))
        if not active_groups:
            return

        for group in active_groups:
            members = self._group_members(group.id)
            arrow = "▸" if group.collapsed else "▾"
            pill = QPushButton(f"{arrow} {group.name} ({len(members)})", self.islands_bar)
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.setToolTip(
                f"Îlot « {group.name} » ({len(members)} onglet(s)) — Clic : réduire/déplier · Clic droit : options"
            )
            pill.setStyleSheet(
                f"QPushButton {{ background-color: {group.color}; color: #FFFFFF; border: none; "
                f"border-radius: 10px; padding: 3px 10px; font-size: 12px; font-weight: 600; }}"
            )
            pill.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            pill.clicked.connect(lambda _c=False, gid=group.id: self.toggle_group_collapsed(gid))
            pill.customContextMenuRequested.connect(
                lambda pos, gid=group.id, b=pill: self._show_island_menu(gid, b.mapToGlobal(pos))
            )
            self.islands_layout.addWidget(pill)

        self.islands_layout.addStretch(1)

    def _show_island_menu(self, group_id: str, global_pos: QPoint) -> None:
        group = self._groups.get(group_id)
        if group is None:
            return
        menu = QMenu(self)

        add_tab_act = QAction(f"Nouvel onglet dans « {group.name} »", menu)
        add_tab_act.triggered.connect(
            lambda: self.add_tab(self._on_new_tab_url(), switch=True, group_id=group_id)
        )
        menu.addAction(add_tab_act)

        toggle_act = QAction("Déplier l'îlot" if group.collapsed else "Réduire l'îlot", menu)
        toggle_act.triggered.connect(lambda: self.toggle_group_collapsed(group_id))
        menu.addAction(toggle_act)

        edit_act = QAction("Renommer / changer la couleur...", menu)
        edit_act.triggered.connect(lambda: self._edit_island(group_id))
        menu.addAction(edit_act)

        menu.addSeparator()

        ungroup_act = QAction("Dissocier les onglets (supprimer l'îlot)", menu)
        ungroup_act.triggered.connect(lambda: self.ungroup_island(group_id))
        menu.addAction(ungroup_act)

        close_all_act = QAction("Fermer tous les onglets de l'îlot", menu)
        close_all_act.triggered.connect(lambda: self.close_island(group_id))
        menu.addAction(close_all_act)

        menu.exec(global_pos)

    def _edit_island(self, group_id: str) -> None:
        group = self._groups.get(group_id)
        if group is None:
            return
        dlg = _TabGroupDialog(existing=group, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        group.name, group.color = dlg.values()
        self._rebuild_tab_strips()

    # ------------------------------------------------------------------ #
    # Synchronisation des barres d'onglets (avec support des îlots réduits) #
    # ------------------------------------------------------------------ #
    def _is_view_visible_in_strip(self, view: ArcanumWebView) -> bool:
        if not view.group_id:
            return True
        group = self._groups.get(view.group_id)
        if group is None or not group.collapsed:
            return True
        # Toujours garder visible l'onglet actuellement affiché
        return view is self.current_view()

    def _format_tab_label(self, view: ArcanumWebView) -> tuple[str, str, QColor | None]:
        raw_title = view.title().strip() or view.pending_title.strip() or "Nouvel onglet"
        display_url = view.pending_url or view.url().toString()
        prefix = ""
        color: QColor | None = None
        if view.group_id and view.group_id in self._groups:
            grp = self._groups[view.group_id]
            prefix += f"● [{grp.name}] "
            color = QColor(grp.color)
        if view.pinned:
            prefix += "[Ép.] "
        if view.is_muted():
            prefix += "[Muet] "
        label = f"{prefix}{raw_title}"
        tooltip = f"{raw_title}\n{display_url}"
        return label, tooltip, color

    def _make_tab_close_button(self, view: ArcanumWebView) -> QToolButton:
        """Crée un bouton de fermeture X vectoriel parfaitement centré pour un onglet."""
        btn = QToolButton(self.tab_bar)
        btn.setObjectName("TabCloseButton")
        btn.setFixedSize(18, 18)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip("Fermer l'onglet (Ctrl+W)")
        color = self._theme.color("text_secondary") if self._theme else "#94A0B8"
        btn.setIcon(make_icon("close", color, 11))
        btn.clicked.connect(lambda _c=False, v=view: self._close_view(v))
        return btn

    def _close_view(self, view: ArcanumWebView) -> None:
        if view in self._views:
            self.close_tab(self._views.index(view))

    def _rebuild_tab_strips(self) -> None:
        """Reconstruit la barre horizontale, la liste verticale et la barre d'îlots."""
        current = self.current_view()
        self._syncing = True
        try:
            self._visible_views = [v for v in self._views if self._is_view_visible_in_strip(v)]
            self.tab_bar.set_pinned_flags([v.pinned for v in self._visible_views])

            while self.tab_bar.count() > 0:
                self.tab_bar.removeTab(0)
            self.vertical_list.clear()

            for vis_idx, view in enumerate(self._visible_views):
                label, tooltip, color = self._format_tab_label(view)
                short = label if len(label) <= 34 else label[:33] + "…"
                if view.pinned:
                    self.tab_bar.addTab("")
                    self.tab_bar.setTabToolTip(vis_idx, tooltip)
                    self.tab_bar.setTabButton(
                        vis_idx,
                        QTabBar.ButtonPosition.LeftSide,
                        self._make_pinned_icon(view),
                    )
                else:
                    self.tab_bar.addTab(short)
                    self.tab_bar.setTabToolTip(vis_idx, tooltip)
                    self.tab_bar.setTabButton(
                        vis_idx,
                        QTabBar.ButtonPosition.RightSide,
                        self._make_tab_close_button(view),
                    )
                    if not view.icon().isNull():
                        self.tab_bar.setTabIcon(vis_idx, view.icon())
                    if color is not None:
                        self.tab_bar.setTabTextColor(vis_idx, color)

                item = QListWidgetItem(label if not view.pinned else label[:22])
                if view.pinned:
                    item.setSizeHint(QSize(0, 28))
                item.setToolTip(tooltip)
                if not view.icon().isNull():
                    item.setIcon(view.icon())
                if color is not None:
                    item.setForeground(color)
                self.vertical_list.addItem(item)

            if current in self._visible_views:
                vis_idx = self._visible_views.index(current)
                self.tab_bar.setCurrentIndex(vis_idx)
                self.vertical_list.setCurrentRow(vis_idx)
        finally:
            self._syncing = False

        self.tab_bar.reposition_close_buttons()
        self.tab_bar.updateGeometry()
        self._rebuild_islands_bar()

    def _refresh_tab_label(self, view: ArcanumWebView) -> None:
        if view not in self._visible_views:
            return
        if view.pinned:
            self._rebuild_tab_strips()
            return
        vis_idx = self._visible_views.index(view)
        label, tooltip, color = self._format_tab_label(view)
        short = label if len(label) <= 34 else label[:33] + "…"
        self.tab_bar.setTabText(vis_idx, short)
        self.tab_bar.setTabToolTip(vis_idx, tooltip)
        if color is not None:
            self.tab_bar.setTabTextColor(vis_idx, color)
        item = self.vertical_list.item(vis_idx)
        if item is not None:
            item.setText(label)
            item.setToolTip(tooltip)
            if color is not None:
                item.setForeground(color)

    def _refresh_tab_icon(self, view: ArcanumWebView, icon) -> None:
        if view not in self._visible_views:
            return
        if view.pinned:
            self._rebuild_tab_strips()
            return
        vis_idx = self._visible_views.index(view)
        self.tab_bar.setTabIcon(vis_idx, icon)
        item = self.vertical_list.item(vis_idx)
        if item is not None:
            item.setIcon(icon)

    def _visible_to_global_index(self, vis_idx: int) -> int:
        if 0 <= vis_idx < len(self._visible_views):
            v = self._visible_views[vis_idx]
            if v in self._views:
                return self._views.index(v)
        return -1

    def _on_top_tab_changed(self, vis_idx: int) -> None:
        if self._syncing:
            return
        g_idx = self._visible_to_global_index(vis_idx)
        if g_idx >= 0:
            self.set_current_index(g_idx)

    def _on_top_tab_close_requested(self, vis_idx: int) -> None:
        g_idx = self._visible_to_global_index(vis_idx)
        if g_idx >= 0:
            self.close_tab(g_idx)

    def _on_vertical_tab_changed(self, row: int) -> None:
        if self._syncing:
            return
        g_idx = self._visible_to_global_index(row)
        if g_idx >= 0:
            self.set_current_index(g_idx)

    def _on_top_tab_moved(self, from_vis: int, to_vis: int) -> None:
        if self._syncing or from_vis == to_vis:
            return
        if not (0 <= from_vis < len(self._visible_views) and 0 <= to_vis < len(self._visible_views)):
            return
        moved_view = self._visible_views[from_vis]
        target_view = self._visible_views[to_vis]
        g_from = self._views.index(moved_view)
        g_to = self._views.index(target_view)
        self._views.pop(g_from)
        self._views.insert(g_to, moved_view)
        self._rebuild_tab_strips()

    def _show_top_tab_context_menu(self, pos: QPoint) -> None:
        vis_idx = self.tab_bar.tabAt(pos)
        g_idx = self._visible_to_global_index(vis_idx)
        if g_idx >= 0:
            self._open_tab_menu(g_idx, self.tab_bar.mapToGlobal(pos))

    def _show_vertical_tab_context_menu(self, pos: QPoint) -> None:
        item = self.vertical_list.itemAt(pos)
        if item is not None:
            g_idx = self._visible_to_global_index(self.vertical_list.row(item))
            if g_idx >= 0:
                self._open_tab_menu(g_idx, self.vertical_list.mapToGlobal(pos))

    def _open_tab_menu(self, index: int, global_pos: QPoint) -> None:
        view = self.view_at(index)
        if view is None:
            return
        menu = QMenu(self)

        new_act = QAction("Nouvel onglet", menu)
        new_act.triggered.connect(lambda: self.add_tab(self._on_new_tab_url()))
        menu.addAction(new_act)

        dup_act = QAction("Dupliquer l'onglet", menu)
        dup_act.triggered.connect(lambda: self.duplicate_tab(index))
        menu.addAction(dup_act)

        pin_act = QAction("Désépingler l'onglet" if view.pinned else "Épingler l'onglet", menu)
        pin_act.triggered.connect(lambda: self.toggle_pin_tab(index))
        menu.addAction(pin_act)

        mute_act = QAction(
            "Rétablir le son" if view.is_muted() else "Couper le son de l'onglet", menu
        )
        mute_act.triggered.connect(lambda: self.toggle_mute_tab(index))
        menu.addAction(mute_act)

        # --- Menu Îlots / Groupes d'onglets ---
        menu.addSeparator()
        new_island_act = QAction("Créer un nouvel îlot / groupe avec cet onglet...", menu)
        new_island_act.triggered.connect(lambda: self._prompt_new_island_for_tab(index))
        menu.addAction(new_island_act)

        if self._groups:
            add_to_menu = menu.addMenu("Ajouter à l'îlot")
            for grp in self._groups.values():
                if grp.id == view.group_id:
                    continue
                act = QAction(f"● {grp.name}", add_to_menu)
                act.triggered.connect(
                    lambda _c=False, i=index, gid=grp.id: self.assign_tab_to_group(i, gid)
                )
                add_to_menu.addAction(act)

        if view.group_id and view.group_id in self._groups:
            grp = self._groups[view.group_id]
            rem_act = QAction(f"Retirer de l'îlot « {grp.name} »", menu)
            rem_act.triggered.connect(lambda: self.remove_tab_from_group(index))
            menu.addAction(rem_act)

            collapse_act = QAction(
                f"Déplier l'îlot « {grp.name} »" if grp.collapsed else f"Réduire l'îlot « {grp.name} »",
                menu,
            )
            collapse_act.triggered.connect(lambda gid=grp.id: self.toggle_group_collapsed(gid))
            menu.addAction(collapse_act)

        menu.addSeparator()

        close_others_act = QAction("Fermer les autres onglets", menu)
        close_others_act.triggered.connect(lambda: self._close_other_tabs(index))
        menu.addAction(close_others_act)

        close_act = QAction("Fermer l'onglet", menu)
        close_act.triggered.connect(lambda: self.close_tab(index, force=True))
        menu.addAction(close_act)

        menu.exec(global_pos)

    def _prompt_new_island_for_tab(self, index: int) -> None:
        dlg = _TabGroupDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, color = dlg.values()
        grp = self.create_group(name, color)
        self.assign_tab_to_group(index, grp.id)

    def _close_other_tabs(self, keep_index: int) -> None:
        keep_view = self.view_at(keep_index)
        if keep_view is None:
            return
        for idx in range(len(self._views) - 1, -1, -1):
            v = self._views[idx]
            if v is not keep_view and not v.pinned:
                self.close_tab(idx)

    def export_session(self, *, start_position: int = 0, is_active_workspace: bool = True) -> list[SessionTab]:
        """Exporte les onglets de cet espace (avec leurs îlots) pour sauvegarde SQLite."""
        active_idx = self.current_index()
        result: list[SessionTab] = []
        for offset, view in enumerate(self._views):
            url = (
                view.pending_url
                or view.in_flight_url
                or view.url().toString()
                or "arcanum://newtab"
            )
            title = view.title() or view.pending_title or url
            grp = self._groups.get(view.group_id) if view.group_id else None
            result.append(
                SessionTab(
                    position=start_position + offset,
                    url=url,
                    title=title,
                    pinned=view.pinned,
                    is_active=(is_active_workspace and offset == active_idx),
                    workspace_id=self.workspace_id,
                    group_id=grp.id if grp else "",
                    group_name=grp.name if grp else "",
                    group_color=grp.color if grp else "",
                    group_collapsed=grp.collapsed if grp else False,
                )
            )
        return result
