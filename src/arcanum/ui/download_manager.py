"""Gestionnaire de téléchargements connecté au profil Qt WebEngine."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest

from arcanum.core.config import ConfigManager
from arcanum.core.events import Event, EventBus
from arcanum.core.storage import StorageManager


def _unique_path(directory: Path, filename: str) -> Path:
    """Évite d'écraser un fichier existant en ajoutant ``(1)``, ``(2)``, etc."""
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    index = 1
    while True:
        alt = directory / f"{stem} ({index}){suffix}"
        if not alt.exists():
            return alt
        index += 1


class DownloadManager(QObject):
    """Accepte, suit et persiste les téléchargements initiés dans le navigateur."""

    downloads_changed = Signal()
    status_message = Signal(str)

    def __init__(
        self,
        config_manager: ConfigManager,
        storage: StorageManager,
        event_bus: EventBus,
        *,
        is_private: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self.storage = storage
        self.event_bus = event_bus
        self.is_private = is_private
        self._active_requests: dict[int, QWebEngineDownloadRequest] = {}

    def handle_download_requested(self, request: QWebEngineDownloadRequest) -> None:
        """Slot relié à ``QWebEngineProfile.downloadRequested``."""
        target_dir = Path(self.config_manager.config.download_dir).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)

        suggested = request.downloadFileName() or "telechargement"
        target_path = _unique_path(target_dir, suggested)
        request.setDownloadDirectory(str(target_path.parent))
        request.setDownloadFileName(target_path.name)

        download_id = -1
        if not self.is_private:
            download_id = self.storage.add_download(
                url=request.url().toString(),
                filename=target_path.name,
                save_path=str(target_path),
                total_bytes=int(request.totalBytes()),
                state="in_progress",
            )
            self._active_requests[download_id] = request

        request.receivedBytesChanged.connect(
            lambda did=download_id, req=request: self._on_progress(did, req)
        )
        request.stateChanged.connect(
            lambda state, did=download_id, req=request: self._on_state_changed(did, req, state)
        )
        request.accept()

        self.status_message.emit(f"Téléchargement démarré : {target_path.name}")
        self.event_bus.emit(Event.DOWNLOAD_STARTED, filename=target_path.name, path=str(target_path))
        self.downloads_changed.emit()

    def _on_progress(self, download_id: int, request: QWebEngineDownloadRequest) -> None:
        if download_id > 0:
            self.storage.update_download(
                download_id,
                received_bytes=int(request.receivedBytes()),
                total_bytes=int(request.totalBytes()),
            )
        self.downloads_changed.emit()

    def _on_state_changed(
        self,
        download_id: int,
        request: QWebEngineDownloadRequest,
        state: QWebEngineDownloadRequest.DownloadState,
    ) -> None:
        state_map = {
            QWebEngineDownloadRequest.DownloadState.DownloadRequested: "requested",
            QWebEngineDownloadRequest.DownloadState.DownloadInProgress: "in_progress",
            QWebEngineDownloadRequest.DownloadState.DownloadCompleted: "completed",
            QWebEngineDownloadRequest.DownloadState.DownloadCancelled: "cancelled",
            QWebEngineDownloadRequest.DownloadState.DownloadInterrupted: "interrupted",
        }
        state_str = state_map.get(state, "unknown")
        if download_id > 0:
            self.storage.update_download(
                download_id,
                received_bytes=int(request.receivedBytes()),
                total_bytes=int(request.totalBytes()),
                state=state_str,
            )
        if state_str in ("completed", "cancelled", "interrupted"):
            self._active_requests.pop(download_id, None)
            if state_str == "completed":
                self.status_message.emit(f"Téléchargement terminé : {request.downloadFileName()}")
        self.event_bus.emit(Event.DOWNLOAD_UPDATED, download_id=download_id, state=state_str)
        self.downloads_changed.emit()

    def cancel_download(self, download_id: int) -> None:
        """Annule un téléchargement en cours."""
        req = self._active_requests.get(download_id)
        if req is not None:
            req.cancel()
