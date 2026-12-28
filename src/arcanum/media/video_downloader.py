"""Moteur de téléchargement vidéo asynchrone basé sur ``yt-dlp``."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal


class _DownloadCancelled(Exception):
    """Exception interne levée pour interrompre proprement un téléchargement yt-dlp."""


QUALITY_PRESETS: tuple[tuple[str, str, str], ...] = (
    (
        "best",
        "Meilleure qualité (auto)",
        "bestvideo+bestaudio/best",
    ),
    (
        "1080p",
        "Full HD 1080p max",
        "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
    ),
    (
        "720p",
        "HD 720p max",
        "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
    ),
    (
        "480p",
        "SD 480p max",
        "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
    ),
    (
        "audio",
        "Audio uniquement (meilleur format)",
        "bestaudio/best",
    ),
)


def is_yt_dlp_available() -> bool:
    """Retourne True si le module ``yt_dlp`` est importable."""
    try:
        import yt_dlp  # noqa: F401

        return True
    except ImportError:
        return False


def has_ffmpeg() -> bool:
    """Retourne True si ``ffmpeg`` est disponible dans le PATH."""
    return shutil.which("ffmpeg") is not None


def select_format_selector(preset_id: str, *, ffmpeg_available: bool) -> str:
    """Retourne la chaîne de format yt-dlp adaptée selon la présence de ffmpeg."""
    if not ffmpeg_available:
        # Sans ffmpeg, privilégier un flux déjà muxé vidéo+audio
        fallback_map = {
            "best": "best[ext=mp4]/best",
            "1080p": "best[height<=1080][ext=mp4]/best[height<=1080]/best",
            "720p": "best[height<=720][ext=mp4]/best[height<=720]/best",
            "480p": "best[height<=480][ext=mp4]/best[height<=480]/best",
            "audio": "bestaudio/best",
        }
        if preset_id in fallback_map:
            return fallback_map[preset_id]
        return preset_id

    for pid, _label, selector in QUALITY_PRESETS:
        if pid == preset_id:
            return selector
    return preset_id


def _build_common_opts(
    *,
    referer: str = "",
    user_agent: str = "",
    cookie_file: Path | None = None,
) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if referer and referer.startswith(("http://", "https://")):
        headers["Referer"] = referer
    if user_agent:
        headers["User-Agent"] = user_agent

    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "nocolor": True,
    }
    if headers:
        opts["http_headers"] = headers
    if cookie_file is not None and cookie_file.is_file():
        opts["cookiefile"] = str(cookie_file)
    return opts


class VideoAnalyzeWorker(QThread):
    """Analyse une URL vidéo ou un flux avec ``yt-dlp`` sans bloquer l'interface."""

    analyzed = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        url: str,
        *,
        referer: str = "",
        user_agent: str = "",
        cookie_text: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.referer = referer
        self.user_agent = user_agent
        self.cookie_text = cookie_text

    def run(self) -> None:
        cookie_path: Path | None = None
        try:
            import yt_dlp

            if self.cookie_text:
                tmp = tempfile.NamedTemporaryFile(
                    mode="w", suffix=".txt", encoding="utf-8", delete=False
                )
                tmp.write(self.cookie_text)
                tmp.close()
                cookie_path = Path(tmp.name)

            opts = _build_common_opts(
                referer=self.referer,
                user_agent=self.user_agent,
                cookie_file=cookie_path,
            )
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.url, download=False)
            if not isinstance(info, dict):
                self.failed.emit("Aucune vidéo exploitable trouvée sur cette source.")
                return

            # Si c'est une playlist/page multi-vidéos, prendre la première entrée
            if "entries" in info and info["entries"]:
                entries = [e for e in info["entries"] if isinstance(e, dict)]
                if entries:
                    info = entries[0]

            formats_summary: list[dict[str, str]] = []
            seen_ids: set[str] = set()
            for fmt in reversed(info.get("formats") or []):
                fid = str(fmt.get("format_id") or "")
                if not fid or fid in seen_ids:
                    continue
                seen_ids.add(fid)
                ext = str(fmt.get("ext") or "")
                height = fmt.get("height")
                vcodec = str(fmt.get("vcodec") or "none")
                acodec = str(fmt.get("acodec") or "none")
                if vcodec == "none" and acodec == "none":
                    continue
                if vcodec == "none":
                    kind = "Audio"
                elif acodec == "none":
                    kind = f"{height}p (vidéo seule)" if height else "Vidéo seule"
                else:
                    kind = f"{height}p" if height else "Vidéo+Audio"
                note = str(fmt.get("format_note") or "")
                label = f"{kind} [{ext}] {note}".strip()
                formats_summary.append({"id": fid, "label": label})
                if len(formats_summary) >= 25:
                    break

            self.analyzed.emit(
                {
                    "title": str(info.get("title") or "Vidéo sans titre"),
                    "uploader": str(info.get("uploader") or info.get("extractor_key") or ""),
                    "duration": int(info.get("duration") or 0),
                    "extractor": str(info.get("extractor_key") or ""),
                    "formats": formats_summary,
                }
            )
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if cookie_path is not None:
                cookie_path.unlink(missing_ok=True)


