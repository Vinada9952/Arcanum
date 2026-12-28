"""Garde-fou WebGL par site et superviseur de récupération après crash natif.

Ce module ne dépend PAS de PySide6 afin de pouvoir s'exécuter dans un processus
superviseur léger (~12 Mo RAM) avant tout chargement de ``Qt6WebEngineCore.dll``.

Architecture à deux niveaux :
1. **Politique WebGL par domaine** : chaque site est chargé avec WebGL activé
   par défaut, sauf si son domaine figure dans ``webgl_disabled_hosts``.
2. **Superviseur hors-processus** : si un crash natif termine le processus
   principal, le superviseur relance Arcanum en mode GPU de compatibilité
   (ANGLE/OpenGL sans composition GPU), sans changer la politique WebGL par site.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from arcanum.core.bootstrap import default_config_dir

CRASH_JOURNAL_FILENAME = "crash_journal.json"
CRASH_WINDOW_SECONDS = 60.0
MAX_RECOVERY_RESTARTS = 2

# Codes Windows typiques d'exceptions natives fatales (signés 32 bits et non signés)
WINDOWS_FATAL_EXIT_CODES = {
    0xC0000005,  # STATUS_ACCESS_VIOLATION (3221225477)
    -1073741819,  # 0xC0000005 signé
    0xC0000409,  # STATUS_STACK_BUFFER_OVERRUN
    -1073740791,
    0xC0000374,  # STATUS_HEAP_CORRUPTION
    -1073740940,
    0xC000001D,  # STATUS_ILLEGAL_INSTRUCTION
    -1073741795,
    0x80000003,  # STATUS_BREAKPOINT / CHECK failure Chromium
    -2147483645,
}


def normalize_webgl_host(raw: str) -> str:
    """Extrait et normalise un nom d'hôte HTTP(S) (ou domaine brut) en minuscules."""
    text = (raw or "").strip().lower()
    if not text:
        return ""
    if "://" in text:
        parsed = urlsplit(text)
        if parsed.scheme not in ("http", "https"):
            return ""
        host = (parsed.hostname or "").strip().lower().rstrip(".")
    else:
        if ":" in text and not text.replace(".", "").replace("-", "").isalnum():
            # Évite d'accepter des schémas internes comme about:blank ou arcanum:newtab
            parsed = urlsplit(f"https://{text}" if "/" in text else "")
            host = (parsed.hostname or "").strip().lower().rstrip(".")
            if not host and ":" in text:
                part, _, port = text.partition(":")
                host = part.strip().rstrip(".") if port.isdigit() else ""
        else:
            host = text.split("/", 1)[0].strip().rstrip(".")
    if host.startswith("www.") and "." in host[4:]:
        host = host[4:]
    if not host or " " in host:
        return ""
    return host


def extract_recoverable_host(url: str) -> str:
    """Retourne le domaine normalisé d'une URL web externe HTTP(S), ou ``''`` sinon."""
    if not url or "://" not in url:
        return ""
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        return ""
    return normalize_webgl_host(url)


def sanitize_webgl_disabled_hosts(hosts: Sequence[str]) -> list[str]:
    """Nettoie, déduplique et trie de façon stable une liste de domaines sans WebGL."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in hosts:
        host = normalize_webgl_host(str(item))
        if host and host not in seen:
            seen.add(host)
            cleaned.append(host)
    return cleaned


def is_host_webgl_disabled(url_or_host: str, disabled_hosts: Sequence[str]) -> bool:
    """Indique si WebGL est désactivé pour l'URL ou le domaine donné."""
    host = normalize_webgl_host(url_or_host)
    if not host:
        return False
    for entry in disabled_hosts:
        norm = normalize_webgl_host(entry)
        if not norm:
            continue
        if host == norm or host.endswith(f".{norm}"):
            return True
    return False


