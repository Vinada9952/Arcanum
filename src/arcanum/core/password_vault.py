"""Coffre local chiffré pour les identifiants de sites Web."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

_FORMAT_VERSION = 1
_KDF_ITERATIONS = 600_000
_ASSOCIATED_DATA = b"arcanum-password-vault-v1"


class PasswordVaultError(Exception):
    """Erreur de lecture, déverrouillage ou mise à jour du coffre."""


class InvalidMasterPassword(PasswordVaultError):
    """Le mot de passe principal ne déverrouille pas le coffre."""


class InvalidVaultFormat(PasswordVaultError):
    """Le fichier du coffre est tronqué ou utilise un format inconnu."""


class AutoUnlockError(PasswordVaultError):
    """Le déverrouillage automatique Windows n'a pas pu déverrouiller ce coffre."""


@dataclass(frozen=True)
class PasswordEntry:
    """Identifiants enregistrés pour une origine HTTPS exacte."""

    origin: str
    username: str
    password: str


def normalize_secure_origin(raw: str) -> str:
    """Retourne une origine HTTPS canonique, sans chemin, requête ni identifiants URL."""
    try:
        parsed = urlsplit(raw.strip())
        if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username:
            return ""
        if parsed.password is not None:
            return ""
        host = parsed.hostname.lower().rstrip(".")
        port = parsed.port
    except (AttributeError, ValueError):
        return ""
    if not host or any(char.isspace() for char in host):
        return ""
    if ":" in host:
        host = f"[{host}]"
    suffix = f":{port}" if port and port != 443 else ""
    return f"https://{host}{suffix}"