class VideoDownloadWorker(QThread):
    """Télécharge une vidéo ou un flux via ``yt-dlp`` en arrière-plan avec progression."""

    progress = Signal(int, str)  # (pourcentage 0..100, texte d'état)
    completed = Signal(str)  # chemin du fichier téléchargé
    failed = Signal(str)

    def __init__(
        self,
        url: str,
        output_dir: Path,
        format_selector: str,
        *,
        referer: str = "",
        user_agent: str = "",
        cookie_text: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.output_dir = output_dir
        self.format_selector = format_selector
        self.referer = referer
        self.user_agent = user_agent
        self.cookie_text = cookie_text
        self._cancelled = False
        self._last_filename = ""

    def cancel(self) -> None:
        """Demande l'annulation propre du téléchargement en cours."""
        self._cancelled = True

    def _progress_hook(self, status: dict[str, Any]) -> None:
        if self._cancelled:
            raise _DownloadCancelled("Téléchargement annulé par l'utilisateur.")

        state = status.get("status")
        if status.get("filename"):
            self._last_filename = str(status["filename"])

        if state == "downloading":
            total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            downloaded = status.get("downloaded_bytes") or 0
            pct = int(min(100, (downloaded / total) * 100)) if total else 0
            speed = status.get("_speed_str") or ""
            eta = status.get("_eta_str") or ""
            details = f"Téléchargement : {pct}%"
            if speed:
                details += f" · {speed.strip()}"
            if eta:
                details += f" · Reste {eta.strip()}"
            self.progress.emit(pct, details)
        elif state == "finished":
            self.progress.emit(100, "Finalisation du fichier...")

    def run(self) -> None:
        cookie_path: Path | None = None
        try:
            import yt_dlp

            self.output_dir.mkdir(parents=True, exist_ok=True)
            if self.cookie_text:
                tmp = tempfile.NamedTemporaryFile(
                    mode="w", suffix=".txt", encoding="utf-8", delete=False
                )
                tmp.write(self.cookie_text)
                tmp.close()
                cookie_path = Path(tmp.name)

            ffmpeg_ok = has_ffmpeg()
            fmt = select_format_selector(self.format_selector, ffmpeg_available=ffmpeg_ok)

            opts = _build_common_opts(
                referer=self.referer,
                user_agent=self.user_agent,
                cookie_file=cookie_path,
            )
            opts.update(
                {
                    "format": fmt,
                    "outtmpl": str(self.output_dir / "%(title).120B [%(id)s].%(ext)s"),
                    "progress_hooks": [self._progress_hook],
                    "windowsfilenames": True,
                }
            )
            if ffmpeg_ok and self.format_selector != "audio":
                opts["merge_output_format"] = "mp4"

            self.progress.emit(0, "Connexion à la source vidéo...")
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.url, download=True)
                final_path = self._last_filename
                if isinstance(info, dict):
                    requested = info.get("requested_downloads") or []
                    if requested and isinstance(requested[0], dict) and requested[0].get("filepath"):
                        final_path = str(requested[0]["filepath"])
                    elif not final_path:
                        final_path = ydl.prepare_filename(info)

            self.completed.emit(final_path or str(self.output_dir))
        except _DownloadCancelled as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if cookie_path is not None:
                cookie_path.unlink(missing_ok=True)
