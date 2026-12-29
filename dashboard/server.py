"""Servidor HTTP (solo biblioteca estándar) y rutas del dashboard."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import shutil
import socket
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import __version__, pages
from .auth import SESSION_COOKIE, Auth, AuthError, validate_pin
from .config import Settings, ensure_private_dir
from .store import Store, StoreError


STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_FORM_BYTES = 2 * 1024 * 1024
MAX_MULTIPART_PARTS = 200


class FormError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class UploadedFile:
    field: str
    filename: str
    content_type: str
    data: bytes


class FlashStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._data: dict[str, tuple[float, dict]] = {}

    @staticmethod
    def key(token: str) -> str:
        return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()

    def put(self, token: str, value: dict) -> None:
        with self._lock:
            self._data[self.key(token)] = (time.time() + 300, value)

    def pop(self, token: str) -> dict | None:
        now = time.time()
        with self._lock:
            self._data = {k: v for k, v in self._data.items() if v[0] > now}
            item = self._data.pop(self.key(token), None)
        return item[1] if item else None


class LoginLimiter:
    def __init__(self, max_failures: int = 10, window_seconds: int = 600):
        self.max_failures = max_failures
        self.window = window_seconds
        self._lock = threading.Lock()
        self._failures: dict[tuple[str, str], list[float]] = {}

    def _prune(self, key: tuple[str, str], now: float) -> list[float]:
        items = [t for t in self._failures.get(key, []) if now - t < self.window]
        if items:
            self._failures[key] = items
        else:
            self._failures.pop(key, None)
        return items

    def allowed(self, ip: str, uid: str) -> bool:
        now = time.time()
        with self._lock:
            return len(self._prune((ip, uid), now)) < self.max_failures

    def fail(self, ip: str, uid: str) -> None:
        now = time.time()
        with self._lock:
            items = self._prune((ip, uid), now)
            items.append(now)
            self._failures[(ip, uid)] = items

    def success(self, ip: str, uid: str) -> None:
        with self._lock:
            self._failures.pop((ip, uid), None)


class App:
    def __init__(self, settings: Settings):
        self.settings = settings
        ensure_private_dir(settings.data_dir)
        self.auth = Auth(settings)
        self.initial_pins = self.auth.ensure_users()
        self.store = Store(settings)
        self.flashes = FlashStore()
        self.limiter = LoginLimiter()

    def flash(self, token: str, kind: str, text: str | None = None, **extra) -> None:
        payload = {"kind": kind, "text": text or ""}
        payload.update(extra)
        self.flashes.put(token, payload)


def _safe_next(value: str | None) -> str:
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    if "\\" in value:
        return "/"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return "/"
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return "/"
    return value or "/"


def _parse_disposition(value: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for part in value.split(";")[1:]:
        if "=" not in part:
            continue
        key, raw = part.split("=", 1)
        key = key.strip().lower()
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] == '"':
            raw = raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        result[key] = raw
    return result


def _decode_ext_param(value: str) -> str:
    if "''" in value:
        charset, _empty, encoded = value.partition("''")
        try:
            return unquote(encoded, encoding=charset or "utf-8", errors="replace")
        except LookupError:
            return unquote(encoded)
    return value


def parse_multipart(content_type: str, body: bytes) -> tuple[dict[str, str], list[UploadedFile]]:
    match = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', content_type, re.I)
    if not match:
        raise FormError(400, "Falta el límite del formulario multipart.")
    boundary = (match.group(1) or match.group(2)).strip().encode("latin-1")
    delimiter = b"--" + boundary
    chunks = body.split(delimiter)
    if len(chunks) < 2:
        raise FormError(400, "Formulario multipart inválido.")
    fields: dict[str, str] = {}
    files: list[UploadedFile] = []
    if len(chunks) > MAX_MULTIPART_PARTS + 2:
        raise FormError(400, "Demasiadas partes en el formulario.")
    for chunk in chunks[1:]:
        if chunk.startswith(b"--"):
            break
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        if not chunk:
            continue
        raw_headers, sep, content = chunk.partition(b"\r\n\r\n")
        if not sep:
            raise FormError(400, "Parte multipart sin cabeceras.")
        headers: dict[str, str] = {}
        for line in raw_headers.decode("utf-8", "replace").split("\r\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                headers[key.strip().lower()] = value.strip()
        disposition = headers.get("content-disposition", "")
        params = _parse_disposition(disposition)
        name = params.get("name")
        if not name:
            continue
        filename = params.get("filename")
        if filename is not None:
            filename = _decode_ext_param(filename)
            files.append(UploadedFile(
                field=name,
                filename=filename,
                content_type=headers.get("content-type", "application/octet-stream"),
                data=content,
            ))
        else:
            fields[name] = content.decode("utf-8", "replace")
    return fields, files


class Handler(BaseHTTPRequestHandler):
    server_version = f"CalendarioDashboard/{__version__}"
    protocol_version = "HTTP/1.1"
    timeout = 120

    # ------------------------------------------------------------------ utilidades
    @property
    def app(self) -> App:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # noqa: A003
        print(f"[dashboard] {self.address_string()} {fmt % args}", file=sys.stderr)

    def _path_parts(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        if path != "/":
            path = path.rstrip("/") or "/"
        return path, parse_qs(parsed.query, keep_blank_values=True)

    def _cookie(self, name: str) -> str | None:
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        for pair in raw.split(";"):
            key, _sep, value = pair.strip().partition("=")
            if key == name:
                return value
        return None

    def _current(self) -> tuple[str | None, dict | None]:
        token = self._cookie(SESSION_COOKIE)
        if not token:
            return None, None
        user = self.app.auth.user_from_token(token)
        return (token, user) if user else (None, None)

    def _csrf(self, token: str) -> str:
        return self.app.auth.csrf_for(token)

    def _cookie_header(self, token: str, max_age: int) -> str:
        parts = [
            f"{SESSION_COOKIE}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        if self.app.settings.secure_cookie:
            parts.append("Secure")
        return "; ".join(parts)

    def _set_session(self, token: str) -> None:
        self._set_cookie_header(self._cookie_header(token, self.app.settings.session_days * 86400))

    def _clear_session(self) -> None:
        self._set_cookie_header(self._cookie_header("", 0))

    def _set_cookie_header(self, value: str) -> None:
        self._extra_headers = getattr(self, "_extra_headers", [])
        self._extra_headers.append(("Set-Cookie", value))

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    def _respond(self, status: int, body: bytes, content_type: str, *, cache: str = "no-store") -> None:
        self._response_started = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self._security_headers()
        for key, value in getattr(self, "_extra_headers", []):
            self.send_header(key, value)
        self._extra_headers = []
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _html(self, status: int, html: str, *, cache: str = "no-store") -> None:
        self._respond(status, html.encode("utf-8"), "text/html; charset=utf-8", cache=cache)

    def _redirect(self, location: str, status: int = 303) -> None:
        self._response_started = True
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        for key, value in getattr(self, "_extra_headers", []):
            self.send_header(key, value)
        self._extra_headers = []
        self.end_headers()

    def _send_file(self, path: Path, content_type: str, *, disposition: str | None = None,
                   filename: str | None = None, cache: str = "no-store") -> None:
        if not path.is_file():
            self._not_found()
            return
        stat = path.stat()
        self._response_started = True
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(stat.st_size))
        self.send_header("Cache-Control", cache)
        if filename and disposition:
            safe = filename.replace("\r", "").replace("\n", "").replace('"', "")
            ascii_name = safe.encode("ascii", "replace").decode("ascii")
            value = f'{disposition}; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(safe)}'
            self.send_header("Content-Disposition", value)
        self._security_headers()
        for key, value in getattr(self, "_extra_headers", []):
            self.send_header(key, value)
        self._extra_headers = []
        self.end_headers()
        try:
            with path.open("rb") as fh:
                shutil.copyfileobj(fh, self.wfile, length=64 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _not_found(self) -> None:
        token, user = self._current()
        if user and token:
            html = pages.error_page(
                year=self.app.settings.year, title="No existe",
                message="Esa página no existe o ya no está disponible.",
                user=user, auth=self.app.auth, csrf=self._csrf(token),
            )
            self._html(404, html)
        else:
            html = pages.error_page(
                year=self.app.settings.year, title="No existe",
                message="Esa página no existe o ya no está disponible.",
                back_href="/login",
            )
            self._html(404, html)

    def _forbidden(self, message: str = "No tienes permiso para hacer eso.") -> None:
        token, user = self._current()
        if user and token:
            html = pages.error_page(
                year=self.app.settings.year, title="Sin permiso", message=message,
                user=user, auth=self.app.auth, csrf=self._csrf(token),
            )
        else:
            html = pages.error_page(
                year=self.app.settings.year, title="Sin permiso", message=message,
                back_href="/login",
            )
        self._html(403, html)

    def _server_error(self) -> None:
        try:
            token, user = self._current()
            if user and token:
                html = pages.error_page(
                    year=self.app.settings.year, title="Algo ha fallado",
                    message="Ha habido un problema inesperado. Prueba otra vez en un momento.",
                    user=user, auth=self.app.auth, csrf=self._csrf(token),
                )
            else:
                html = pages.error_page(
                    year=self.app.settings.year, title="Algo ha fallado",
                    message="Ha habido un problema inesperado. Prueba otra vez en un momento.",
                    back_href="/login",
                )
            if not getattr(self, "_response_started", False):
                self._html(500, html)
            else:
                self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.close_connection = True

    def _read_body(self) -> bytes:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise FormError(411, "Falta Content-Length.")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise FormError(400, "Content-Length no válido.") from exc
        content_type = self.headers.get("Content-Type", "")
        limit = self.app.settings.max_upload_bytes if content_type.startswith(
            "multipart/form-data"
        ) else MAX_FORM_BYTES
        if length < 0:
            raise FormError(400, "Content-Length no válido.")
        if length > limit:
            raise FormError(
                413,
                "El envío es demasiado grande"
                + (f" (máximo {limit // 1024 // 1024} MB)." if content_type.startswith(
                    "multipart/form-data") else "."),
            )
        body = bytearray()
        while len(body) < length:
            chunk = self.rfile.read(min(64 * 1024, length - len(body)))
            if not chunk:
                break
            body.extend(chunk)
        if len(body) != length:
            raise FormError(400, "El envío se ha cortado.")
        return bytes(body)

    def _read_form(self) -> tuple[dict[str, str], list[UploadedFile]]:
        content_type = self.headers.get("Content-Type", "")
        if content_type.startswith("application/x-www-form-urlencoded"):
            body = self._read_body()
            parsed = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
            return {key: values[-1] for key, values in parsed.items()}, []
        if content_type.startswith("multipart/form-data"):
            body = self._read_body()
            return parse_multipart(content_type, body)
        raise FormError(415, "Tipo de formulario no soportado.")

    def handle_expect_100(self) -> bool:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length > self.app.settings.max_upload_bytes:
            self.send_error(413, "El envío es demasiado grande.")
            return False
        return super().handle_expect_100()

    # ------------------------------------------------------------------ sesión / login
    def _login_page(self, *, status: int = 200, error: str | None = None,
                    selected: str | None = None, next_url: str = "/",
                    notice: str | None = None) -> None:
        html = pages.login_page(
            year=self.app.settings.year, users=self.app.auth.users(),
            selected=selected, next_url=next_url, error=error, notice=notice,
        )
        self._html(status, html)

    def _handle_login_post(self) -> None:
        try:
            fields, _files = self._read_form()
        except FormError as exc:
            self.close_connection = True
            self._html(exc.status, pages.error_page(
                year=self.app.settings.year, title="No se puede entrar",
                message=exc.message, back_href="/login",
            ))
            return
        uid = fields.get("usuario", "")
        pin = fields.get("pin", "")
        next_url = _safe_next(fields.get("next"))
        if not self.app.auth.get(uid):
            self._login_page(status=400, error="Elige quién eres.",
                             next_url=next_url, selected=uid)
            return
        ip = self.client_address[0]
        if not self.app.limiter.allowed(ip, uid):
            self._login_page(
                status=429, selected=uid, next_url=next_url,
                error="Demasiados intentos fallidos. Espera unos minutos antes de volver a probar.",
            )
            return
        if not validate_pin(pin) or not self.app.auth.verify_pin(uid, pin):
            self.app.limiter.fail(ip, uid)
            self._login_page(
                status=401, selected=uid, next_url=next_url,
                error="Ese PIN no es correcto. Prueba otra vez.",
            )
            return
        self.app.limiter.success(ip, uid)
        token = self.app.auth.issue_token(uid)
        self._set_session(token)
        self._redirect(next_url)

    def _login_get(self, query: dict[str, list[str]]) -> None:
        next_url = _safe_next((query.get("next") or ["/"])[0])
        notice = "Has cerrado sesión." if (query.get("adios") or [""])[0] == "1" else None
        self._login_page(next_url=next_url, notice=notice)

    # ------------------------------------------------------------------ GET
    def do_GET(self):  # noqa: N802
        self._extra_headers = []
        self._response_started = False
        try:
            self._route_get()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._server_error()

    def _route_get(self) -> None:
        path, query = self._path_parts()
        if path == "/salud":
            body = json.dumps({"ok": True, "year": self.app.settings.year}).encode("utf-8")
            self._respond(HTTPStatus.OK, body, "application/json; charset=utf-8")
            return
        if path.startswith("/static/"):
            self._serve_static(path)
            return

        token, user = self._current()
        if path == "/login":
            if user and token:
                self._redirect("/")
            else:
                self._login_get(query)
            return
        if path in ("/favicon.ico",):
            self._serve_static("/static/favicon.svg")
            return
        if not user or not token:
            next_url = quote(self.path, safe="/?=&")
            self._redirect(f"/login?next={next_url}" if next_url not in ("", "/") else "/login")
            return
        csrf = self._csrf(token)

        if path == "/":
            self._home(token, user, csrf, self.app.flashes.pop(token))
            return
        if path == "/subir":
            month_slug = (query.get("mes") or [""])[0]
            month = self.app.store.month_from_slug(month_slug)
            self._upload(user, csrf, self.app.flashes.pop(token), month)
            return
        if path == "/especiales":
            self._specials(user, csrf, self.app.flashes.pop(token))
            return
        match = re.fullmatch(r"/especiales/(\d+)/imagen", path)
        if match:
            self._special_image(int(match.group(1)))
            return
        if path.startswith("/mes/"):
            month = self.app.store.month_from_slug(path[len("/mes/"):])
            if not month:
                self._not_found()
                return
            self._month(user, csrf, self.app.flashes.pop(token), month)
            return
        if path == "/pdfs":
            self._pdfs(user, csrf, self.app.flashes.pop(token))
            return
        if path.startswith("/pdfs/"):
            self._pdf_file(path[len("/pdfs/"):], query)
            return
        if path == "/cuenta":
            self._account(user, csrf, self.app.flashes.pop(token))
            return
        match = re.fullmatch(r"/foto/([A-Za-z0-9_-]+)/(miniatura|vista|archivo)", path)
        if match:
            self._candidate_file(match.group(1), match.group(2))
            return
        self._not_found()

    def _serve_static(self, path: str) -> None:
        relative = path[len("/static/"):]
        if not relative or "/" in relative or "\\" in relative or relative.startswith("."):
            self._not_found()
            return
        target = STATIC_DIR / relative
        if not target.is_file():
            self._not_found()
            return
        content_type = {
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
        }.get(target.suffix.lower(), "application/octet-stream")
        self._send_file(target, content_type, cache="private, max-age=300")

    def _home(self, token: str, user: dict, csrf: str, flash: dict | None) -> None:
        state = self.app.store.snapshot()
        html = pages.home_page(
            year=self.app.settings.year, auth=self.app.auth, user=user, csrf=csrf,
            months=self.app.store.months, state=state, titles=self.app.store.read_titles(),
            pdf_status=self.app.store.pdf_status(), flash=flash,
        )
        self._html(200, html)

    def _month(self, user: dict, csrf: str, flash: dict | None, month: str) -> None:
        state = self.app.store.snapshot()
        html = pages.month_page(
            year=self.app.settings.year, auth=self.app.auth, user=user, csrf=csrf,
            months=self.app.store.months, month=month, state=state,
            titles=self.app.store.read_titles(), flash=flash,
        )
        self._html(200, html)

    def _upload(self, user: dict, csrf: str, flash: dict | None, month: str | None) -> None:
        state = self.app.store.snapshot()
        html = pages.upload_page(
            year=self.app.settings.year, auth=self.app.auth, user=user, csrf=csrf,
            months=self.app.store.months, state=state,
            selected_month=month, flash=flash,
        )
        self._html(200, html)

    def _pdfs(self, user: dict, csrf: str, flash: dict | None) -> None:
        html = pages.pdfs_page(
            year=self.app.settings.year, auth=self.app.auth, user=user, csrf=csrf,
            months=self.app.store.months, status=self.app.store.pdf_status(), flash=flash,
        )
        self._html(200, html)

    def _account(self, user: dict, csrf: str, flash: dict | None) -> None:
        html = pages.account_page(
            year=self.app.settings.year, settings=self.app.settings,
            auth=self.app.auth, user=user, csrf=csrf, flash=flash,
        )
        self._html(200, html)

    def _specials(self, user: dict, csrf: str, flash: dict | None) -> None:
        html = pages.specials_page(
            year=self.app.settings.year, auth=self.app.auth, user=user, csrf=csrf,
            months=self.app.store.months, specials=self.app.store.specials(), flash=flash,
        )
        self._html(200, html)

    def _special_image(self, index: int) -> None:
        path = self.app.store.special_image_path(index)
        if not path:
            self._not_found()
            return
        content_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        self._send_file(path, content_type, cache="private, max-age=3600")

    def _candidate_file(self, candidate_id: str, kind: str) -> None:
        candidate = self.app.store.get_candidate(candidate_id)
        if not candidate:
            self._not_found()
            return
        if kind == "archivo":
            path = self.app.settings.resolve(candidate["path"])
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send_file(
                path, content_type, disposition="inline",
                filename=candidate.get("original_name") or path.name,
                cache="private, no-store",
            )
            return
        suffix = "-t.jpg" if kind == "miniatura" else "-p.jpg"
        thumb = self.app.settings.thumbs_dir / f"{candidate_id}{suffix}"
        if not thumb.is_file():
            thumb = self.app.settings.resolve(candidate["path"])
        self._send_file(thumb, "image/jpeg", cache="private, max-age=3600")

    def _pdf_file(self, name: str, query: dict[str, list[str]]) -> None:
        if "/" in name or "\\" in name or name.startswith("."):
            self._not_found()
            return
        allowed = {m + ".pdf" for m in self.app.store.months}
        allowed.add(f"calendario-{self.app.settings.year}.pdf")
        if name not in allowed:
            self._not_found()
            return
        path = self.app.settings.pdf_dir / name
        if not path.is_file():
            self._not_found()
            return
        download = (query.get("descargar") or [""])[0] == "1"
        disposition = "attachment" if download else "inline"
        self._send_file(path, "application/pdf", disposition=disposition, filename=name)

    # ------------------------------------------------------------------ POST
    def do_POST(self):  # noqa: N802
        self._extra_headers = []
        self._response_started = False
        try:
            self._route_post()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._server_error()

    def _route_post(self) -> None:
        path, _query = self._path_parts()
        if path == "/login":
            self._handle_login_post()
            return
        token, user = self._current()
        if not user or not token:
            self.close_connection = True
            self._redirect(f"/login?next={quote(self.path, safe='/?=&')}")
            return
        try:
            fields, files = self._read_form()
        except FormError as exc:
            self.close_connection = True
            token, user = self._current()
            if user and token:
                html = pages.error_page(
                    year=self.app.settings.year, title="No se ha podido enviar",
                    message=exc.message, user=user, auth=self.app.auth,
                    csrf=self._csrf(token),
                )
            else:
                html = pages.error_page(
                    year=self.app.settings.year, title="No se ha podido enviar",
                    message=exc.message, back_href="/",
                )
            self._html(exc.status, html)
            return
        if not self.app.auth.verify_csrf(token, fields.get("csrf", "")):
            self._forbidden("El formulario ha caducado o no es válido. Vuelve a intentarlo.")
            return
        csrf = self._csrf(token)
        uid = user["id"]

        try:
            if path == "/salir":
                self._clear_session()
                self._redirect("/login?adios=1")
                return
            if path == "/subir":
                self._handle_upload(token, uid, fields, files)
                return
            match = re.fullmatch(r"/mes/([^/]+)/titulo", path)
            if match:
                month = self.app.store.month_from_slug(match.group(1))
                if not month:
                    self._not_found()
                    return
                try:
                    title = self.app.store.set_title(month, fields.get("titulo", ""), uid)
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    self.app.flash(token, "ok", f"Pie de {month} guardado" + (
                        f": «{title}»." if title else " (sin texto)."))
                self._redirect(f"/mes/{quote(month.lower())}")
                return
            match = re.fullmatch(r"/foto/([A-Za-z0-9_-]+)/elegir", path)
            if match:
                candidate = self.app.store.get_candidate(match.group(1))
                if not candidate:
                    self._not_found()
                    return
                try:
                    self.app.store.select(candidate["month"], candidate["id"], uid)
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    self.app.flash(
                        token, "ok",
                        f"«{candidate.get('original_name')}» ya es la foto de {candidate['month']}.",
                    )
                self._redirect(f"/mes/{quote(candidate['month'].lower())}")
                return
            match = re.fullmatch(r"/foto/([A-Za-z0-9_-]+)/borrar", path)
            if match:
                candidate = self.app.store.get_candidate(match.group(1))
                if not candidate:
                    self._not_found()
                    return
                try:
                    self.app.store.delete(candidate["id"], uid, self.app.auth.is_admin(uid))
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    self.app.flash(
                        token, "ok",
                        f"Se ha borrado «{candidate.get('original_name')}».",
                    )
                self._redirect(f"/mes/{quote(candidate['month'].lower())}")
                return
            match = re.fullmatch(r"/foto/([A-Za-z0-9_-]+)/girar", path)
            if match:
                candidate = self.app.store.get_candidate(match.group(1))
                if not candidate:
                    self._not_found()
                    return
                clockwise = fields.get("direction", "right") != "left"
                try:
                    self.app.store.rotate(candidate["id"], uid, clockwise)
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    sentido = "derecha" if clockwise else "izquierda"
                    self.app.flash(
                        token, "ok",
                        f"«{candidate.get('original_name')}» girada a la {sentido}.",
                    )
                self._redirect(f"/mes/{quote(candidate['month'].lower())}")
                return
            if path == "/especiales":
                upload = next(
                    (f for f in files if f.field == "imagen" and f.filename and f.data),
                    None,
                )
                try:
                    month = int(fields.get("mes", ""))
                    day = int(fields.get("dia", ""))
                except ValueError:
                    month = day = 0
                if upload is None:
                    self.app.flash(token, "error", "Elige una imagen para el día especial.")
                else:
                    try:
                        self.app.store.add_special(
                            month, day, fields.get("titulo", ""),
                            upload.filename, upload.data, uid,
                        )
                    except StoreError as exc:
                        self.app.flash(token, "error", str(exc))
                    else:
                        self.app.flash(
                            token, "ok",
                            f"Día especial añadido: «{fields.get('titulo', '').strip()}».",
                        )
                self._redirect("/especiales")
                return
            match = re.fullmatch(r"/especiales/(\d+)/editar", path)
            if match:
                upload = next(
                    (f for f in files if f.field == "imagen" and f.filename and f.data),
                    None,
                )
                try:
                    month = int(fields.get("mes", ""))
                    day = int(fields.get("dia", ""))
                except ValueError:
                    month = day = 0
                try:
                    self.app.store.update_special(
                        int(match.group(1)), month, day, fields.get("titulo", ""),
                        upload.filename if upload else None,
                        upload.data if upload else None, uid,
                    )
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    self.app.flash(token, "ok", "Día especial actualizado.")
                self._redirect("/especiales")
                return
            match = re.fullmatch(r"/especiales/(\d+)/borrar", path)
            if match:
                try:
                    removed = self.app.store.delete_special(int(match.group(1)), uid)
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    self.app.flash(
                        token, "ok",
                        f"Día especial «{removed.get('title')}» borrado.",
                    )
                self._redirect("/especiales")
                return
            if path == "/pdfs/generar":
                try:
                    result = self.app.store.generate(uid)
                except StoreError as exc:
                    self.app.flash(token, "error", str(exc))
                else:
                    self.app.flash(token, "ok", result.get("message") or "PDFs generados.")
                self._redirect("/pdfs")
                return
            if path == "/cuenta/pin":
                actual = fields.get("actual", "")
                nuevo = fields.get("nuevo", "")
                repetir = fields.get("repetir", "")
                if nuevo != repetir:
                    self.app.flash(token, "error", "Los dos PIN nuevos no coinciden.")
                elif not validate_pin(nuevo):
                    self.app.flash(token, "error", "El PIN debe tener entre 4 y 8 cifras.")
                else:
                    try:
                        new_token = self.app.auth.change_pin(uid, actual, nuevo)
                    except AuthError as exc:
                        self.app.flash(token, "error", str(exc))
                    else:
                        self._set_session(new_token)
                        self.app.flash(new_token, "ok", "PIN cambiado. Toma nota del nuevo.")
                self._redirect("/cuenta")
                return
            if path == "/cuenta/reiniciar":
                if not self.app.auth.is_admin(uid):
                    self._forbidden("Solo Salva puede reiniciar PINs.")
                    return
                target = fields.get("usuario", "")
                if target == uid:
                    self.app.flash(token, "error", "Para tu propio PIN usa «Cambiar mi PIN».")
                elif not self.app.auth.get(target):
                    self.app.flash(token, "error", "Ese usuario no existe.")
                else:
                    pin = self.app.auth.reset_pin(target)
                    self.app.flash(
                        token, "pin", target_name=self.app.auth.display_name(target),
                        user=self.app.auth.display_name(target), pin=pin,
                    )
                self._redirect("/cuenta")
                return
        except Exception:
            traceback.print_exc()
            self._server_error()
            return
        self._not_found()

    def _handle_upload(self, token: str, uid: str, fields: dict[str, str],
                       files: list[UploadedFile]) -> None:
        month = self.app.store.month_from_slug(fields.get("mes", ""))
        if not month:
            self.app.flash(token, "error", "Elige un mes válido.")
            self._redirect("/subir")
            return
        uploads = [
            (f.filename, f.data) for f in files
            if f.field == "fotos" and f.filename and f.data
        ]
        if not uploads:
            self.app.flash(token, "error", "No has seleccionado ninguna foto.")
            self._redirect(f"/subir?mes={quote(month.lower())}")
            return
        try:
            added, errors, auto_selected = self.app.store.add_uploads(month, uploads, uid)
        except StoreError as exc:
            self.app.flash(token, "error", str(exc))
            self._redirect(f"/subir?mes={quote(month.lower())}")
            return
        if added:
            count = len(added)
            message = (
                f"{count} foto subida a {month}." if count == 1
                else f"{count} fotos subidas a {month}."
            )
            if auto_selected:
                message += " La primera ya es la elegida para el calendario."
            if errors:
                message += " No se han podido usar: " + " ".join(errors[:3])
            self.app.flash(token, "ok" if not errors else "warn", message)
            self._redirect(f"/mes/{quote(month.lower())}")
            return
        detail = " ".join(errors[:5])
        if len(errors) > 5:
            detail += f" (y {len(errors) - 5} más)"
        self.app.flash(token, "error", "No se ha subido ninguna foto. " + detail)
        self._redirect(f"/subir?mes={quote(month.lower())}")


class DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, address, handler, app: App):
        self.app = app
        super().__init__(address, handler)


def make_server(app: App, host: str, port: int) -> DashboardHTTPServer:
    return DashboardHTTPServer((host, port), Handler, app)


def local_addresses() -> list[str]:
    result = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET, socket.SOCK_STREAM):
            address = info[4][0]
            if address not in result and not address.startswith("127."):
                result.append(address)
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            address = probe.getsockname()[0]
            if address not in result and not address.startswith("127."):
                result.insert(0, address)
        finally:
            probe.close()
    except OSError:
        pass
    return result


def serve(app: App, host: str, port: int) -> None:
    server = make_server(app, host, port)
    print("Calendario dashboard", __version__)
    print(f"  Año: {app.settings.year}")
    print(f"  Datos: {app.settings.data_dir}")
    print(f"  Local: http://127.0.0.1:{port}")
    if host in ("0.0.0.0", "::"):
        for address in local_addresses():
            print(f"  Red:   http://{address}:{port}")
        print("  Aviso: el tráfico va por HTTP sin cifrar; úsalo en tu red de confianza.")
    print("  Pulsa Ctrl+C para parar.")
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nParando…")
    finally:
        server.server_close()
