"""Interface graphique du Page Scraper intégré d'Arcanum (Ctrl+Shift+S)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from arcanum.core.scraper import (
    build_scrape_js,
    format_as_csv,
    format_as_json,
    format_as_markdown,
)


class PageScraperDialog(QDialog):
    """Outil d'extraction de données sur le DOM en direct de l'onglet actif."""

    MODES: tuple[tuple[str, str], ...] = (
        ("html", "Code source complet (HTML)"),
        ("assets", "Code CSS & Scripts JS"),
        ("meta", "Résumé & Métadonnées"),
        ("text", "Texte & Titres"),
        ("links", "Liens (a[href])"),
        ("images", "Images (img[src])"),
        ("tables", "Tableaux HTML (table)"),
        ("custom", "Sélecteur CSS personnalisé"),
        ("all", "Tout (JSON complet)"),
    )

    def __init__(
        self,
        *,
        run_js: Callable[[str, Callable[[Any], None]], None],
        page_url: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Page Scraper — Arcanum")
        self.setMinimumSize(760, 560)

        self._run_js = run_js
        self._page_url = page_url
        self._data: dict[str, Any] = {}

        self._build_ui()
        QTimer.singleShot(0, self.scrape_now)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        header = QLabel(
            f"<b>Page Scraper</b> — Source : <code>{self._page_url or 'onglet actif'}</code>",
            self,
        )
        header.setWordWrap(True)
        root.addWidget(header)

        # Barre de sélection de mode
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Données à afficher :", self))

        self.mode_combo = QComboBox(self)
        for mode_id, label in self.MODES:
            self.mode_combo.addItem(label, mode_id)
        self.mode_combo.currentIndexChanged.connect(self._render_current_mode)
        mode_row.addWidget(self.mode_combo, 1)

        refresh_btn = QPushButton("Actualiser l'extraction", self)
        refresh_btn.clicked.connect(self.scrape_now)
        mode_row.addWidget(refresh_btn)
        root.addLayout(mode_row)

        # Barre sélecteur CSS personnalisé
        css_row = QHBoxLayout()
        self.selector_edit = QLineEdit(self)
        self.selector_edit.setPlaceholderText(
            "Sélecteur CSS personnalisé (ex: h2, .card a, img, [data-price])..."
        )
        self.selector_edit.returnPressed.connect(self._run_custom_selector)
        css_row.addWidget(self.selector_edit, 2)

        self.attr_combo = QComboBox(self)
        self.attr_combo.setEditable(True)
        self.attr_combo.addItems(["textContent", "href", "src", "innerHTML", "outerHTML"])
        css_row.addWidget(self.attr_combo, 1)

        run_sel_btn = QPushButton("Extraire CSS", self)
        run_sel_btn.setProperty("accent", True)
        run_sel_btn.clicked.connect(self._run_custom_selector)
        css_row.addWidget(run_sel_btn)
        root.addLayout(css_row)

        # Résultat
        self.status_label = QLabel("Extraction en cours...", self)
        root.addWidget(self.status_label)

        self.output_view = QPlainTextEdit(self)
        self.output_view.setReadOnly(True)
        mono = QFont("Consolas", 10)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.output_view.setFont(mono)
        root.addWidget(self.output_view, 1)

        # Barre d'export
        footer = QHBoxLayout()

        copy_btn = QPushButton("Copier", self)
        copy_btn.clicked.connect(self._copy_output)
        footer.addWidget(copy_btn)

        export_html_btn = QPushButton("Exporter HTML...", self)
        export_html_btn.setProperty("accent", True)
        export_html_btn.clicked.connect(self._export_html)
        footer.addWidget(export_html_btn)

        export_json_btn = QPushButton("Exporter JSON...", self)
        export_json_btn.clicked.connect(self._export_json)
        footer.addWidget(export_json_btn)

        export_csv_btn = QPushButton("Exporter CSV...", self)
        export_csv_btn.clicked.connect(self._export_csv)
        footer.addWidget(export_csv_btn)

        export_md_btn = QPushButton("Exporter Markdown...", self)
        export_md_btn.clicked.connect(self._export_markdown)
        footer.addWidget(export_md_btn)

        footer.addStretch(1)

        close_btn = QPushButton("Fermer", self)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _run_custom_selector(self) -> None:
        idx = self.mode_combo.findData("custom")
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.scrape_now()

    def scrape_now(self) -> None:
        """Lance l'extraction JavaScript sur le DOM de la page active."""
        self.status_label.setText("Extraction en cours...")
        script = build_scrape_js(
            css_selector=self.selector_edit.text(),
            attribute=self.attr_combo.currentText(),
        )
        self._run_js(script, self._on_scrape_result)

    def _on_scrape_result(self, result: Any) -> None:
        if isinstance(result, str) and result.strip():
            try:
                result = json.loads(result)
            except json.JSONDecodeError:
                result = None
        if not isinstance(result, dict):
            self._data = {}
            self.status_label.setText(
                "Impossible d'extraire cette page (essayez « Actualiser l'extraction » une fois la page chargée)."
            )
            self.output_view.setPlainText("")
            return
        self._data = result
        self._render_current_mode()

    def _current_mode_payload(self) -> tuple[str, Any, list[dict[str, Any]]]:
        """Retourne ``(resume_statut, donnees_json, lignes_csv)`` pour le mode sélectionné."""
        mode = str(self.mode_combo.currentData() or "meta")
        if not self._data:
            return ("Aucune donnée extraite.", {}, [])

        if mode == "html":
            html_code = str(self._data.get("html_source") or "")
            line_count = html_code.count("\n") + (1 if html_code else 0)
            return (
                f"Code source HTML complet — {len(html_code):,} caractères · {line_count:,} lignes",
                html_code,
                [],
            )
        if mode == "assets":
            stylesheets = self._data.get("stylesheets", [])
            scripts = self._data.get("scripts", [])
            payload = {"stylesheets": stylesheets, "scripts": scripts}
            rows = [
                {"kind": "css", **s} for s in stylesheets
            ] + [
                {"kind": "js", **sc} for sc in scripts
            ]
            return (
                f"{len(stylesheets)} feuille(s) CSS · {len(scripts)} script(s) JS",
                payload,
                rows,
            )
        if mode == "meta":
            meta = self._data.get("meta", {})
            return (
                f"Métadonnées — {meta.get('word_count', 0)} mots (~{meta.get('reading_time_min', 1)} min)",
                meta,
                [meta] if isinstance(meta, dict) else [],
            )
        if mode == "text":
            payload = {
                "headings": self._data.get("headings", []),
                "paragraphs": self._data.get("paragraphs", []),
            }
            rows = [{"type": h["level"], "text": h["text"]} for h in payload["headings"]] + [
                {"type": "p", "text": p} for p in payload["paragraphs"]
            ]
            return (
                f"{len(payload['headings'])} titre(s) · {len(payload['paragraphs'])} paragraphe(s)",
                payload,
                rows,
            )
        if mode == "links":
            links = self._data.get("links", [])
            return (f"{len(links)} lien(s) unique(s) extrait(s)", links, links)
        if mode == "images":
            imgs = self._data.get("images", [])
            return (f"{len(imgs)} image(s) extraite(s)", imgs, imgs)
        if mode == "tables":
            tables = self._data.get("tables", [])
            csv_rows: list[dict[str, Any]] = []
            for t_idx, tbl in enumerate(tables, start=1):
                headers = tbl.get("headers") or []
                for row in tbl.get("rows") or []:
                    entry: dict[str, Any] = {"table": t_idx}
                    for c_idx, cell in enumerate(row):
                        col = headers[c_idx] if c_idx < len(headers) and headers[c_idx] else f"col_{c_idx + 1}"
                        entry[col] = cell
                    csv_rows.append(entry)
            return (f"{len(tables)} tableau(x) trouvé(s)", tables, csv_rows)
        if mode == "custom":
            err = self._data.get("selector_error")
            if err:
                return (f"Erreur de sélecteur CSS : {err}", {"error": err}, [])
            custom = self._data.get("custom", [])
            return (f"{len(custom)} élément(s) correspondant(s)", custom, custom)

        return (
            "Extraction complète de la page",
            self._data,
            self._data.get("links", []),
        )

    def _render_current_mode(self) -> None:
        summary, payload, _ = self._current_mode_payload()
        self.status_label.setText(summary)
        if isinstance(payload, str):
            self.output_view.setPlainText(payload)
        else:
            self.output_view.setPlainText(format_as_json(payload))

    def _copy_output(self) -> None:
        QApplication.clipboard().setText(self.output_view.toPlainText())
        self.status_label.setText("Résultat copié dans le presse-papiers !")

    def _save_text_file(self, title: str, default_name: str, file_filter: str, content: str) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            title,
            str(Path.home() / "Downloads" / default_name),
            file_filter,
        )
        if not path_str:
            return
        Path(path_str).write_text(content, encoding="utf-8")
        QMessageBox.information(self, "Export réussi", f"Fichier enregistré :\n{path_str}")

    def _export_html(self) -> None:
        html_code = str(self._data.get("html_source") or "")
        if not html_code:
            QMessageBox.information(self, "Export HTML", "Aucun code HTML extrait pour le moment.")
            return
        self._save_text_file(
            "Exporter le code source HTML",
            "page.html",
            "HTML (*.html *.htm);;Tous les fichiers (*)",
            html_code,
        )

    def _export_json(self) -> None:
        _, payload, _ = self._current_mode_payload()
        self._save_text_file("Exporter en JSON", "scrape.json", "JSON (*.json)", format_as_json(payload))

    def _export_csv(self) -> None:
        _, _, rows = self._current_mode_payload()
        if not rows:
            QMessageBox.information(self, "Export CSV", "Aucune ligne tabulaire à exporter dans ce mode.")
            return
        self._save_text_file("Exporter en CSV", "scrape.csv", "CSV (*.csv)", format_as_csv(rows))

    def _export_markdown(self) -> None:
        self._save_text_file(
            "Exporter en Markdown",
            "page.md",
            "Markdown (*.md);;Texte (*.txt)",
            format_as_markdown(self._data),
        )
