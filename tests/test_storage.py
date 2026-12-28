"""Tests unitaires de la couche de persistance SQLite (StorageManager)."""

from __future__ import annotations

from pathlib import Path

from arcanum.core.storage import SessionTab, StorageManager


def test_history_crud_and_deduplication(tmp_path: Path) -> None:
    storage = StorageManager(tmp_path / "test.db")
    try:
        storage.add_history("arcanum://newtab", "Nouvel onglet")
        assert storage.get_history() == []

        storage.add_history("https://python.org", "Python")
        storage.add_history("https://python.org", "Python.org")
        storage.add_history("https://duckduckgo.com", "DuckDuckGo")

        items = storage.get_history()
        assert len(items) == 2
        py_entry = next(e for e in items if e.url == "https://python.org")
        assert py_entry.visit_count == 2
        assert py_entry.title == "Python.org"

        filtered = storage.get_history(query="duck")
        assert len(filtered) == 1
        assert filtered[0].url == "https://duckduckgo.com"

        storage.delete_history_entry(py_entry.id)
        assert len(storage.get_history()) == 1

        storage.clear_history()
        assert storage.get_history() == []
    finally:
        storage.close()


def test_bookmarks_downloads_session_notes_and_stats(tmp_path: Path) -> None:
    storage = StorageManager(tmp_path / "test.db")
    try:
        # Favoris
        storage.add_bookmark("https://github.com", "GitHub", folder="Dev")
        assert storage.is_bookmarked("https://github.com") is True
        assert len(storage.get_bookmarks(folder="Dev")) == 1
        storage.remove_bookmark("https://github.com")
        assert storage.is_bookmarked("https://github.com") is False

        # Téléchargements
        dl_id = storage.add_download("https://ex.com/a.zip", "a.zip", "/tmp/a.zip", total_bytes=1000)
        storage.update_download(dl_id, received_bytes=1000, state="completed")
        dls = storage.get_downloads()
        assert len(dls) == 1
        assert dls[0].state == "completed"
        assert dls[0].received_bytes == 1000

        # Session
        tabs = [
            SessionTab(0, "https://python.org", "Python", pinned=True, is_active=False),
            SessionTab(1, "https://mdn.dev", "MDN", pinned=False, is_active=True),
        ]
        storage.save_session(tabs)
        loaded = storage.load_session()
        assert loaded == tabs

        # Notes
        note_id = storage.save_note("Idée", "Contenu initial", page_url="https://python.org")
        storage.save_note("Idée modifiée", "Contenu mis à jour", page_url="https://python.org", note_id=note_id)
        notes = storage.get_notes()
        assert len(notes) == 1
        assert notes[0].title == "Idée modifiée"
        storage.delete_note(note_id)
        assert storage.get_notes() == []

        # Statistiques Shield
        assert storage.get_stat("trackers_blocked") == 0
        assert storage.increment_stat("trackers_blocked", 5) == 5
        assert storage.increment_stat("trackers_blocked", 3) == 8
    finally:
        storage.close()
