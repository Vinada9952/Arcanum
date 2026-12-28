"""Couche de persistance SQLite d'Arcanum.

Gère l'historique de navigation, les favoris, l'historique des téléchargements,
la sauvegarde de session, le bloc-notes latéral et les statistiques Arcanum Shield.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HistoryEntry:
    """Entrée d'historique de navigation."""

    id: int
    url: str
    title: str
    visited_at: float
    visit_count: int


@dataclass(frozen=True)
class BookmarkEntry:
    """Favori enregistré par l'utilisateur."""

    id: int
    url: str
    title: str
    folder: str
    created_at: float


@dataclass(frozen=True)
class DownloadEntry:
    """Enregistrement d'un téléchargement."""

    id: int
    url: str
    filename: str
    save_path: str
    total_bytes: int
    received_bytes: int
    state: str
    started_at: float


@dataclass(frozen=True)
class SessionTab:
    """Onglet sauvegardé pour la restauration de session (avec espace et îlot d'onglets)."""

    position: int
    url: str
    title: str
    pinned: bool
    is_active: bool
    workspace_id: str = "personal"
    group_id: str = ""
    group_name: str = ""
    group_color: str = ""
    group_collapsed: bool = False


@dataclass(frozen=True)
class NoteEntry:
    """Note rapide enregistrée dans le panneau latéral."""

    id: int
    title: str
    content: str
    page_url: str
    updated_at: float


