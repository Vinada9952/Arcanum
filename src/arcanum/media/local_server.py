"""Mini serveur HTTP local (127.0.0.1) servant des fichiers média avec support des Range.

Utilisé pour les fonds d'écran image/vidéo des pages internes ``arcanum://`` :
la lecture vidéo en boucle nécessite le seeking (requêtes ``Range``).
Seuls les fichiers explicitement enregistrés sont accessibles, via un jeton aléatoire.
"""

from __future__ import annotations

import mimetypes
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_CHUNK = 64 * 1024


class _MediaHandler(BaseHTTPRequestHandler):
    server_version = "ArcanumMedia/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_HEAD(self) -> None:  # noqa: N802
        self._serve(head_only=True)

    def do_GET(self) -> None:  # noqa: N802
        self._serve(head_only=False)

    def _serve(self, *, head_only: bool) -> None:
        key = self.path.split("?", 1)[0].lstrip("/").split("/", 1)[0]
        files: dict[str, Path] = self.server.files  # type: ignore[attr-defined]
        path = files.get(key)
        if path is None or not path.is_file():
            self.send_error(404)
            return

        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        range_header = self.headers.get("Range", "")
        if range_header.startswith("bytes=") and size > 0:
            spec = range_header[6:].split(",")[0].strip()
            first, _, last = spec.partition("-")
            try:
                if first == "":
                    start = max(0, size - int(last))
                else:
                    start = int(first)
                    end = int(last) if last else size - 1
            except ValueError:
                self.send_error(416)
                return
            end = min(end, size - 1)
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = 206

        length = end - start + 1 if size > 0 else 0
        self.send_response(status)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if head_only or length <= 0:
            return
        try:
            with path.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(_CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (ConnectionError, OSError):
            return


class LocalMediaServer:
    """Serveur média local démarré à la demande, accessible uniquement en loopback."""

    def __init__(self) -> None:
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._keys: dict[Path, str] = {}
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def _ensure_started(self) -> ThreadingHTTPServer:
        with self._lock:
            if self._server is None:
                server = ThreadingHTTPServer(("127.0.0.1", 0), _MediaHandler)
                server.daemon_threads = True
                server.files = {}  # type: ignore[attr-defined]
                self._thread = threading.Thread(
                    target=server.serve_forever, name="arcanum-media", daemon=True
                )
                self._thread.start()
                self._server = server
            return self._server

    def url_for(self, path: Path) -> str:
        """Enregistre ``path`` et retourne son URL ``http://127.0.0.1:<port>/<jeton>.<ext>``."""
        resolved = path.resolve()
        server = self._ensure_started()
        with self._lock:
            key = self._keys.get(resolved)
            if key is None:
                key = secrets.token_urlsafe(12) + resolved.suffix.lower()
                self._keys[resolved] = key
                server.files[key] = resolved  # type: ignore[attr-defined]
        return f"http://127.0.0.1:{server.server_address[1]}/{key}"

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
