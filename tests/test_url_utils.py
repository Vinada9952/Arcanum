"""Tests unitaires pour la résolution Omnibox et les utilitaires d'URL."""

from __future__ import annotations

from arcanum.core.url_utils import (
    build_search_url,
    extract_domain,
    format_display_url,
    is_internal_url,
    is_secure_url,
    resolve_omnibox_input,
)


def test_resolve_empty_returns_newtab() -> None:
    assert resolve_omnibox_input("") == "arcanum://newtab"
    assert resolve_omnibox_input("   ") == "arcanum://newtab"


def test_resolve_explicit_schemes() -> None:
    assert resolve_omnibox_input("https://example.org/docs") == "https://example.org/docs"
    assert resolve_omnibox_input("http://example.org") == "http://example.org"
    assert resolve_omnibox_input("arcanum://history") == "arcanum://history"
    assert resolve_omnibox_input("about:blank") == "about:blank"


def test_resolve_domains_localhost_and_ipv4() -> None:
    assert resolve_omnibox_input("python.org") == "https://python.org"
    assert resolve_omnibox_input("docs.python.org/3/library") == "https://docs.python.org/3/library"
    assert resolve_omnibox_input("localhost:8000/api") == "http://localhost:8000/api"
    assert resolve_omnibox_input("127.0.0.1:5000") == "http://127.0.0.1:5000"


def test_resolve_search_queries_and_custom_engine() -> None:
    assert resolve_omnibox_input("navigateur open source") == (
        "https://duckduckgo.com/?q=navigateur+open+source"
    )
    assert resolve_omnibox_input("python pyside6", search_engine="google") == (
        "https://www.google.com/search?q=python+pyside6"
    )
    assert (
        build_search_url("test", engine_id="custom", custom_search_url="https://search.local/?s={query}")
        == "https://search.local/?s=test"
    )


def test_resolve_bang_shortcuts() -> None:
    assert resolve_omnibox_input("!w Intelligence artificielle") == (
        "https://fr.wikipedia.org/w/index.php?search=Intelligence+artificielle"
    )
    assert resolve_omnibox_input("!gh pyside6") == "https://github.com/search?q=pyside6"
    assert resolve_omnibox_input("!mdn flexbox") == (
        "https://developer.mozilla.org/fr/search?q=flexbox"
    )


def test_url_helpers() -> None:
    assert extract_domain("https://Sub.Example.COM:8443/path") == "sub.example.com"
    assert is_internal_url("arcanum://about") is True
    assert is_internal_url("https://example.com") is False
    assert is_secure_url("https://example.com") is True
    assert is_secure_url("arcanum://newtab") is True
    assert is_secure_url("http://insecure.example") is False
    assert format_display_url("arcanum://newtab") == ""
    assert format_display_url("https://example.com") == "https://example.com"
