"""Barre verticale gauche personnalisable d'espaces (Workspaces façon Opera)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.web_panels import PanelSpec
from arcanum.core.workspaces import WORKSPACE_COLOR_PALETTE, WorkspaceSpec, sanitize_workspace_id
from arcanum.themes.manager import Theme
from arcanum.ui.icons import make_icon
from arcanum.ui.panel_editor import PanelEditorDialog


class WorkspaceEditorDialog(QDialog):
    """Dialogue pour créer ou personnaliser un espace de travail (nom, icône, couleur)."""

    def __init__(
        self,
        *,
        existing: WorkspaceSpec | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            "Modifier l'espace" if existing else "Nouvel espace isolé — Arcanum"
        )
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        info = QLabel(
            "Chaque espace possède ses propres cookies, sessions connectées et stockage local "
            "complètement séparés (comme un navigateur indépendant).",
            self,
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        self.name_edit = QLineEdit(existing.name if existing else "", self)
        self.name_edit.setPlaceholderText("Ex: Travail, Banque, Gaming, Dev...")
        form.addRow("Nom de l'espace :", self.name_edit)

        self.icon_edit = QLineEdit(existing.icon if existing else "", self)
        self.icon_edit.setMaxLength(2)
        self.icon_edit.setPlaceholderText("1 lettre ou emoji (ex: W, G, ★)")
        form.addRow("Icône / Symbole :", self.icon_edit)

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

        save_btn = QPushButton("Enregistrer" if existing else "Créer l'espace", self)
        save_btn.setProperty("accent", True)
        save_btn.clicked.connect(self.accept)
        footer.addWidget(save_btn)
        layout.addLayout(footer)

    def build_spec(self, existing_ids: set[str], existing_id: str | None = None) -> WorkspaceSpec:
        name = self.name_edit.text().strip() or "Nouvel espace"
        icon = self.icon_edit.text().strip()[:2] or name[:1].upper()
        color = str(self.color_combo.currentData() or "#6366F1")
        if existing_id:
            ws_id = existing_id
        else:
            base = sanitize_workspace_id(name)
            ws_id = base
            counter = 2
            while ws_id in existing_ids:
                ws_id = f"{base}_{counter}"
                counter += 1
        return WorkspaceSpec(id=ws_id, name=name, icon=icon, color=color)


class WorkspaceRail(QWidget):
    """Rail vertical gauche façon Opera pour basculer entre espaces à cookies isolés."""

    workspace_selected = Signal(str)  # workspace_id
    workspace_added = Signal(object)  # WorkspaceSpec
    workspace_updated = Signal(object)  # WorkspaceSpec
    workspace_deleted = Signal(str)  # workspace_id
    workspace_clear_cookies_requested = Signal(str)  # workspace_id
    panel_selected = Signal(str)  # panel_id
    panel_added = Signal(object)  # PanelSpec
    panel_updated = Signal(object)  # PanelSpec
    panel_deleted = Signal(str)  # panel_id
    sidebar_requested = Signal()
    extensions_requested = Signal()
    settings_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspaceRail")
        self.setFixedWidth(52)

        self._workspaces: list[WorkspaceSpec] = []
        self._active_id: str = ""
        self._buttons: dict[str, QToolButton] = {}
        self._panels: list[PanelSpec] = []
        self._active_panel_id: str = ""
        self._panel_buttons: dict[str, QToolButton] = {}
        self._theme: Theme | None = None

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 8, 6, 8)
        root.setSpacing(8)
        root.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        self.ws_container = QVBoxLayout()
        self.ws_container.setContentsMargins(0, 0, 0, 0)
        self.ws_container.setSpacing(8)
        root.addLayout(self.ws_container)

        self.add_btn = QToolButton(self)
        self.add_btn.setFixedSize(36, 36)
        self.add_btn.setToolTip("Ajouter un espace personnalisé (cookies séparés)")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._open_add_dialog)
        root.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        # --- Pages rapides (panneaux web coulissants) ---
        separator = QFrame(self)
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedWidth(26)
        root.addWidget(separator, 0, Qt.AlignmentFlag.AlignHCenter)

        self.panel_container = QVBoxLayout()
        self.panel_container.setContentsMargins(0, 0, 0, 0)
        self.panel_container.setSpacing(8)
        root.addLayout(self.panel_container)

        self.add_panel_btn = QToolButton(self)
        self.add_panel_btn.setFixedSize(36, 36)
        self.add_panel_btn.setToolTip("Ajouter une page rapide (panneau coulissant)")
        self.add_panel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_panel_btn.clicked.connect(self._open_add_panel_dialog)
        root.addWidget(self.add_panel_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        root.addStretch(1)

        self.sidebar_btn = QToolButton(self)
        self.sidebar_btn.setFixedSize(34, 34)
        self.sidebar_btn.setToolTip("Favoris / Historique / Notes (Ctrl+B)")
        self.sidebar_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_btn.clicked.connect(self.sidebar_requested.emit)
        root.addWidget(self.sidebar_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self.ext_btn = QToolButton(self)
        self.ext_btn.setFixedSize(34, 34)
        self.ext_btn.setToolTip("Extensions (Ctrl+Shift+E)")
        self.ext_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ext_btn.clicked.connect(self.extensions_requested.emit)
        root.addWidget(self.ext_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self.settings_btn = QToolButton(self)
        self.settings_btn.setFixedSize(34, 34)
        self.settings_btn.setToolTip("Préférences (Ctrl+,)")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        root.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignHCenter)

    def set_workspaces(self, workspaces: list[WorkspaceSpec], active_id: str) -> None:
        """Reconstruit la liste visuelle des boutons d'espaces."""
        self._workspaces = list(workspaces)
        self._active_id = active_id

        while self.ws_container.count():
            item = self.ws_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._buttons.clear()

        for ws in self._workspaces:
            btn = QToolButton(self)
            btn.setFixedSize(38, 38)
            btn.setText(ws.icon)
            btn.setToolTip(f"{ws.name} (cookies & sessions isolés)\nClic droit pour personnaliser")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.clicked.connect(lambda _checked=False, wid=ws.id: self.workspace_selected.emit(wid))
            btn.customContextMenuRequested.connect(
                lambda pos, wid=ws.id, b=btn: self._show_workspace_menu(wid, b.mapToGlobal(pos))
            )
            self.ws_container.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self._buttons[ws.id] = btn

        self._refresh_button_styles()

    def set_active_workspace(self, workspace_id: str) -> None:
        self._active_id = workspace_id
        self._refresh_button_styles()

    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        fg = theme.color("text_primary")
        self.add_btn.setIcon(make_icon("plus", fg, 16))
        self.add_panel_btn.setIcon(make_icon("globe", fg, 16))
        self.sidebar_btn.setIcon(make_icon("sidebar", fg, 16))
        self.ext_btn.setIcon(make_icon("puzzle", fg, 16))
        self.settings_btn.setIcon(make_icon("settings", fg, 16))
        self._refresh_button_styles()

    def _refresh_button_styles(self) -> None:
        bg_idle = self._theme.color("bg_elevated") if self._theme else "#1E2230"
        fg_idle = self._theme.color("text_primary") if self._theme else "#E8ECF4"
        border_idle = self._theme.color("border") if self._theme else "#2A3042"

        for ws in self._workspaces:
            btn = self._buttons.get(ws.id)
            if btn is None:
                continue
            if ws.id == self._active_id:
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: {ws.color}; color: #FFFFFF; "
                    f"border: 2px solid #FFFFFF; border-radius: 12px; font-weight: 700; font-size: 14px; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: {bg_idle}; color: {fg_idle}; "
                    f"border: 2px solid {ws.color}; border-radius: 12px; font-weight: 600; font-size: 13px; }}"
                    f"QToolButton:hover {{ background-color: {ws.color}; color: #FFFFFF; border-color: {border_idle}; }}"
                )

    def set_panels(self, panels: list[PanelSpec], active_id: str = "") -> None:
        """Reconstruit les boutons des pages rapides (logo image ou texte, couleur, nom)."""
        self._panels = list(panels)
        self._active_panel_id = active_id
        while self.panel_container.count():
            item = self.panel_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._panel_buttons.clear()

        for spec in self._panels:
            btn = QToolButton(self)
            btn.setFixedSize(38, 38)
            if spec.icon_path and Path(spec.icon_path).is_file():
                btn.setIcon(QIcon(spec.icon_path))
                btn.setIconSize(QSize(22, 22))
            else:
                btn.setText(spec.icon or spec.name[:1].upper())
            btn.setToolTip(
                f"{spec.name}\n{spec.url}\nClic : panneau coulissant · Clic droit : modifier"
            )
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.clicked.connect(lambda _c=False, pid=spec.id: self.panel_selected.emit(pid))
            btn.customContextMenuRequested.connect(
                lambda pos, pid=spec.id, b=btn: self._show_panel_menu(pid, b.mapToGlobal(pos))
            )
            self.panel_container.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self._panel_buttons[spec.id] = btn
        self._refresh_panel_styles()

    def set_active_panel(self, panel_id: str) -> None:
        self._active_panel_id = panel_id
        self._refresh_panel_styles()

    def _refresh_panel_styles(self) -> None:
        for spec in self._panels:
            btn = self._panel_buttons.get(spec.id)
            if btn is None:
                continue
            border = "#FFFFFF" if spec.id == self._active_panel_id else "transparent"
            btn.setStyleSheet(
                f"QToolButton {{ background-color: {spec.color}; color: #FFFFFF; "
                f"border: 2px solid {border}; border-radius: 10px; font-weight: 700; font-size: 14px; }}"
                f"QToolButton:hover {{ border-color: #FFFFFF; }}"
            )

    def _open_add_panel_dialog(self) -> None:
        dlg = PanelEditorDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.panel_added.emit(dlg.build_spec({p.id for p in self._panels}))

    def _show_panel_menu(self, panel_id: str, global_pos: QPoint) -> None:
        spec = next((p for p in self._panels if p.id == panel_id), None)
        if spec is None:
            return
        menu = QMenu(self)
        title = QAction(f"Page rapide : {spec.name}", menu)
        title.setEnabled(False)
        menu.addAction(title)
        menu.addSeparator()
        edit_act = QAction("Modifier (nom, adresse, logo, couleur)...", menu)
        edit_act.triggered.connect(lambda: self._open_edit_panel_dialog(panel_id))
        menu.addAction(edit_act)
        del_act = QAction("Supprimer cette page rapide", menu)
        del_act.triggered.connect(lambda: self.panel_deleted.emit(panel_id))
        menu.addAction(del_act)
        menu.exec(global_pos)

    def _open_edit_panel_dialog(self, panel_id: str) -> None:
        spec = next((p for p in self._panels if p.id == panel_id), None)
        if spec is None:
            return
        dlg = PanelEditorDialog(existing=spec, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.panel_updated.emit(dlg.build_spec({p.id for p in self._panels}, existing_id=spec.id))

    def _open_add_dialog(self) -> None:
        dlg = WorkspaceEditorDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        spec = dlg.build_spec({w.id for w in self._workspaces})
        self.workspace_added.emit(spec)

    def _open_edit_dialog(self, workspace_id: str) -> None:
        target = next((w for w in self._workspaces if w.id == workspace_id), None)
        if target is None:
            return
        dlg = WorkspaceEditorDialog(existing=target, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dlg.build_spec({w.id for w in self._workspaces}, existing_id=target.id)
        self.workspace_updated.emit(updated)

    def _show_workspace_menu(self, workspace_id: str, global_pos: QPoint) -> None:
        ws = next((w for w in self._workspaces if w.id == workspace_id), None)
        if ws is None:
            return
        menu = QMenu(self)

        title_act = QAction(f"Espace : {ws.name}", menu)
        title_act.setEnabled(False)
        menu.addAction(title_act)
        menu.addSeparator()

        edit_act = QAction("Personnaliser (nom, icône, couleur)...", menu)
        edit_act.triggered.connect(lambda: self._open_edit_dialog(workspace_id))
        menu.addAction(edit_act)

        clear_act = QAction("Effacer les cookies de cet espace...", menu)
        clear_act.triggered.connect(
            lambda: self.workspace_clear_cookies_requested.emit(workspace_id)
        )
        menu.addAction(clear_act)

        menu.addSeparator()
        del_act = QAction("Supprimer cet espace", menu)
        del_act.setEnabled(len(self._workspaces) > 1)
        del_act.triggered.connect(lambda: self.workspace_deleted.emit(workspace_id))
        menu.addAction(del_act)

        menu.exec(global_pos)