@dataclass(frozen=True)
class RecoveryDecision:
    """Décision prise par le superviseur après la fin du processus navigateur."""

    should_restart: bool
    reason: str
    force_safe_gpu: bool = False


class CrashJournal:
    """Journal atomique léger enregistrant les URL en cours de chargement."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.path = self.data_dir / CRASH_JOURNAL_FILENAME
        self._state: dict = self._read()

    def _read(self) -> dict:
        try:
            if self.path.is_file():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except Exception:
            pass
        return {}

    def _write(self) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(self._state, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(self.path)
        except Exception:
            pass

    def mark_session_started(self, initial_urls: Sequence[str] | None = None) -> None:
        """Marque le début d'une session active (``clean_exit = False``)."""
        prev = self._read()
        recent: list[str] = []
        active_url = ""
        for u in initial_urls or ():
            if extract_recoverable_host(u):
                active_url = u
                recent.append(u)
        self._state = {
            "pid": os.getpid(),
            "started_at": time.time(),
            "clean_exit": False,
            "active_url": active_url,
            "recent_urls": recent[-8:],
            "recovery_timestamps": list(prev.get("recovery_timestamps") or []),
        }
        self._write()

    def record_navigation(self, url: str) -> None:
        """Enregistre immédiatement une URL externe avant exécution de son code WebGL."""
        if not extract_recoverable_host(url):
            return
        recent = [u for u in self._state.get("recent_urls", []) if isinstance(u, str) and u != url]
        recent.append(url)
        self._state["active_url"] = url
        self._state["recent_urls"] = recent[-8:]
        self._state["clean_exit"] = False
        self._state["updated_at"] = time.time()
        self._write()

    def mark_clean_exit(self) -> None:
        """Marque l'arrêt propre de la boucle Qt et réinitialise le compteur de crashs."""
        self._state["clean_exit"] = True
        self._state["recovery_timestamps"] = []
        self._state["stopped_at"] = time.time()
        self._write()


def is_crash_exit_code(returncode: int, *, clean_exit: bool) -> bool:
    """Détermine si le code de retour d'un processus enfant correspond à un crash."""
    if returncode == 0:
        return False
    if returncode in WINDOWS_FATAL_EXIT_CODES:
        return True
    if returncode < 0:  # Signal fatal POSIX (ex: -11 SIGSEGV, -6 SIGABRT)
        return True
    # Sous Windows, les codes NTSTATUS non signés >= 0x80000000 indiquent une exception
    if returncode >= 0x80000000:
        return True
    return not clean_exit