class PasswordVault:
    """Coffre AES-GCM déverrouillé uniquement en mémoire."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.auto_unlock_path = self.path.with_suffix(self.path.suffix + ".windows-key")
        self._key: bytes | None = None
        self._entries: list[PasswordEntry] = []

    @property
    def initialized(self) -> bool:
        return self.path.is_file()

    @property
    def unlocked(self) -> bool:
        return self._key is not None

    @property
    def supports_auto_unlock(self) -> bool:
        return os.name == "nt"

    @property
    def auto_unlock_enabled(self) -> bool:
        return self.supports_auto_unlock and self.auto_unlock_path.is_file()

    def create(self, master_password: str) -> None:
        if self.initialized:
            raise PasswordVaultError("Le coffre existe déjà.")
        if len(master_password) < 8:
            raise PasswordVaultError("Le mot de passe principal doit contenir au moins 8 caractères.")
        salt = os.urandom(16)
        self._key = self._derive_key(master_password, salt)
        self._entries = []
        self._write(salt)

    def unlock(self, master_password: str) -> None:
        salt = self._read_salt()
        key = self._derive_key(master_password, salt)
        try:
            entries = self._decrypt_entries(key)
        except InvalidTag as exc:
            raise InvalidMasterPassword("Mot de passe principal incorrect.") from exc
        self._key = key
        self._entries = entries

    def unlock_with_windows_account(self) -> bool:
        """Déverrouille avec une clé protégée par DPAPI pour l'utilisateur Windows courant."""
        if not self.auto_unlock_enabled:
            return False
        try:
            self._read_salt()
            key = _dpapi_transform(self.auto_unlock_path.read_bytes(), protect=False)
            entries = self._decrypt_entries(key)
        except (OSError, InvalidVaultFormat, InvalidTag, ValueError, TypeError) as exc:
            raise AutoUnlockError(
                "Le déverrouillage automatique a échoué. Vérifiez le mot de passe principal."
            ) from exc
        self._key = key
        self._entries = entries
        return True

    def enable_windows_auto_unlock(self) -> None:
        """Enregistre la clé du coffre protégée par DPAPI pour ce compte Windows."""
        self._require_unlocked()
        if not self.supports_auto_unlock:
            raise AutoUnlockError("Le déverrouillage automatique est disponible sous Windows.")
        try:
            key = self._key
            if key is None:
                raise PasswordVaultError("Le coffre est verrouillé.")
            protected_key = _dpapi_transform(key, protect=True)
            self.auto_unlock_path.parent.mkdir(parents=True, exist_ok=True)
            self.auto_unlock_path.write_bytes(protected_key)
        except OSError as exc:
            raise AutoUnlockError("Impossible d'activer le déverrouillage automatique.") from exc

    def _read_salt(self) -> bytes:
        try:
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(envelope, dict) or envelope.get("version") != _FORMAT_VERSION:
                raise InvalidVaultFormat("Version du coffre inconnue.")
            salt = base64.b64decode(envelope["salt"], validate=True)
            nonce = base64.b64decode(envelope["nonce"], validate=True)
            base64.b64decode(envelope["ciphertext"], validate=True)
            if len(salt) != 16 or len(nonce) != 12:
                raise InvalidVaultFormat("Paramètres cryptographiques invalides.")
            return salt
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            if isinstance(exc, InvalidVaultFormat):
                raise
            raise InvalidVaultFormat("Impossible de lire le fichier du coffre.") from exc

    def _decrypt_entries(self, key: bytes) -> list[PasswordEntry]:
        try:
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
            nonce = base64.b64decode(envelope["nonce"], validate=True)
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, _ASSOCIATED_DATA)
        except InvalidTag:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise InvalidVaultFormat("Impossible de lire le fichier du coffre.") from exc
        try:
            data = json.loads(plaintext.decode("utf-8"))
            return [
                PasswordEntry(
                    origin=str(item["origin"]),
                    username=str(item["username"]),
                    password=str(item["password"]),
                )
                for item in data
                if isinstance(item, dict)
                and normalize_secure_origin(str(item.get("origin", ""))) == item.get("origin")
                and item.get("username")
                and item.get("password")
            ]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise InvalidVaultFormat("Le contenu déchiffré du coffre est invalide.") from exc

    def lock(self) -> None:
        self._key = None
        self._entries.clear()

    def entries(self) -> list[PasswordEntry]:
        self._require_unlocked()
        return sorted(self._entries, key=lambda entry: (entry.origin, entry.username.casefold()))

    def entries_for_origin(self, origin: str) -> list[PasswordEntry]:
        normalized = normalize_secure_origin(origin)
        if not normalized or not self.unlocked:
            return []
        return [entry for entry in self.entries() if entry.origin == normalized]

    def save(self, origin: str, username: str, password: str) -> None:
        self._require_unlocked()
        normalized = normalize_secure_origin(origin)
        clean_username = username.strip()
        if not normalized or not clean_username or not password:
            raise PasswordVaultError("Une origine HTTPS, un nom d'utilisateur et un mot de passe sont requis.")
        previous_entries = self._entries
        self._entries = [
            entry
            for entry in previous_entries
            if (entry.origin, entry.username) != (normalized, clean_username)
        ]
        self._entries.append(PasswordEntry(normalized, clean_username, password))
        try:
            self._persist()
        except (OSError, PasswordVaultError):
            self._entries = previous_entries
            raise

    def delete(self, origin: str, username: str) -> None:
        self._require_unlocked()
        normalized = normalize_secure_origin(origin)
        previous_entries = self._entries
        self._entries = [
            entry
            for entry in previous_entries
            if (entry.origin, entry.username) != (normalized, username)
        ]
        try:
            self._persist()
        except (OSError, PasswordVaultError):
            self._entries = previous_entries
            raise

    def _require_unlocked(self) -> None:
        if self._key is None:
            raise PasswordVaultError("Le coffre est verrouillé.")

    @staticmethod
    def _derive_key(master_password: str, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=_KDF_ITERATIONS,
        )
        return kdf.derive(master_password.encode("utf-8"))

    def _persist(self) -> None:
        self._require_unlocked()
        existing = json.loads(self.path.read_text(encoding="utf-8"))
        salt = base64.b64decode(existing["salt"], validate=True)
        self._write(salt)

    def _write(self, salt: bytes) -> None:
        self._require_unlocked()
        nonce = os.urandom(12)
        plaintext = json.dumps(
            [entry.__dict__ for entry in self._entries],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        ciphertext = AESGCM(self._key).encrypt(nonce, plaintext, _ASSOCIATED_DATA)
        payload = {
            "version": _FORMAT_VERSION,
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_name = ""
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_name = tmp_file.name
                tmp_file.write(json.dumps(payload, indent=2) + "\n")
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            if os.name != "nt":
                os.chmod(tmp_name, 0o600)
            Path(tmp_name).replace(self.path)
        except OSError:
            if tmp_name and Path(tmp_name).exists():
                Path(tmp_name).unlink()
            raise


def _dpapi_transform(data: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise AutoUnlockError("Le déverrouillage automatique est disponible sous Windows.")

    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    def make_blob(value: bytes) -> tuple[DataBlob, ctypes.Array]:
        buffer = ctypes.create_string_buffer(value, len(value))
        blob = DataBlob(
            len(value),
            ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)),
        )
        return blob, buffer

    input_blob, input_buffer = make_blob(data)
    entropy_blob, entropy_buffer = make_blob(b"Arcanum password vault auto-unlock v1")
    output_blob = DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    local_free = kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p

    try:
        if protect:
            transform = crypt32.CryptProtectData
            transform.argtypes = [
                ctypes.POINTER(DataBlob),
                wintypes.LPCWSTR,
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(DataBlob),
            ]
            transform.restype = wintypes.BOOL
            success = transform(
                ctypes.byref(input_blob),
                "Arcanum password vault key",
                ctypes.byref(entropy_blob),
                None,
                None,
                0x1,
                ctypes.byref(output_blob),
            )
        else:
            transform = crypt32.CryptUnprotectData
            transform.argtypes = [
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(DataBlob),
            ]
            transform.restype = wintypes.BOOL
            success = transform(
                ctypes.byref(input_blob),
                None,
                ctypes.byref(entropy_blob),
                None,
                None,
                0x1,
                ctypes.byref(output_blob),
            )
        if not success:
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        if output_blob.pbData:
            local_free(output_blob.pbData)
        del input_buffer, entropy_buffer
