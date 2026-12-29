"""Configuración y utilidades comunes del dashboard."""
from __future__ import annotations

import importlib.util
import os
import secrets
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


DEFAULT_YEAR = 2027

# "Yo" es Salva (xalvagp): su cumpleaños aparece como "Salva" en especiales.json.
DEFAULT_USERS = (
    {"id": "marta", "name": "Marta", "role": "user"},
    {"id": "clara", "name": "Clara", "role": "user"},
    {"id": "nana", "name": "Naná", "role": "user"},
    {"id": "salva", "name": "Salva", "role": "admin"},
)

MAX_TITLE_LEN = 60
MAX_SPECIAL_TITLE_LEN = 30
MIN_PIN_LEN = 4
MAX_PIN_LEN = 8


@dataclass(frozen=True)
class Settings:
    """Rutas y límites del tablero. Todo cuelga de ``root``."""

    root: Path
    year: int = DEFAULT_YEAR
    max_upload_bytes: int = 80 * 1024 * 1024
    max_file_bytes: int = 60 * 1024 * 1024
    session_days: int = 30
    secure_cookie: bool = False

    @property
    def root_path(self) -> Path:
        return Path(self.root).resolve()

    @property
    def data_dir(self) -> Path:
        return self.root_path / ".dashboard"

    @property
    def users_file(self) -> Path:
        return self.data_dir / "usuarios.json"

    @property
    def secret_file(self) -> Path:
        return self.data_dir / "secret"

    @property
    def state_file(self) -> Path:
        return self.data_dir / f"estado-{self.year}.json"

    @property
    def thumbs_dir(self) -> Path:
        return self.data_dir / "miniaturas"

    @property
    def uploads_dir(self) -> Path:
        return self.root_path / "subidas" / str(self.year)

    @property
    def pics_dir(self) -> Path:
        return self.root_path / "pics" / str(self.year)

    @property
    def titles_file(self) -> Path:
        return self.pics_dir / "titles.txt"

    @property
    def pdf_dir(self) -> Path:
        return self.root_path / "calendarios_pdf"

    @property
    def generator_file(self) -> Path:
        return self.root_path / "generate_calendars.py"

    @property
    def specials_file(self) -> Path:
        return self.root_path / "especiales.json"

    @property
    def specials_dir(self) -> Path:
        return self.root_path / "imagenes_special_days"

    def relative(self, path: Path) -> str:
        """Ruta relativa a la raíz, con separadores POSIX (para el JSON)."""
        try:
            return path.resolve().relative_to(self.root_path).as_posix()
        except ValueError:
            return path.as_posix()

    def resolve(self, relative_path: str) -> Path:
        return self.root_path / relative_path

    @classmethod
    def from_env(cls, root: str | os.PathLike[str] | None = None, year: int | None = None,
                 secure_cookie: bool | None = None) -> "Settings":
        root_path = Path(root) if root else Path(__file__).resolve().parent.parent
        if year is None:
            try:
                year = int(os.environ.get("CALENDAR_YEAR", DEFAULT_YEAR))
            except ValueError:
                year = DEFAULT_YEAR
        max_mb = os.environ.get("DASHBOARD_MAX_MB", "80")
        try:
            max_upload = max(1, int(max_mb)) * 1024 * 1024
        except ValueError:
            max_upload = 80 * 1024 * 1024
        if secure_cookie is None:
            secure_cookie = os.environ.get("DASHBOARD_SECURE_COOKIE", "").lower() in ("1", "true", "yes")
        return cls(
            root=root_path,
            year=year,
            max_upload_bytes=max_upload,
            max_file_bytes=max(1, int(max_upload * 0.75)),
            secure_cookie=secure_cookie,
        )


def ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass


def atomic_write_bytes(path: Path, data: bytes, mode: int = 0o600) -> None:
    """Escribe un fichero de forma atómica (temp + rename en el mismo directorio)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def atomic_write_text(path: Path, text: str, mode: int = 0o600) -> None:
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def new_secret() -> bytes:
    return secrets.token_bytes(32)


@lru_cache(maxsize=8)
def load_generator(root: str):
    """Carga generate_calendars.py de ``root`` sin ejecutar main()."""
    path = Path(root) / "generate_calendars.py"
    if not path.is_file():
        raise RuntimeError(f"No encuentro el generador: {path}")
    spec = importlib.util.spec_from_file_location("calendario_generate_calendars", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"No puedo cargar el generador: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
