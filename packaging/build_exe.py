"""Script de compilation d'Arcanum en exécutable Windows (.exe) via PyInstaller.

Exemples d'utilisation :
    python packaging/build_exe.py                  # Dossier portable dist/Arcanum/Arcanum.exe (recommandé)
    python packaging/build_exe.py --onefile        # Exécutable unique dist/Arcanum.exe
    python packaging/build_exe.py --zip            # Crée en plus une archive ZIP distribuable
    python packaging/build_exe.py --console        # Garde la console visible pour le débogage
    python packaging/build_exe.py --clean          # Nettoie build/ et dist/ avant compilation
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
SPEC_PATH = PROJECT_ROOT / "packaging" / "arcanum.spec"
ICON_PATH = PROJECT_ROOT / "assets" / "arcanum.ico"
BUILD_DIR = PROJECT_ROOT / "build"
DIST_DIR = PROJECT_ROOT / "dist"


def _read_version() -> str:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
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


def _check_pyinstaller() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--version"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(
            "Erreur : PyInstaller n'est pas installé dans cet environnement Python.\n"
            "Installez-le avec :\n"
            "    uv pip install pyinstaller\n"
            "ou :\n"
            "    pip install pyinstaller",
            file=sys.stderr,
        )
        raise SystemExit(1)
    print(f"[Info] PyInstaller {result.stdout.strip()} détecté.")


def _create_portable_zip(version: str) -> Path:
    source_dir = DIST_DIR / "Arcanum"
    zip_path = DIST_DIR / f"Arcanum-{version}-windows-x64.zip"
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
        description="Compile le navigateur Arcanum en exécutable Windows (.exe)."
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Empaquette tout dans un seul fichier dist/Arcanum.exe (démarrage plus lent).",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Conserve la fenêtre de console pour afficher les logs.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Supprime build/ et dist/ avant de lancer la compilation.",
    )
    parser.add_argument(
        "--zip",
        action="store_true",
        help="Crée une archive ZIP portable (en mode dossier par défaut).",
    )
    args = parser.parse_args(argv)

    version = _read_version()
    _check_pyinstaller()

    if args.clean:
        print("[Clean] Nettoyage de build/ et dist/...")
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
        shutil.rmtree(DIST_DIR, ignore_errors=True)

    _ensure_icon()

    env = os.environ.copy()
    env["ARCANUM_ONEFILE"] = "1" if args.onefile else "0"
    env["ARCANUM_CONSOLE"] = "1" if args.console else "0"

    mode_label = "onefile (exécutable unique)" if args.onefile else "onedir (dossier portable)"
    print(f"[2/3] Compilation d'Arcanum v{version} en mode {mode_label}...")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--workpath",
        str(BUILD_DIR),
        "--distpath",
        str(DIST_DIR),
        str(SPEC_PATH),
    ]
    if args.clean:
        cmd.insert(3, "--clean")

    subprocess.run(cmd, cwd=PROJECT_ROOT, env=env, check=True)

    exe_path = DIST_DIR / "Arcanum.exe" if args.onefile else DIST_DIR / "Arcanum" / "Arcanum.exe"
    if not exe_path.exists():
        print(f"Erreur : l'exécutable attendu est introuvable : {exe_path}", file=sys.stderr)
        return 1

    print("[3/3] Compilation terminée avec succès !")
    print(f"      Exécutable : {exe_path} ({_human_size(exe_path.stat().st_size)})")

    if args.zip and not args.onefile:
        print("[Zip] Création de l'archive portable...")
        zip_path = _create_portable_zip(version)
        print(f"      Archive    : {zip_path} ({_human_size(zip_path.stat().st_size)})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
