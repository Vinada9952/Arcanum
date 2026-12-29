"""Panneau web coulissant par-dessus le navigateur, ancré à gauche."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.web_panels import PanelSpec
from arcanum.themes.manager import Theme
from arcanum.ui.icons import make_icon
from arcanum.ui.web_view import ArcanumWebView


class _ResizeGrip(QWidget):
    """Poignée verticale sur le bord droit du panneau pour en changer la largeur à la souris."""

    def __init__(self, panel: SlidingWebPanel) -> None:
        super().__init__(panel)
        self._panel = panel
        self._dragging = False
        self.setFixedWidth(8)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Glisser pour redimensionner le panneau")

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt API)
        self.setStyleSheet("background-color: rgba(120, 130, 255, 0.55);")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if not self._dragging:
            self.setStyleSheet("")
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if self._dragging:
            parent = self._panel.parentWidget()
            x = parent.mapFromGlobal(event.globalPosition().toPoint()).x()
            self._panel.resize_to(x - self._panel.anchor_x())
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if self._dragging:
            self._dragging = False
            self.setStyleSheet("")
            self._panel.resize_to(self._panel.panel_width(), commit=True)
            event.accept()


class SlidingWebPanel(QFrame):
    """Fenêtre coulissante contenant une page web persistante (une vue par panneau)."""

    closed = Signal()
    width_changed = Signal(int)
    open_in_tab_requested = Signal(str)
    view_created = Signal(object)

    def __init__(
        self,
        parent: QWidget,
        *,
        popup_factory: Callable[[QWebEnginePage.WebWindowType], ArcanumWebView | None],
        panel_width: int = 440,
        webgl_enabled: bool = True,
        webgl_policy: Callable[[str], bool] | None = None,
        password_manager_enabled: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SlidingWebPanel")
        self._popup_factory = popup_factory
        self._width = panel_width
        self._webgl_enabled = webgl_enabled
        self._webgl_policy = webgl_policy
        self._password_manager_enabled = password_manager_enabled
        self._views: dict[str, ArcanumWebView] = {}
        self._specs: dict[str, PanelSpec] = {}
        self._current_id = ""
        self._open = False
        self._anchor = (0, 0, 0)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget(self)
        header.setObjectName("PanelHeader")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(12, 6, 8, 6)
        self.title_label = QLabel("", header)
        self.title_label.setStyleSheet("font-weight: 700;")
        h_layout.addWidget(self.title_label, 1)

        self.reload_btn = self._tool_button(header, "Actualiser", self._reload)
        self.tab_btn = self._tool_button(header, "Ouvrir dans un onglet", self._open_in_tab)
        self.close_btn = self._tool_button(header, "Fermer (Échap)", self.close_panel)
        for btn in (self.reload_btn, self.tab_btn, self.close_btn):
            h_layout.addWidget(btn)
        root.addWidget(header)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)

        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutQuart)
        self._anim.finished.connect(self._after_animation)
        self._grip = _ResizeGrip(self)
        self._grip.raise_()
        self.hide()

    @staticmethod
    def _tool_button(parent: QWidget, tooltip: str, slot) -> QToolButton:
        btn = QToolButton(parent)
        btn.setToolTip(tooltip)
        btn.setFixedSize(28, 28)
        btn.clicked.connect(lambda _c=False: slot())
        return btn

    def apply_theme(self, theme: Theme) -> None:
        fg = theme.color("text_primary")
        self.reload_btn.setIcon(make_icon("reload", fg, 15))
        self.tab_btn.setIcon(make_icon("forward", fg, 15))
        self.close_btn.setIcon(make_icon("close", fg, 15))

    def set_panel_width(self, width: int) -> None:
        self._width = max(320, width)

    def panel_width(self) -> int:
        return self._width

    def anchor_x(self) -> int:
        return self._anchor[0]

    def resize_to(self, width: int, *, commit: bool = False) -> None:
        """Change la largeur du panneau (bornée) ; ``commit`` mémorise le résultat."""
        parent = self.parentWidget()
        max_width = 900
        if parent is not None:
            max_width = max(320, min(900, parent.width() - self._anchor[0] - 80))
        clamped = max(320, min(max_width, int(width)))
        changed = clamped != self._width
        self._width = clamped
        if self._open and (changed or self.width() != self._width):
            self._anim.stop()
            x, y, h = self._anchor
            self.setGeometry(x, y, self._width, h)
        if commit:
            self.width_changed.emit(self._width)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._grip.setGeometry(self.width() - 8, 0, 8, self.height())
        self._grip.raise_()

    def is_open(self) -> bool:
        return self._open

    def current_panel_id(self) -> str:
        return self._current_id

    def open_panel(
        self, spec: PanelSpec, profile: QWebEngineProfile, anchor: tuple[int, int, int]
    ) -> None:
        """Affiche (et crée au besoin) la page du panneau avec une animation coulissante."""
        view = self._views.get(spec.id)
        if view is None:
            view = ArcanumWebView(
                profile,
                on_create_window=self._popup_factory,
                webgl_enabled=self._webgl_enabled,
                webgl_policy=self._webgl_policy,
                password_manager_enabled=self._password_manager_enabled,
                parent=self.stack,
            )
            self._views[spec.id] = view
            self.stack.addWidget(view)
            self.view_created.emit(view)
            view.load(QUrl(spec.url))
        self._specs[spec.id] = spec
        self.stack.setCurrentWidget(view)
        self.title_label.setText(spec.name)
        self._current_id = spec.id

        self._anchor = anchor
        x, y, h = anchor
        was_open = self._open
        self._open = True
        self._anim.stop()
        self.setGeometry(x if was_open else x - self._width, y, self._width, h)
        self.show()
        self.raise_()
        if not was_open:
            self._anim.setStartValue(QPoint(x - self._width, y))
            self._anim.setEndValue(QPoint(x, y))
            self._anim.start()

    def close_panel(self) -> None:
        if not self._open:
            return
        self._open = False
        x, y, _h = self._anchor
        self._anim.stop()
        self._anim.setStartValue(self.pos())
        self._anim.setEndValue(QPoint(x - self._width, y))
        self._anim.start()
        self.closed.emit()

    def _after_animation(self) -> None:
        if not self._open:
            self.hide()

    def set_anchor(self, x: int, y: int, height: int) -> None:
        """Repositionne le panneau lorsque la fenêtre est redimensionnée."""
        self._anchor = (x, y, height)
        if self._open:
            self._anim.stop()
            self.setGeometry(x, y, self._width, height)

    def update_spec(self, spec: PanelSpec) -> None:
        old = self._specs.get(spec.id)
        self._specs[spec.id] = spec
        view = self._views.get(spec.id)
        if view is not None and old is not None and old.url != spec.url:
            view.load(QUrl(spec.url))
        if self._current_id == spec.id:
            self.title_label.setText(spec.name)

    def remove_panel(self, panel_id: str) -> None:
        view = self._views.pop(panel_id, None)
        self._specs.pop(panel_id, None)
        if view is not None:
            self.stack.removeWidget(view)
            view.deleteLater()
        if self._current_id == panel_id:
            self._current_id = ""
            self.close_panel()

    def views(self) -> list[ArcanumWebView]:
        return list(self._views.values())

    def _current_view(self) -> ArcanumWebView | None:
        return self._views.get(self._current_id)

    def _reload(self) -> None:
        view = self._current_view()
        if view is not None:
            view.reload()

    def _open_in_tab(self) -> None:
        view = self._current_view()
        if view is not None:
            self.open_in_tab_requested.emit(view.url().toString())