def analyze_crash_and_plan_recovery(
    data_dir: Path,
    returncode: int,
    *,
    now: float | None = None,
    safe_gpu_active: bool = False,
) -> RecoveryDecision:
    """Relance en mode GPU compatible sans modifier la politique WebGL des sites."""
    ts_now = time.time() if now is None else now
    journal_path = Path(data_dir).resolve() / CRASH_JOURNAL_FILENAME
    state: dict = {}
    if journal_path.is_file():
        try:
            loaded = json.loads(journal_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state = loaded
        except Exception:
            state = {}

    clean_exit = bool(state.get("clean_exit", False))
    if not is_crash_exit_code(returncode, clean_exit=clean_exit):
        return RecoveryDecision(should_restart=False, reason="normal_exit")

    raw_timestamps = [
        float(t)
        for t in (state.get("recovery_timestamps") or [])
        if isinstance(t, (int, float)) and (ts_now - float(t)) <= CRASH_WINDOW_SECONDS
    ]
    if len(raw_timestamps) >= MAX_RECOVERY_RESTARTS:
        return RecoveryDecision(should_restart=False, reason="crash_loop_detected")

    # Enregistrer cet essai de récupération pour bloquer toute boucle infinie
    raw_timestamps.append(ts_now)
    state["recovery_timestamps"] = raw_timestamps
    state["last_crash_code"] = returncode
    state["last_crash_at"] = ts_now
    try:
        Path(data_dir).resolve().mkdir(parents=True, exist_ok=True)
        journal_path.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass

    if safe_gpu_active:
        return RecoveryDecision(should_restart=False, reason="safe_gpu_crashed")

    # Un crash natif ne prouve pas que le site courant est incompatible avec WebGL.
    # Changer le backend global préserve WebGL pour Onshape et les autres sites.
    return RecoveryDecision(
        should_restart=True,
        reason="safe_gpu_fallback",
        force_safe_gpu=True,
    )


def should_supervise_process(argv: Sequence[str]) -> bool:
    """Indique si le processus courant doit agir comme superviseur léger."""
    if os.environ.get("ARCANUM_SUPERVISED_WORKER") == "1":
        return False
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    args_set = set(argv)
    if args_set & {"--no-supervisor", "-h", "--help", "--version"}:
        return False
    return True


def build_worker_command(child_argv: Sequence[str], *, entry_script: Path | None = None) -> list[str]:
    """Construit la ligne de commande du sous-processus navigateur (Python ou exe Nuitka/PyInstaller)."""
    exe_stem = Path(sys.executable).stem.lower()
    is_frozen_exe = (
        bool(getattr(sys, "frozen", False))
        or "__compiled__" in globals()
        or not exe_stem.startswith("python")
    )
    if is_frozen_exe:
        executable = Path(sys.argv[0])
        if executable.suffix.lower() == ".exe" and executable.is_file():
            return [str(executable.resolve()), *child_argv]
        return [sys.executable, *child_argv]
    if entry_script is not None and entry_script.is_file():
        return [sys.executable, str(entry_script), *child_argv]
    argv0 = Path(sys.argv[0])
    if argv0.is_file() and argv0.suffix.lower() == ".py":
        return [sys.executable, str(argv0.resolve()), *child_argv]
    return [sys.executable, "-m", "arcanum", *child_argv]


def _strip_recovered_flags(argv: Sequence[str]) -> list[str]:
    out: list[str] = []
    skip_next = False
    for tok in argv:
        if skip_next:
            skip_next = False
            continue
        if tok == "--recovered-host":
            skip_next = True
            continue
        if tok.startswith("--recovered-host="):
            continue
        out.append(tok)
    return out


def run_supervisor_loop(
    argv: Sequence[str],
    *,
    entry_script: Path | None = None,
) -> int:
    """Surveille Arcanum et relance une fois en mode GPU compatible après un crash natif."""
    data_dir = default_config_dir(argv)
    current_args = _strip_recovered_flags(argv)
    env = os.environ.copy()
    env["ARCANUM_SUPERVISED_WORKER"] = "1"

    while True:
        cmd = build_worker_command(current_args, entry_script=entry_script)
        proc = subprocess.run(cmd, env=env, check=False)
        rc = proc.returncode

        decision = analyze_crash_and_plan_recovery(
            data_dir,
            rc,
            safe_gpu_active="--safe-gpu" in current_args,
        )
        if not decision.should_restart:
            if decision.reason == "safe_gpu_crashed" and sys.stderr is not None:
                sys.stderr.write(
                    "[Arcanum CrashGuard] Le crash persiste en mode GPU de compatibilité ; "
                    "arrêt de la relance automatique.\n"
                )
            elif decision.reason == "crash_loop_detected" and sys.stderr is not None:
                sys.stderr.write(
                    "[Arcanum CrashGuard] Boucle de crash détectée ; arrêt de la relance automatique.\n"
                )
            return rc

        current_args = _strip_recovered_flags(current_args)
        if decision.force_safe_gpu:
            if sys.stderr is not None:
                sys.stderr.write(
                    f"[Arcanum CrashGuard] Crash natif détecté (code {rc}) — "
                    "relance automatique avec le mode GPU de compatibilité.\n"
                )
            if "--safe-gpu" not in current_args:
                current_args.append("--safe-gpu")
