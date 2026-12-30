"""Fenêtre du téléchargeur vidéo intégré (yt-dlp + détecteur de flux réseau/DOM)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from arcanum.media.sniffer import build_dom_media_scan_js
from arcanum.media.video_downloader import (
    QUALITY_PRESETS,
    VideoAnalyzeWorker,
    VideoDownloadWorker,
    has_ffmpeg,
    is_yt_dlp_available,
)


def _format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "Inconnue"
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}h {mins:02d}m {secs:02d}s"
    return f"{mins}m {secs:02d}s"


class VideoDownloaderDialog(QDialog):
    """Dialogue permettant de télécharger n'importe quelle vidéo ou flux de la page ouverte."""

    def __init__(
        self,
        *,
        page_url: str,
        sniffed_streams: list[tuple[str, str]],
        default_output_dir: str,
        user_agent: str,
        run_js: Callable[[str, Callable[[Any], None]], None],
        export_cookies_netscape: Callable[[], str],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Téléchargeur Vidéo (yt-dlp) — Arcanum")
        self.setMinimumSize(680, 440)

        self._page_url = page_url
        self._sniffed_streams = list(sniffed_streams)
        self._default_output_dir = default_output_dir
        self._user_agent = user_agent
        self._run_js = run_js
        self._export_cookies = export_cookies_netscape

        self._analyze_worker: VideoAnalyzeWorker | None = None
        self._download_worker: VideoDownloadWorker | None = None
        self._seen_urls: set[str] = set()

        self._build_ui()
        self._populate_initial_sources()
        QTimer.singleShot(0, self._scan_dom_media)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        intro = QLabel(
            "<b>Téléchargeur vidéo intégré (yt-dlp)</b> — Choisissez la page courante, un flux "
            "vidéo détecté (.m3u8, .mpd, .mp4, iframe) ou collez n'importe quelle URL vidéo.",
            self,
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(10)

        # Sélecteur de source vidéo (éditable)
        source_row = QHBoxLayout()
        self.source_combo = QComboBox(self)
        self.source_combo.setEditable(True)
        self.source_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        source_row.addWidget(self.source_combo, 1)

        self.analyze_btn = QPushButton("Analyser", self)
        self.analyze_btn.clicked.connect(self._start_analyze)
        source_row.addWidget(self.analyze_btn)
        form.addRow("Source / Flux vidéo :", source_row)

        # Qualité / Format
        self.quality_combo = QComboBox(self)
        self._reset_quality_presets()
        form.addRow("Qualité / Format :", self.quality_combo)

        # Dossier de destination
        dir_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit(self._default_output_dir, self)
        dir_row.addWidget(self.output_dir_edit, 1)

        browse_btn = QPushButton("Parcourir...", self)
        browse_btn.clicked.connect(self._browse_dir)
        dir_row.addWidget(browse_btn)

        open_dir_btn = QPushButton("Ouvrir", self)
        open_dir_btn.clicked.connect(self._open_output_dir)
        dir_row.addWidget(open_dir_btn)
        form.addRow("Enregistrer dans :", dir_row)

        root.addLayout(form)

        self.use_cookies_cb = QCheckBox(
            "Transmettre les cookies de l'espace actif (utile pour vidéos privées / connectées)",
            self,
        )
        self.use_cookies_cb.setChecked(True)
        root.addWidget(self.use_cookies_cb)

        # Zone d'infos vidéo
        self.info_label = QLabel("", self)
        self.info_label.setWordWrap(True)
        root.addWidget(self.info_label)

        # Progression
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        if not is_yt_dlp_available():
            self.status_label.setText(
                "Attention : yt-dlp n'est pas installé. Installez-le via : winget install --source winget --id yt-dlp.yt-dlp"
            )
        elif not has_ffmpeg():
            self.status_label.setText(
                "Prêt (astuce : installer ffmpeg permet de fusionner les flux 1080p+/4K séparés)."
            )
        else:
            self.status_label.setText("Prêt (yt-dlp + ffmpeg détectés).")

        root.addStretch(1)

        # Boutons
        footer = QHBoxLayout()
        self.cancel_dl_btn = QPushButton("Annuler le téléchargement", self)
        self.cancel_dl_btn.setEnabled(False)
        self.cancel_dl_btn.clicked.connect(self._cancel_download)
        footer.addWidget(self.cancel_dl_btn)

        footer.addStretch(1)

        close_btn = QPushButton("Fermer", self)
        close_btn.clicked.connect(self.reject)
        footer.addWidget(close_btn)

        self.download_btn = QPushButton("Télécharger", self)
        self.download_btn.setProperty("accent", True)
        self.download_btn.setEnabled(is_yt_dlp_available())
        self.download_btn.clicked.connect(self._start_download)
        footer.addWidget(self.download_btn)
        root.addLayout(footer)

    def _reset_quality_presets(self) -> None:
        self.quality_combo.clear()
        for preset_id, label, _sel in QUALITY_PRESETS:
            self.quality_combo.addItem(label, preset_id)

    def _add_source_option(self, url: str, label: str) -> None:
        clean = url.strip()
        if not clean or not clean.startswith(("http://", "https://")) or clean in self._seen_urls:
            return
        self._seen_urls.add(clean)
        display = f"[{label}] {clean}" if label else clean
        self.source_combo.addItem(display, clean)

    def _populate_initial_sources(self) -> None:
        if self._page_url.startswith(("http://", "https://")):
            self._add_source_option(self._page_url, "Page active")
        for url, label in self._sniffed_streams:
            self._add_source_option(url, label)
        if self.source_combo.count() > 0:
            self.source_combo.setCurrentIndex(0)

    def _scan_dom_media(self) -> None:
        if not self._page_url.startswith(("http://", "https://")):
            return
        self._run_js(build_dom_media_scan_js(), self._on_dom_scan_done)

    def _on_dom_scan_done(self, result: Any) -> None:
        items = result
        if isinstance(result, str) and result.strip():
            try:
                items = json.loads(result)
            except json.JSONDecodeError:
                return
        if not isinstance(items, list):
            return
        added = 0
        for entry in items:
            if isinstance(entry, dict) and entry.get("url"):
                before = len(self._seen_urls)
                self._add_source_option(str(entry["url"]), str(entry.get("label") or "Flux DOM"))
                if len(self._seen_urls) > before:
                    added += 1
        if added > 0:
            self.status_label.setText(
                f"{len(self._seen_urls)} source(s) vidéo/flux disponible(s) sur cette page."
            )

    def _current_target_url(self) -> str:
        text = self.source_combo.currentText().strip()
        idx = self.source_combo.currentIndex()
        if idx >= 0 and self.source_combo.itemText(idx) == text:
            data = self.source_combo.itemData(idx)
            if data:
                return str(data)
        return text

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Choisir le dossier de téléchargement", self.output_dir_edit.text()
        )
        if chosen:
            self.output_dir_edit.setText(chosen)

    def _open_output_dir(self) -> None:
        path = Path(self.output_dir_edit.text().strip() or self._default_output_dir).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _cookie_payload(self) -> str:
        return self._export_cookies() if self.use_cookies_cb.isChecked() else ""

    def _start_analyze(self) -> None:
        url = self._current_target_url()
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "URL invalide", "Veuillez saisir ou choisir une URL HTTP(S).")
            return
        self.analyze_btn.setEnabled(False)
        self.status_label.setText("Analyse de la vidéo via yt-dlp...")

        self._analyze_worker = VideoAnalyzeWorker(
            url,
            referer=self._page_url,
            user_agent=self._user_agent,
            cookie_text=self._cookie_payload(),
            parent=self,
        )
        self._analyze_worker.analyzed.connect(self._on_analyzed)
        self._analyze_worker.failed.connect(self._on_analyze_failed)
        self._analyze_worker.start()

    def _on_analyzed(self, info: dict[str, Any]) -> None:
        self.analyze_btn.setEnabled(True)
        title = info.get("title", "Vidéo")
        uploader = info.get("uploader", "")
        dur = _format_duration(int(info.get("duration") or 0))
        extractor = info.get("extractor", "")
        meta = f"<b>{title}</b>"
        if uploader:
            meta += f" — {uploader}"
        meta += f" · Durée : {dur}"
        if extractor:
            meta += f" ({extractor})"
        self.info_label.setText(meta)

        self._reset_quality_presets()
        formats = info.get("formats") or []
        if formats:
            self.quality_combo.insertSeparator(self.quality_combo.count())
            for fmt in formats:
                self.quality_combo.addItem(f"Format {fmt['id']} — {fmt['label']}", fmt["id"])
        self.status_label.setText(f"Analyse terminée ({len(formats)} format(s) détecté(s)).")

    def _on_analyze_failed(self, err: str) -> None:
        self.analyze_btn.setEnabled(True)
        self.status_label.setText(f"Échec de l'analyse : {err}")

    def _start_download(self) -> None:
        url = self._current_target_url()
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "URL invalide", "Veuillez saisir ou choisir une URL HTTP(S).")
            return
        out_dir = Path(self.output_dir_edit.text().strip() or self._default_output_dir).expanduser()
        fmt = str(self.quality_combo.currentData() or "best")

        self.download_btn.setEnabled(False)
        self.analyze_btn.setEnabled(False)
        self.cancel_dl_btn.setEnabled(True)
        self.progress_bar.setValue(0)
        self.status_label.setText("Démarrage du téléchargement...")

        self._download_worker = VideoDownloadWorker(
            url,
            out_dir,
            fmt,
            referer=self._page_url,
            user_agent=self._user_agent,
            cookie_text=self._cookie_payload(),
            parent=self,
        )
        self._download_worker.progress.connect(self._on_download_progress)
        self._download_worker.completed.connect(self._on_download_completed)
        self._download_worker.failed.connect(self._on_download_failed)
        self._download_worker.start()

    def _cancel_download(self) -> None:
        if self._download_worker is not None and self._download_worker.isRunning():
            self._download_worker.cancel()
            self.status_label.setText("Annulation en cours...")

    def _on_download_progress(self, pct: int, message: str) -> None:
        self.progress_bar.setValue(pct)
        self.status_label.setText(message)

    def _on_download_completed(self, filepath: str) -> None:
        self.download_btn.setEnabled(True)
        self.analyze_btn.setEnabled(True)
        self.cancel_dl_btn.setEnabled(False)
        self.progress_bar.setValue(100)
        self.status_label.setText(f"Téléchargement terminé : {filepath}")
        QMessageBox.information(self, "Vidéo téléchargée", f"Fichier enregistré :\n{filepath}")

    def _on_download_failed(self, error: str) -> None:
        self.download_btn.setEnabled(True)
        self.analyze_btn.setEnabled(True)
        self.cancel_dl_btn.setEnabled(False)
        self.status_label.setText(f"Erreur : {error}")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if self._download_worker is not None and self._download_worker.isRunning():
            self._download_worker.cancel()
            self._download_worker.wait(2000)
        if self._analyze_worker is not None and self._analyze_worker.isRunning():
            self._analyze_worker.wait(1000)
        super().closeEvent(event)
