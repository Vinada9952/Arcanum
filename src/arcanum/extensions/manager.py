"""Gestionnaire d'extensions Web (WebExtensions manifest.json & Userscripts .user.js).

Permet aux utilisateurs d'installer, activer, désactiver et supprimer :
1. Des extensions Web décompressées (dossier avec ``manifest.json``) ou archives ``.zip``
   (support complet des ``content_scripts`` JS et CSS, ``matches``, ``exclude_matches``, ``run_at``).
2. Des Userscripts standards (``.user.js``, format Tampermonkey / Greasemonkey).
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineScript

from arcanum.extensions.matcher import pattern_to_regex_source

logger = logging.getLogger(__name__)

EXTENSION_SCRIPT_PREFIX = "arcanum_ext_"

_USERSCRIPT_BLOCK_RE = re.compile(
    r"//\s*==UserScript==(.*?)//\s*==/UserScript==",
    re.DOTALL | re.IGNORECASE,
)
_USERSCRIPT_META_RE = re.compile(r"^\s*//\s*@([a-zA-Z0-9_-]+)\s+(.*)$")


@dataclass(frozen=True)
class ContentScriptSpec:
    """Un groupe de scripts/styles injectés par une extension sur certains sites."""

    matches: list[str]
    exclude_matches: list[str] = field(default_factory=list)
    js_files: list[Path] = field(default_factory=list)
    css_files: list[Path] = field(default_factory=list)
    run_at: str = "document_idle"
    all_frames: bool = False


@dataclass
class ExtensionRecord:
    """Représentation d'une extension Web ou d'un Userscript installé."""

    id: str
    name: str
    version: str
    description: str
    author: str
    kind: str  # "webext" ou "userscript"
    source_path: Path
    enabled: bool = True
    content_scripts: list[ContentScriptSpec] = field(default_factory=list)
    matches_summary: list[str] = field(default_factory=list)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "extension"


def parse_userscript_metadata(code: str, fallback_name: str = "Userscript") -> dict[str, object]:
    """Extrait les métadonnées ``==UserScript==`` d'un fichier ``.user.js``."""
    meta: dict[str, object] = {
        "name": fallback_name,
        "version": "1.0.0",
        "description": "Userscript installé par l'utilisateur.",
        "author": "Communauté",
        "matches": [],
        "excludes": [],
        "run_at": "document_idle",
    }
    block_match = _USERSCRIPT_BLOCK_RE.search(code)
    if not block_match:
        meta["matches"] = ["<all_urls>"]
        return meta

    matches: list[str] = []
    excludes: list[str] = []
    for line in block_match.group(1).splitlines():
        m = _USERSCRIPT_META_RE.match(line)
        if not m:
            continue
        key = m.group(1).lower()
        val = m.group(2).strip()
        if key == "name":
            meta["name"] = val
        elif key == "version":
            meta["version"] = val
        elif key == "description":
            meta["description"] = val
        elif key == "author":
            meta["author"] = val
        elif key in ("match", "include"):
            matches.append(val)
        elif key in ("exclude", "exclude-match"):
            excludes.append(val)
        elif key == "run-at":
            meta["run_at"] = val.replace("-", "_")

    meta["matches"] = matches or ["<all_urls>"]
    meta["excludes"] = excludes
    return meta


