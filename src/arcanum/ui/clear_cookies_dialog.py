"""Boîte de dialogue de nettoyage des cookies et traqueurs avec liste de sites protégés mémorisée."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from arcanum.privacy.cookies import normalize_site_domain


class ClearCookiesDialog(QDialog):
    """Pop-up permettant de choisir quels sites NE PAS effacer avant un Reset cookies/traqueurs.

    La sélection cochée est sauvegardée dans la configuration afin d'être
    automatiquement pré-cochée lors des nettoyages suivants.
    """

    def __init__(
        self,
        *,
        domain_cookie_counts: dict[str, int],
        remembered_keep_sites: list[str],
        extra_sites: list[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Clear Cookies & Traqueurs (Reset) — Arcanum")
        self.setMinimumSize(560, 500)

        self._cookie_counts = dict(domain_cookie_counts)
        self._keep_set = {
            normalize_site_domain(s) for s in remembered_keep_sites if normalize_site_domain(s)
        }
        self._all_domains: set[str] = set(self._cookie_counts.keys()) | set(self._keep_set)
        for site in extra_sites or ():
            norm = normalize_site_domain(site)
            if norm:
                self._all_domains.add(norm)

        self._build_ui()
        self._populate_list()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        title = QLabel("<b>Nettoyer tous les cookies et traqueurs</b>", self)
        root.addWidget(title)

        desc = QLabel(
            "Cochez les sites que vous souhaitez <b>CONSERVER</b> (ne pas effacer). "
            "Arcanum mémorisera automatiquement vos sites cochés pour la prochaine fois.",
            self,
        )
        desc.setWordWrap(True)
        root.addWidget(desc)

        # Filtre rapide
        self.filter_input = QLineEdit(self)
        self.filter_input.setPlaceholderText("Filtrer les sites...")
        self.filter_input.textChanged.connect(self._apply_filter)
        root.addWidget(self.filter_input)

        # Liste à cases à cocher
        self.sites_list = QListWidget(self)
        self.sites_list.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.sites_list, 1)

        # Ajout manuel d'un domaine à conserver
        add_row = QHBoxLayout()
        self.add_site_input = QLineEdit(self)
        self.add_site_input.setPlaceholderText("Ajouter un site à protéger (ex: github.com, youtube.com)...")
        self.add_site_input.returnPressed.connect(self._add_manual_site)
        add_row.addWidget(self.add_site_input, 1)

        add_btn = QPushButton("+ Protéger", self)
        add_btn.clicked.connect(self._add_manual_site)
        add_row.addWidget(add_btn)
        root.addLayout(add_row)

        # Boutons de sélection rapide
        sel_row = QHBoxLayout()
        uncheck_all_btn = QPushButton("Tout décocher", self)
        uncheck_all_btn.clicked.connect(lambda: self._set_all_checked(False))
        sel_row.addWidget(uncheck_all_btn)

        check_all_btn = QPushButton("Tout cocher", self)
        check_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        sel_row.addWidget(check_all_btn)

        sel_row.addStretch(1)
        self.summary_label = QLabel("", self)
        sel_row.addWidget(self.summary_label)
        root.addLayout(sel_row)

        # Options complémentaires
        self.clear_cache_cb = QCheckBox("Effacer aussi le cache HTTP", self)
        self.clear_cache_cb.setChecked(True)
        root.addWidget(self.clear_cache_cb)

        self.clear_storage_cb = QCheckBox(
            "Effacer aussi localStorage / sessionStorage des onglets ouverts non protégés",
            self,
        )
        self.clear_storage_cb.setChecked(True)
        root.addWidget(self.clear_storage_cb)

        # Pied de dialogue
        footer = QHBoxLayout()
        footer.addStretch(1)

        cancel_btn = QPushButton("Annuler", self)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        reset_btn = QPushButton("Effacer les cookies & traqueurs", self)
        reset_btn.setProperty("danger", True)
        reset_btn.clicked.connect(self.accept)
        footer.addWidget(reset_btn)
        root.addLayout(footer)

    def _populate_list(self) -> None:
        self.sites_list.blockSignals(True)
        self.sites_list.clear()

        # Afficher les sites protégés en premier, puis par ordre alphabétique
        ordered = sorted(
            self._all_domains,
            key=lambda d: (0 if d in self._keep_set else 1, -self._cookie_counts.get(d, 0), d),
        )
        for domain in ordered:
            count = self._cookie_counts.get(domain, 0)
            suffix = f"  ({count} cookie{'s' if count > 1 else ''})" if count > 0 else "  (mémorisé / visité)"
            item = QListWidgetItem(f"{domain}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, domain)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if domain in self._keep_set else Qt.CheckState.Unchecked
            )
            self.sites_list.addItem(item)

        self.sites_list.blockSignals(False)
        self._apply_filter(self.filter_input.text())
        self._update_summary()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        domain = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not domain:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._keep_set.add(domain)
        else:
            self._keep_set.discard(domain)
        self._update_summary()

    def _add_manual_site(self) -> None:
        domain = normalize_site_domain(self.add_site_input.text())
        if not domain:
            return
        self._all_domains.add(domain)
        self._keep_set.add(domain)
        self.add_site_input.clear()
        self._populate_list()

    def _set_all_checked(self, checked: bool) -> None:
        self.sites_list.blockSignals(True)
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.sites_list.count()):
            item = self.sites_list.item(i)
            if item.isHidden():
                continue
            item.setCheckState(state)
            domain = str(item.data(Qt.ItemDataRole.UserRole) or "")
            if checked:
                self._keep_set.add(domain)
            else:
                self._keep_set.discard(domain)
        self.sites_list.blockSignals(False)
        self._update_summary()

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()
        for i in range(self.sites_list.count()):
            item = self.sites_list.item(i)
            domain = str(item.data(Qt.ItemDataRole.UserRole) or "")
            item.setHidden(bool(q) and q not in domain)

    def _update_summary(self) -> None:
        total_cookies = sum(self._cookie_counts.values())
        self.summary_label.setText(
            f"{len(self._keep_set)} site(s) conservé(s) · {total_cookies} cookie(s) détecté(s)"
        )

    def selected_keep_sites(self) -> list[str]:
        """Retourne la liste triée des sites cochés à ne pas effacer."""
        return sorted(self._keep_set)

    def should_clear_cache(self) -> bool:
        return self.clear_cache_cb.isChecked()

    def should_clear_dom_storage(self) -> bool:
        return self.clear_storage_cb.isChecked()