class StorageManager:
    """Gestionnaire SQLite thread-safe léger pour toutes les données locales."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA temp_store=MEMORY;")
        self._conn.execute("PRAGMA cache_size=-8000;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()

    def _init_schema(self) -> None:
        """Crée les tables SQLite si elles n'existent pas encore."""
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL DEFAULT '',
                    visited_at REAL NOT NULL,
                    visit_count INTEGER NOT NULL DEFAULT 1
                );

                CREATE INDEX IF NOT EXISTS idx_history_visited_at
                    ON history(visited_at DESC);

                CREATE TABLE IF NOT EXISTS bookmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL DEFAULT '',
                    folder TEXT NOT NULL DEFAULT 'Barre de favoris',
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    save_path TEXT NOT NULL,
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    received_bytes INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL DEFAULT 'in_progress',
                    started_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_tabs (
                    position INTEGER PRIMARY KEY,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    workspace_id TEXT NOT NULL DEFAULT 'personal',
                    group_id TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    group_color TEXT NOT NULL DEFAULT '',
                    group_collapsed INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL DEFAULT 'Sans titre',
                    content TEXT NOT NULL DEFAULT '',
                    page_url TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS privacy_stats (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            # Migration douce pour les bases SQLite créées avant les espaces / îlots d'onglets
            existing_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(session_tabs)").fetchall()
            }
            migrations = [
                ("workspace_id", "TEXT NOT NULL DEFAULT 'personal'"),
                ("group_id", "TEXT NOT NULL DEFAULT ''"),
                ("group_name", "TEXT NOT NULL DEFAULT ''"),
                ("group_color", "TEXT NOT NULL DEFAULT ''"),
                ("group_collapsed", "INTEGER NOT NULL DEFAULT 0"),
            ]
            for col_name, col_def in migrations:
                if col_name not in existing_cols:
                    self._conn.execute(f"ALTER TABLE session_tabs ADD COLUMN {col_name} {col_def}")

    def close(self) -> None:
        """Ferme proprement la connexion SQLite."""
        self._conn.close()

    # ------------------------------------------------------------------ #
    # Historique                                                          #
    # ------------------------------------------------------------------ #
    def add_history(self, url: str, title: str = "") -> None:
        """Ajoute ou met à jour une visite dans l'historique."""
        if not url or url.startswith("arcanum://"):
            return
        now = time.time()
        clean_title = title.strip() or url
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO history (url, title, visited_at, visit_count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(url) DO UPDATE SET
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE history.title END,
                    visited_at = excluded.visited_at,
                    visit_count = history.visit_count + 1
                """,
                (url, clean_title, now),
            )

    def get_history(self, limit: int = 200, query: str = "") -> list[HistoryEntry]:
        """Retourne l'historique le plus récent, éventuellement filtré."""
        if query.strip():
            like = f"%{query.strip()}%"
            rows = self._conn.execute(
                """
                SELECT id, url, title, visited_at, visit_count
                FROM history
                WHERE url LIKE ? OR title LIKE ?
                ORDER BY visited_at DESC
                LIMIT ?
                """,
                (like, like, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, url, title, visited_at, visit_count
                FROM history
                ORDER BY visited_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [HistoryEntry(**dict(row)) for row in rows]

    def delete_history_entry(self, entry_id: int) -> None:
        """Supprime une entrée d'historique par son identifiant."""
        with self._conn:
            self._conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))

    def clear_history(self, older_than_seconds: float | None = None) -> None:
        """Efface tout l'historique ou uniquement les visites récentes (ex: dernière heure)."""
        with self._conn:
            if older_than_seconds is None:
                self._conn.execute("DELETE FROM history")
            else:
                cutoff = time.time() - older_than_seconds
                self._conn.execute("DELETE FROM history WHERE visited_at >= ?", (cutoff,))

    # ------------------------------------------------------------------ #
    # Favoris                                                             #
    # ------------------------------------------------------------------ #
    def add_bookmark(self, url: str, title: str = "", folder: str = "Barre de favoris") -> int:
        """Ajoute ou met à jour un favori et retourne son identifiant."""
        now = time.time()
        clean_title = title.strip() or url
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO bookmarks (url, title, folder, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    title = excluded.title,
                    folder = excluded.folder
                """,
                (url, clean_title, folder, now),
            )
            return int(cur.lastrowid or 0)

    def remove_bookmark(self, url: str) -> None:
        """Supprime un favori par son URL."""
        with self._conn:
            self._conn.execute("DELETE FROM bookmarks WHERE url = ?", (url,))

    def is_bookmarked(self, url: str) -> bool:
        """Vérifie si une URL est déjà enregistrée dans les favoris."""
        row = self._conn.execute("SELECT 1 FROM bookmarks WHERE url = ?", (url,)).fetchone()
        return row is not None

    def get_bookmarks(self, query: str = "", folder: str | None = None) -> list[BookmarkEntry]:
        """Retourne les favoris enregistrés, avec filtres optionnels."""
        clauses: list[str] = []
        params: list[object] = []
        if query.strip():
            like = f"%{query.strip()}%"
            clauses.append("(url LIKE ? OR title LIKE ?)")
            params.extend([like, like])
        if folder:
            clauses.append("folder = ?")
            params.append(folder)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT id, url, title, folder, created_at FROM bookmarks {where} ORDER BY created_at DESC",
            params,
        ).fetchall()
        return [BookmarkEntry(**dict(row)) for row in rows]

    # ------------------------------------------------------------------ #
    # Téléchargements                                                     #
    # ------------------------------------------------------------------ #
    def add_download(
        self,
        url: str,
        filename: str,
        save_path: str,
        total_bytes: int = 0,
        state: str = "in_progress",
    ) -> int:
        """Enregistre un nouveau téléchargement."""
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO downloads (url, filename, save_path, total_bytes, received_bytes, state, started_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (url, filename, save_path, total_bytes, state, time.time()),
            )
            return int(cur.lastrowid or 0)

    def update_download(
        self,
        download_id: int,
        *,
        received_bytes: int | None = None,
        total_bytes: int | None = None,
        state: str | None = None,
    ) -> None:
        """Met à jour la progression ou l'état d'un téléchargement."""
        updates: list[str] = []
        params: list[object] = []
        if received_bytes is not None:
            updates.append("received_bytes = ?")
            params.append(received_bytes)
        if total_bytes is not None:
            updates.append("total_bytes = ?")
            params.append(total_bytes)
        if state is not None:
            updates.append("state = ?")
            params.append(state)
        if not updates:
            return
        params.append(download_id)
        with self._conn:
            self._conn.execute(
                f"UPDATE downloads SET {', '.join(updates)} WHERE id = ?",
                params,
            )

    def get_downloads(self, limit: int = 100) -> list[DownloadEntry]:
        """Retourne les téléchargements récents."""
        rows = self._conn.execute(
            """
            SELECT id, url, filename, save_path, total_bytes, received_bytes, state, started_at
            FROM downloads
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [DownloadEntry(**dict(row)) for row in rows]

    def clear_downloads(self) -> None:
        """Vide l'historique des téléchargements."""
        with self._conn:
            self._conn.execute("DELETE FROM downloads")

    # ------------------------------------------------------------------ #
    # Restauration de session                                             #
    # ------------------------------------------------------------------ #
    def save_session(self, tabs: list[SessionTab]) -> None:
        """Sauvegarde la liste des onglets ouverts (tous espaces & îlots confondus)."""
        with self._conn:
            self._conn.execute("DELETE FROM session_tabs")
            self._conn.executemany(
                """
                INSERT INTO session_tabs (
                    position, url, title, pinned, is_active,
                    workspace_id, group_id, group_name, group_color, group_collapsed
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        tab.position,
                        tab.url,
                        tab.title,
                        int(tab.pinned),
                        int(tab.is_active),
                        tab.workspace_id,
                        tab.group_id,
                        tab.group_name,
                        tab.group_color,
                        int(tab.group_collapsed),
                    )
                    for tab in tabs
                ],
            )

    def load_session(self) -> list[SessionTab]:
        """Charge les onglets de la dernière session enregistrée."""
        rows = self._conn.execute(
            """
            SELECT position, url, title, pinned, is_active,
                   workspace_id, group_id, group_name, group_color, group_collapsed
            FROM session_tabs
            ORDER BY position ASC
            """
        ).fetchall()
        return [
            SessionTab(
                position=int(row["position"]),
                url=str(row["url"]),
                title=str(row["title"]),
                pinned=bool(row["pinned"]),
                is_active=bool(row["is_active"]),
                workspace_id=str(row["workspace_id"] or "personal"),
                group_id=str(row["group_id"] or ""),
                group_name=str(row["group_name"] or ""),
                group_color=str(row["group_color"] or ""),
                group_collapsed=bool(row["group_collapsed"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # Bloc-notes latéral                                                  #
    # ------------------------------------------------------------------ #
    def save_note(
        self,
        title: str,
        content: str,
        page_url: str = "",
        note_id: int | None = None,
    ) -> int:
        """Crée ou met à jour une note rapide."""
        now = time.time()
        clean_title = title.strip() or "Note rapide"
        with self._conn:
            if note_id is None:
                cur = self._conn.execute(
                    """
                    INSERT INTO notes (title, content, page_url, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (clean_title, content, page_url, now),
                )
                return int(cur.lastrowid or 0)
            self._conn.execute(
                """
                UPDATE notes
                SET title = ?, content = ?, page_url = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_title, content, page_url, now, note_id),
            )
            return note_id

    def get_notes(self) -> list[NoteEntry]:
        """Retourne toutes les notes triées par dernière modification."""
        rows = self._conn.execute(
            "SELECT id, title, content, page_url, updated_at FROM notes ORDER BY updated_at DESC"
        ).fetchall()
        return [NoteEntry(**dict(row)) for row in rows]

    def delete_note(self, note_id: int) -> None:
        """Supprime une note par son identifiant."""
        with self._conn:
            self._conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    # ------------------------------------------------------------------ #
    # Statistiques de vie privée                                          #
    # ------------------------------------------------------------------ #
    def increment_stat(self, key: str, delta: int = 1) -> int:
        """Incrémente un compteur persistant (ex: trackers_blocked)."""
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO privacy_stats (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = privacy_stats.value + excluded.value
                """,
                (key, delta),
            )
        return self.get_stat(key)

    def get_stat(self, key: str) -> int:
        """Lit la valeur actuelle d'une statistique."""
        try:
            row = self._conn.execute(
                "SELECT value FROM privacy_stats WHERE key = ?", (key,)
            ).fetchone()
            return int(row["value"]) if row else 0
        except sqlite3.ProgrammingError:
            return 0