def _wrap_script_with_matcher(
    *,
    ext_id: str,
    matches: list[str],
    excludes: list[str],
    css_payloads: list[str],
    js_payloads: list[str],
) -> str:
    """Enveloppe CSS + JS d'une extension avec filtrage d'URL et isolation d'erreurs."""
    inc_regexes = [pattern_to_regex_source(p) for p in matches]
    exc_regexes = [pattern_to_regex_source(p) for p in excludes]
    inc_json = json.dumps(inc_regexes)
    exc_json = json.dumps(exc_regexes)
    css_json = json.dumps("\n".join(css_payloads))
    style_id = json.dumps(f"arcanum-ext-css-{ext_id}")

    joined_js = "\n;\n".join(js_payloads)

    return f"""
(() => {{
    const url = location.href || '';
    if (!url || location.protocol === 'arcanum:') return;
    const includes = {inc_json}.map(r => new RegExp(r, 'i'));
    const excludes = {exc_json}.map(r => new RegExp(r, 'i'));
    if (!includes.some(r => r.test(url))) return;
    if (excludes.some(r => r.test(url))) return;

    const cssText = {css_json};
    if (cssText) {{
        const injectStyle = () => {{
            const sid = {style_id};
            let el = document.getElementById(sid);
            if (!el) {{
                el = document.createElement('style');
                el.id = sid;
                (document.head || document.documentElement).appendChild(el);
            }}
            el.textContent = cssText;
        }};
        if (document.readyState === 'loading') {{
            document.addEventListener('DOMContentLoaded', injectStyle, {{ once: true }});
        }} else {{
            injectStyle();
        }}
    }}

    try {{
        // Alias léger GM_addStyle pour compatibilité Userscripts courants
        const GM_addStyle = (css) => {{
            const st = document.createElement('style');
            st.textContent = css;
            (document.head || document.documentElement).appendChild(st);
            return st;
        }};
        {joined_js}
    }} catch (err) {{
        console.error('[Arcanum Extension {ext_id}]', err);
    }}
}})();
"""


