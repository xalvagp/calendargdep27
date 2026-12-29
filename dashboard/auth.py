"""Usuarios, PINs, sesiones firmadas y CSRF."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from datetime import datetime

from .config import (
    DEFAULT_USERS,
    MAX_PIN_LEN,
    MIN_PIN_LEN,
    Settings,
    atomic_write_bytes,
    ensure_private_dir,
    new_secret,
)

PBKDF2_ITERATIONS = 260_000
SESSION_COOKIE = "calendario_sesion"


class AuthError(Exception):
    """Error de autenticación con un mensaje apto para mostrar."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def _check_pin(pin: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        got = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(got, expected)
    except (ValueError, TypeError):
        return False


def generate_pin() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def validate_pin(pin: str) -> bool:
    return pin.isdigit() and MIN_PIN_LEN <= len(pin) <= MAX_PIN_LEN


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Auth:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.RLock()
        self._secret: bytes | None = None
        self._users: dict | None = None
        ensure_private_dir(settings.data_dir)
        ensure_private_dir(settings.thumbs_dir)
        self._load_secret()
        self._load_users()

    # ------------------------------------------------------------------ ficheros
    def _load_secret(self) -> None:
        path = self.settings.secret_file
        if path.exists():
            data = path.read_bytes()
            if len(data) >= 16:
                self._secret = data
                return
        self._secret = new_secret()
        atomic_write_bytes(path, self._secret, mode=0o600)

    def _load_users(self) -> None:
        path = self.settings.users_file
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                users = data.get("users")
                if not isinstance(users, dict) or not users:
                    raise ValueError("sin usuarios")
                self._users = users
                return
            except (ValueError, OSError):
                backup = path.with_suffix(".json.corrupto")
                try:
                    path.replace(backup)
                except OSError:
                    pass
                raise AuthError(
                    f"El fichero de usuarios no es válido. Lo he apartado como {backup.name}; "
                    "arráncame de nuevo para crear usuarios nuevos."
                )
        self._users = {}
        created = self._create_default_users()
        self._write_users()
        self.new_pins = created

    def _create_default_users(self) -> list[tuple[str, str, str]]:
        created = []
        timestamp = now_iso()
        for spec in DEFAULT_USERS:
            pin = generate_pin()
            self._users[spec["id"]] = {
                "name": spec["name"],
                "role": spec["role"],
                "pin": _hash_pin(pin),
                "auth_version": 1,
                "created_at": timestamp,
            }
            created.append((spec["id"], spec["name"], pin))
        return created

    def ensure_users(self) -> list[tuple[str, str, str]]:
        """Si no hay fichero de usuarios, lo crea y devuelve los PIN iniciales."""
        with self._lock:
            created = getattr(self, "new_pins", [])
            self.new_pins = []
            return created

    def _write_users(self) -> None:
        payload = {
            "version": 1,
            "updated_at": now_iso(),
            "users": self._users,
        }
        atomic_write_bytes(
            self.settings.users_file,
            json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            mode=0o600,
        )

    # ------------------------------------------------------------------ consultas
    def users(self) -> dict:
        with self._lock:
            return {uid: {k: v for k, v in info.items() if k != "pin"}
                    for uid, info in self._users.items()}

    def user_ids(self) -> list[str]:
        return list(self.users().keys())

    def get(self, uid: str) -> dict | None:
        with self._lock:
            info = self._users.get(uid)
            if not info:
                return None
            return {k: v for k, v in info.items() if k != "pin"}

    def display_name(self, uid: str) -> str:
        user = self.get(uid)
        if user:
            return user.get("name", uid)
        if uid == "system":
            return "Selección inicial"
        return uid

    def is_admin(self, uid: str) -> bool:
        user = self.get(uid)
        return bool(user and user.get("role") == "admin")

    def resolve_user(self, text: str) -> str | None:
        """Acepta id, nombre visible o nombre sin acentos."""
        wanted = text.strip().lower()
        if not wanted:
            return None
        for uid, info in self.users().items():
            if uid.lower() == wanted or info.get("name", "").lower() == wanted:
                return uid
            name = info.get("name", "").lower()
            plain = (name.replace("á", "a").replace("é", "e").replace("í", "i")
                     .replace("ó", "o").replace("ú", "u").replace("ñ", "n"))
            if plain == wanted:
                return uid
        return None

    # ------------------------------------------------------------------ login
    def verify_pin(self, uid: str, pin: str) -> bool:
        with self._lock:
            info = self._users.get(uid)
        if not info:
            return False
        return _check_pin(pin, info.get("pin", ""))

    def issue_token(self, uid: str, days: int | None = None) -> str:
        with self._lock:
            info = self._users.get(uid)
            if not info:
                raise AuthError("Usuario desconocido")
            days = self.settings.session_days if days is None else days
            payload = {
                "u": uid,
                "e": int(time.time()) + days * 86400,
                "v": int(info.get("auth_version", 1)),
                "n": secrets.token_urlsafe(12),
            }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        body = _b64(raw)
        sig = hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest()
        return f"{body}.{_b64(sig)}"

    def user_from_token(self, token: str | None) -> dict | None:
        if not token or "." not in token:
            return None
        body, sig_text = token.split(".", 1)
        expected = hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest()
        try:
            sig = _unb64(sig_text)
            payload = json.loads(_unb64(body))
        except (ValueError, json.JSONDecodeError):
            return None
        if not hmac.compare_digest(sig, expected):
            return None
        if not isinstance(payload, dict):
            return None
        uid = payload.get("u")
        if not isinstance(uid, str):
            return None
        user = self.get(uid)
        if not user:
            return None
        if int(payload.get("e", 0)) < int(time.time()):
            return None
        if int(payload.get("v", 0)) != int(user.get("auth_version", 1)):
            return None
        result = dict(user)
        result["id"] = uid
        return result

    def csrf_for(self, token: str) -> str:
        return hmac.new(self._secret, b"csrf|" + token.encode("ascii"), hashlib.sha256).hexdigest()

    def verify_csrf(self, token: str, candidate: str) -> bool:
        if not token or not candidate:
            return False
        return hmac.compare_digest(self.csrf_for(token), candidate)

    def change_pin(self, uid: str, current_pin: str, new_pin: str) -> str:
        if not validate_pin(new_pin):
            raise AuthError(f"El PIN debe tener entre {MIN_PIN_LEN} y {MAX_PIN_LEN} cifras.")
        with self._lock:
            info = self._users.get(uid)
            if not info:
                raise AuthError("Usuario desconocido")
            if not _check_pin(current_pin, info.get("pin", "")):
                raise AuthError("El PIN actual no es correcto.")
            if _check_pin(new_pin, info.get("pin", "")):
                raise AuthError("El PIN nuevo tiene que ser distinto del actual.")
            info["pin"] = _hash_pin(new_pin)
            info["auth_version"] = int(info.get("auth_version", 1)) + 1
            info["pin_changed_at"] = now_iso()
            self._write_users()
        return self.issue_token(uid)

    def reset_pin(self, uid: str) -> str:
        with self._lock:
            info = self._users.get(uid)
            if not info:
                raise AuthError("Usuario desconocido")
            pin = generate_pin()
            info["pin"] = _hash_pin(pin)
            info["auth_version"] = int(info.get("auth_version", 1)) + 1
            info["pin_changed_at"] = now_iso()
            self._write_users()
            return pin
