"""Tests unitaires pour Arcanum Shield (bloqueur de pisteurs et nettoyage d'URL)."""

from __future__ import annotations

from pathlib import Path

from arcanum.privacy.blocklist import TrackerBlocker, strip_tracking_parameters


def test_default_blocklist_blocks_trackers_and_subdomains() -> None:
    blocker = TrackerBlocker()
    assert blocker.rule_count >= 70
    assert blocker.should_block("https://doubleclick.net/ad.js", "https://news.example") is True
    assert (
        blocker.should_block("https://ads.sub.doubleclick.net/pixel.gif", "https://news.example")
        is True
    )
    assert blocker.should_block("https://www.google-analytics.com/g/collect", "https://site.fr") is True
    assert blocker.should_block("https://docs.python.org/3/", "https://docs.python.org") is False

    # Blocage spécifique aux endpoints publicitaires YouTube
    assert (
        blocker.should_block(
            "https://www.youtube.com/api/stats/ads?adformat=15", "https://www.youtube.com/watch?v=1"
        )
        is True
    )
    assert (
        blocker.should_block(
            "https://www.youtube.com/youtubei/v1/player/ad_break?key=abc",
            "https://www.youtube.com/watch?v=1",
        )
        is True
    )
    assert (
        blocker.should_block(
            "https://rr1---sn.googlevideo.com/videoplayback?expire=1&adformat=15_2_1",
            "https://www.youtube.com/watch?v=1",
        )
        is True
    )
    assert (
        blocker.should_block(
            "https://rr1---sn.googlevideo.com/videoplayback?expire=1&itag=248",
            "https://www.youtube.com/watch?v=1",
        )
        is False
    )


def test_blocker_respects_disabled_state_and_allowlist() -> None:
    blocker = TrackerBlocker()
    blocker.allow_site("https://trusted.example/page")
    assert blocker.is_site_allowed("https://trusted.example/other") is True
    assert (
        blocker.should_block("https://doubleclick.net/banner.js", "https://trusted.example/article")
        is False
    )

    blocker.disallow_site("trusted.example")
    assert (
        blocker.should_block("https://doubleclick.net/banner.js", "https://trusted.example/article")
        is True
    )

    blocker.enabled = False
    assert (
        blocker.should_block("https://doubleclick.net/banner.js", "https://trusted.example/article")
        is False
    )


def test_custom_blocklist_file_loading(tmp_path: Path) -> None:
    custom = tmp_path / "custom.txt"
    custom.write_text(
        "# Commentaire\ntracker.custom.test\n0.0.0.0 hosts-format.test # inline\n",
        encoding="utf-8",
    )
    blocker = TrackerBlocker(blocklist_files=[custom])
    assert blocker.rule_count == 2
    assert blocker.should_block("https://api.tracker.custom.test/ping") is True
    assert blocker.should_block("https://hosts-format.test/script.js") is True


def test_strip_tracking_parameters() -> None:
    dirty = (
        "https://example.org/article?id=42&utm_source=newsletter&utm_medium=email"
        "&fbclid=XYZ123&page=2&gclid=ABC"
    )
    cleaned, removed = strip_tracking_parameters(dirty)
    assert removed == 4
    assert cleaned == "https://example.org/article?id=42&page=2"

    clean_url = "https://example.org/search?q=arcanum&lang=fr"
    unchanged, count = strip_tracking_parameters(clean_url)
    assert count == 0
    assert unchanged == clean_url

    internal, internal_count = strip_tracking_parameters("arcanum://newtab?utm_source=test")
    assert internal_count == 0
    assert internal == "arcanum://newtab?utm_source=test"


def test_fast_host_blocking_and_cache_invalidation() -> None:
    blocker = TrackerBlocker()
    assert blocker.should_block_host("ads.doubleclick.net", "", "example.org") is True
    assert blocker.should_block_host("docs.python.org", "", "docs.python.org") is False
    # Vérifier que le cache est invalidé lorsqu'on ajoute un domaine ou une liste blanche
    blocker.allow_site("example.org")
    assert blocker.should_block_host("ads.doubleclick.net", "", "example.org") is False
    blocker.add_blocked_domain("newtracker.example")
    assert blocker.should_block_host("sub.newtracker.example", "", "other.org") is True