class ExtensionManager:
    """Gère l'installation, l'activation et l'injection Chromium des extensions Web & Userscripts."""

    def __init__(self, extensions_dir: Path) -> None:
        self.extensions_dir = extensions_dir
        self.webext_dir = self.extensions_dir / "webext"
        self.userscripts_dir = self.extensions_dir / "userscripts"
        self.state_path = self.extensions_dir / "extensions_state.json"

        self.webext_dir.mkdir(parents=True, exist_ok=True)
        self.userscripts_dir.mkdir(parents=True, exist_ok=True)

        self._enabled_state: dict[str, bool] = self._load_state()
        self._extensions: dict[str, ExtensionRecord] = {}
        self.reload()

    def _load_state(self) -> dict[str, bool]:
        if not self.state_path.exists():
            return {}
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): bool(v) for k, v in raw.items()}
        except Exception:
            logger.exception("Impossible de lire %s", self.state_path)
        return {}

    def _save_state(self) -> None:
        self.extensions_dir.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(self._enabled_state, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def reload(self) -> None:
        """Scanne les dossiers ``webext/`` et ``userscripts/`` pour recharger les extensions."""
        self._extensions.clear()

        # 1. WebExtensions décompressées (manifest.json)
        for folder in sorted(self.webext_dir.iterdir()):
            if not folder.is_dir():
                continue
            manifest_path = folder / "manifest.json"
            if not manifest_path.is_file():
                continue
            record = self._parse_webext_folder(folder, manifest_path)
            if record is not None:
                self._extensions[record.id] = record

        # 2. Userscripts (.user.js)
        for js_file in sorted(self.userscripts_dir.glob("*.user.js")):
            record = self._parse_userscript_file(js_file)
            if record is not None:
                self._extensions[record.id] = record

    def _parse_webext_folder(self, folder: Path, manifest_path: Path) -> ExtensionRecord | None:
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            ext_id = f"webext:{folder.name}"
            name = str(data.get("name") or folder.name)
            version = str(data.get("version") or "1.0.0")
            description = str(data.get("description") or "Extension Web (manifest.json)")
            author = str(data.get("author") or "Externe")

            specs: list[ContentScriptSpec] = []
            summary_matches: list[str] = []
            for entry in data.get("content_scripts", []) or []:
                matches = [str(m) for m in (entry.get("matches") or [])]
                excludes = [str(m) for m in (entry.get("exclude_matches") or [])]
                js_files = [
                    folder / rel for rel in (entry.get("js") or []) if (folder / rel).is_file()
                ]
                css_files = [
                    folder / rel for rel in (entry.get("css") or []) if (folder / rel).is_file()
                ]
                run_at = str(entry.get("run_at") or "document_idle")
                all_frames = bool(entry.get("all_frames", False))
                specs.append(
                    ContentScriptSpec(
                        matches=matches,
                        exclude_matches=excludes,
                        js_files=js_files,
                        css_files=css_files,
                        run_at=run_at,
                        all_frames=all_frames,
                    )
                )
                summary_matches.extend(matches)

            enabled = self._enabled_state.get(ext_id, True)
            return ExtensionRecord(
                id=ext_id,
                name=name,
                version=version,
                description=description,
                author=author,
                kind="webext",
                source_path=folder,
                enabled=enabled,
                content_scripts=specs,
                matches_summary=sorted(set(summary_matches)),
            )
        except Exception:
            logger.exception("Impossible de charger l'extension Web %s", folder)
            return None

    def _parse_userscript_file(self, js_file: Path) -> ExtensionRecord | None:
        try:
            code = js_file.read_text(encoding="utf-8")
            stem = js_file.name.removesuffix(".user.js")
            meta = parse_userscript_metadata(code, fallback_name=stem)
            ext_id = f"userscript:{stem}"
            matches = list(meta["matches"])  # type: ignore[arg-type]
            excludes = list(meta["excludes"])  # type: ignore[arg-type]
            spec = ContentScriptSpec(
                matches=matches,
                exclude_matches=excludes,
                js_files=[js_file],
                css_files=[],
                run_at=str(meta["run_at"]),
                all_frames=False,
            )
            enabled = self._enabled_state.get(ext_id, True)
            return ExtensionRecord(
                id=ext_id,
                name=str(meta["name"]),
                version=str(meta["version"]),
                description=str(meta["description"]),
                author=str(meta["author"]),
                kind="userscript",
                source_path=js_file,
                enabled=enabled,
                content_scripts=[spec],
                matches_summary=sorted(set(matches)),
            )
        except Exception:
            logger.exception("Impossible de charger le userscript %s", js_file)
            return None

    def list_extensions(self) -> list[ExtensionRecord]:
        """Retourne toutes les extensions Web et Userscripts installés."""
        return sorted(self._extensions.values(), key=lambda e: e.name.lower())

    def get_extension(self, ext_id: str) -> ExtensionRecord | None:
        return self._extensions.get(ext_id)

    def set_enabled(self, ext_id: str, enabled: bool) -> bool:
        """Active ou désactive une extension installée."""
        record = self._extensions.get(ext_id)
        if record is None:
            return False
        record.enabled = enabled
        self._enabled_state[ext_id] = enabled
        self._save_state()
        return True

    def uninstall(self, ext_id: str) -> bool:
        """Désinstalle proprement une extension ou un userscript."""
        record = self._extensions.pop(ext_id, None)
        if record is None:
            return False
        if record.source_path.is_dir():
            shutil.rmtree(record.source_path, ignore_errors=True)
        elif record.source_path.is_file():
            record.source_path.unlink(missing_ok=True)
        self._enabled_state.pop(ext_id, None)
        self._save_state()
        return True

    # ------------------------------------------------------------------ #
    # Installation d'extensions                                           #
    # ------------------------------------------------------------------ #
    def install_unpacked_folder(self, folder: Path) -> ExtensionRecord:
        """Installe une extension décompressée contenant ``manifest.json``."""
        manifest = folder / "manifest.json"
        if not manifest.is_file():
            raise ValueError(f"Aucun fichier manifest.json trouvé dans {folder}")

        data = json.loads(manifest.read_text(encoding="utf-8"))
        slug = _slugify(str(data.get("name") or folder.name))
        target = self.webext_dir / slug
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(folder, target)

        ext_id = f"webext:{slug}"
        self._enabled_state[ext_id] = True
        self._save_state()
        self.reload()
        record = self._extensions.get(ext_id)
        if record is None:
            raise ValueError("Le manifest.json de cette extension est invalide.")
        return record

    def install_from_zip(self, zip_path: Path) -> ExtensionRecord:
        """Extrait et installe une archive ``.zip`` contenant un ``manifest.json``."""
        if not zip_path.is_file():
            raise FileNotFoundError(zip_path)

        tmp_dir = self.extensions_dir / f"_tmp_extract_{_slugify(zip_path.stem)}"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                # Protection basique contre Zip Slip
                for member in zf.namelist():
                    dest = (tmp_dir / member).resolve()
                    if not str(dest).startswith(str(tmp_dir.resolve())):
                        raise ValueError(f"Chemin non sûr dans l'archive ZIP : {member}")
                zf.extractall(tmp_dir)

            # Localiser manifest.json à la racine ou dans un sous-dossier unique
            manifest_root = tmp_dir
            if not (manifest_root / "manifest.json").is_file():
                found = list(tmp_dir.rglob("manifest.json"))
                if not found:
                    raise ValueError("Aucun manifest.json trouvé dans cette archive ZIP.")
                manifest_root = found[0].parent

            return self.install_unpacked_folder(manifest_root)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def install_userscript_file(self, js_path: Path) -> ExtensionRecord:
        """Installe un fichier ``.user.js`` ou ``.js`` en tant que Userscript."""
        if not js_path.is_file():
            raise FileNotFoundError(js_path)
        code = js_path.read_text(encoding="utf-8")
        meta = parse_userscript_metadata(code, fallback_name=js_path.stem)
        slug = _slugify(str(meta["name"]))
        target = self.userscripts_dir / f"{slug}.user.js"
        target.write_text(code, encoding="utf-8")

        ext_id = f"userscript:{slug}"
        self._enabled_state[ext_id] = True
        self._save_state()
        self.reload()
        record = self._extensions.get(ext_id)
        if record is None:
            raise ValueError("Impossible de charger le userscript installé.")
        return record

    def create_userscript(
        self,
        *,
        name: str,
        match_pattern: str,
        code: str,
        description: str = "Script personnalisé Arcanum",
    ) -> ExtensionRecord:
        """Crée et installe immédiatement un nouveau Userscript depuis l'interface."""
        slug = _slugify(name)
        header = (
            "// ==UserScript==\n"
            f"// @name        {name.strip() or 'Mon Script'}\n"
            "// @version     1.0.0\n"
            f"// @description {description.strip()}\n"
            "// @author      Utilisateur\n"
            f"// @match       {match_pattern.strip() or '<all_urls>'}\n"
            "// @run-at      document-idle\n"
            "// ==/UserScript==\n\n"
        )
        full_code = code if "==UserScript==" in code else (header + code)
        target = self.userscripts_dir / f"{slug}.user.js"
        target.write_text(full_code, encoding="utf-8")

        ext_id = f"userscript:{slug}"
        self._enabled_state[ext_id] = True
        self._save_state()
        self.reload()
        record = self._extensions[ext_id]
        return record

    # ------------------------------------------------------------------ #
    # Injection dans Qt WebEngine                                         #
    # ------------------------------------------------------------------ #
    def build_webengine_scripts(self) -> list[QWebEngineScript]:
        """Compile toutes les extensions actives en ``QWebEngineScript`` prêts à injecter."""
        scripts: list[QWebEngineScript] = []
        for ext in self._extensions.values():
            if not ext.enabled:
                continue
            for idx, spec in enumerate(ext.content_scripts):
                css_payloads = [p.read_text(encoding="utf-8", errors="replace") for p in spec.css_files]
                js_payloads = [p.read_text(encoding="utf-8", errors="replace") for p in spec.js_files]
                if not css_payloads and not js_payloads:
                    continue

                wrapped = _wrap_script_with_matcher(
                    ext_id=f"{ext.id}_{idx}",
                    matches=spec.matches,
                    excludes=spec.exclude_matches,
                    css_payloads=css_payloads,
                    js_payloads=js_payloads,
                )
                qscript = QWebEngineScript()
                qscript.setName(f"{EXTENSION_SCRIPT_PREFIX}{ext.id}_{idx}")
                qscript.setSourceCode(wrapped)
                qscript.setRunsOnSubFrames(spec.all_frames)
                qscript.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)

                if spec.run_at == "document_start":
                    qscript.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
                elif spec.run_at == "document_end":
                    qscript.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
                else:
                    qscript.setInjectionPoint(QWebEngineScript.InjectionPoint.Deferred)
                scripts.append(qscript)
        return scripts

    def sync_profile_scripts(self, profile: QWebEngineProfile) -> None:
        """Met à jour en direct les scripts d'extensions injectés dans un profil Chromium."""
        collection = profile.scripts()
        for existing in list(collection.toList()):
            if existing.name().startswith(EXTENSION_SCRIPT_PREFIX):
                collection.remove(existing)

        for script in self.build_webengine_scripts():
            collection.insert(script)
