"""Script de compilation native d'Arcanum en exécutable Windows (.exe) avec Nuitka.

Exemples d'utilisation :
    python packaging/build_nuitka.py                # Dossier standalone dist/Arcanum/Arcanum.exe (recommandé)
    python packaging/build_nuitka.py --onefile      # Fichier unique dist/Arcanum.exe
    python packaging/build_nuitka.py --zip          # Crée en plus une archive ZIP portable
    python packaging/build_nuitka.py --console      # Garde la console visible pour le débogage
    python packaging/build_nuitka.py --clean        # Nettoie les builds précédents avant compilation
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
ICON_PATH = PROJECT_ROOT / "assets" / "arcanum.ico"
WORK_DIR = PROJECT_ROOT / "build_nuitka"
DIST_DIR = PROJECT_ROOT / "dist"


def _read_version() -> str:
    sys.path.insert(0, str(SRC_DIR))
    from arcanum import APP_VERSION

    return APP_VERSION


def _ensure_icon() -> None:
    if ICON_PATH.exists():
        return
    print("[1/3] Génération de l'icône Windows (assets/arcanum.ico)...")
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "packaging" / "make_icon.py")],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
    )


def _check_nuitka() -> None:
    try:
        from nuitka.Version import getNuitkaVersion

        print(f"[Info] Nuitka {getNuitkaVersion()} détecté.")
    except ImportError:
        print(
            "Erreur : Nuitka n'est pas installé dans cet environnement Python.\n"
            "Installez-le avec :\n"
            "    uv pip install nuitka ordered-set zstandard\n"
            "ou :\n"
            "    pip install nuitka ordered-set zstandard",
            file=sys.stderr,
        )
        raise SystemExit(1)


def _create_portable_zip(version: str) -> Path:
    source_dir = DIST_DIR / "Arcanum"
    zip_path = DIST_DIR / f"Arcanum-{version}-windows-x64-nuitka.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path("Arcanum") / file_path.relative_to(source_dir)
                zf.write(file_path, arcname)
    return zip_path


def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("o", "Ko", "Mo", "Go"):
        if size < 1024 or unit == "Go":
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} o"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile le navigateur Arcanum en exécutable Windows (.exe) avec Nuitka."
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Empaquette tout dans un seul fichier dist/Arcanum.exe.",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Conserve la console attachée pour afficher les logs.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Nettoie build_nuitka/ et dist/Arcanum avant la compilation.",
    )
    parser.add_argument(
        "--zip",
        action="store_true",
        help="Crée une archive ZIP portable (en mode standalone).",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=None,
        help="Nombre de threads parallèles pour la compilation C.",
    )
    parser.add_argument(
        "--low-memory",
        action="store_true",
        help="Réduit l'empreinte RAM du compilateur C (utile sur machines avec peu de RAM).",
    )
    args = parser.parse_args(argv)

    version = _read_version()
    _check_nuitka()
    _ensure_icon()

    if args.clean:
        print("[Clean] Nettoyage de build_nuitka/ et dist/Arcanum...")
        shutil.rmtree(WORK_DIR, ignore_errors=True)
        shutil.rmtree(DIST_DIR / "Arcanum", ignore_errors=True)
        (DIST_DIR / "Arcanum.exe").unlink(missing_ok=True)

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    mode_flag = "--onefile" if args.onefile else "--standalone"
    mode_label = "onefile (exécutable unique)" if args.onefile else "standalone (dossier portable)"
    console_mode = "force" if args.console else "disable"

    # Localiser yt_dlp pour l'embarquer en Python pur (sans compiler ses 1800 extracteurs en C,
    # ce qui provoque sinon une erreur "cc1.exe: out of memory" sur lazy_extractors.c)
    yt_dlp_dir: Path | None = None
    try:
        import yt_dlp

        yt_dlp_dir = Path(yt_dlp.__file__).resolve().parent
    except ImportError:
        yt_dlp_dir = None

    # Modules stdlib nécessaires à yt_dlp lorsqu'il est embarqué en Python pur
    yt_dlp_stdlib = [
        "bz2",
        "calendar",
        "concurrent.futures",
        "ctypes",
        "decimal",
        "difflib",
        "email.utils",
        "fractions",
        "getpass",
        "glob",
        "gzip",
        "hmac",
        "html.parser",
        "http.client",
        "http.cookiejar",
        "http.cookies",
        "lzma",
        "mimetypes",
        "netrc",
        "secrets",
        "ssl",
        "urllib.error",
        "urllib.parse",
        "urllib.request",
        "uuid",
        "webbrowser",
        "xml.dom.minidom",
        "xml.etree.ElementTree",
    ]

    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--standalone" if not args.onefile else "--onefile",
        "--lto=no",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyside6",
        f"--windows-console-mode={console_mode}",
        f"--windows-icon-from-ico={ICON_PATH}",
        "--windows-company-name=ArcanumProject",
        "--windows-product-name=Arcanum",
        f"--windows-product-version={version}.0",
        "--windows-file-description=Arcanum Open-Source Web Browser",
        "--include-package=arcanum",
        "--include-package=arcanum.plugins.builtin",
        "--include-package=pythonnet",
        "--include-package=clr_loader",
        "--nofollow-import-to=yt_dlp",
        f"--include-data-files={SRC_DIR / 'arcanum' / 'privacy' / 'default_blocklist.txt'}=arcanum/privacy/default_blocklist.txt",
        f"--include-data-dir={SRC_DIR / 'arcanum' / 'themes' / 'presets'}=arcanum/themes/presets",
        f"--include-raw-dir={SRC_DIR / 'arcanum' / 'vendor' / 'webview2'}=arcanum/vendor/webview2",
        f"--include-data-files={ICON_PATH}=arcanum/assets/arcanum.ico",
        f"--output-dir={WORK_DIR}",
        "--output-filename=Arcanum.exe",
    ]
    if yt_dlp_dir is not None and yt_dlp_dir.is_dir():
        cmd.append(f"--include-raw-dir={yt_dlp_dir}=yt_dlp")
        for mod in yt_dlp_stdlib:
            cmd.append(f"--include-module={mod}")
    if args.low_memory:
        cmd.append("--low-memory")
    if args.jobs:
        cmd.append(f"--jobs={args.jobs}")
    cmd.append(str(PROJECT_ROOT / "run_arcanum.py"))

    env = os.environ.copy()
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing_py}" if existing_py else str(SRC_DIR)

    print(f"[2/3] Compilation Nuitka d'Arcanum v{version} en mode {mode_label}...")
    subprocess.run(cmd, cwd=PROJECT_ROOT, env=env, check=True)

    if args.onefile:
        built_exe = WORK_DIR / "Arcanum.exe"
        target_exe = DIST_DIR / "Arcanum.exe"
        if target_exe.exists():
            target_exe.unlink()
        shutil.copy2(built_exe, target_exe)
        final_exe = target_exe
    else:
        built_dist = WORK_DIR / "run_arcanum.dist"
        target_dir = DIST_DIR / "Arcanum"
        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.move(str(built_dist), str(target_dir))
        final_exe = target_dir / "Arcanum.exe"

    if not final_exe.exists():
        print(f"Erreur : exécutable introuvable après compilation : {final_exe}", file=sys.stderr)
        return 1

    print("[3/3] Compilation Nuitka terminée avec succès !")
    print(f"      Exécutable : {final_exe} ({_human_size(final_exe.stat().st_size)})")

    if args.zip and not args.onefile:
        print("[Zip] Création de l'archive portable...")
        zip_path = _create_portable_zip(version)
        print(f"      Archive    : {zip_path} ({_human_size(zip_path.stat().st_size)})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
