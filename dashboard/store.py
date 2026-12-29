"""Estado del calendario: candidatas, selección por mes, títulos y PDFs."""
from __future__ import annotations

import copy
import calendar
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from .auth import now_iso
from .config import (
    MAX_SPECIAL_TITLE_LEN,
    MAX_TITLE_LEN,
    Settings,
    atomic_write_bytes,
    ensure_private_dir,
    load_generator,
)
from .imaging import (
    ImageRejected,
    remove_files,
    rotate_candidate,
    save_special_image,
    save_upload,
    sha256_hex,
)


class StoreError(Exception):
    """Error de negocio con un mensaje apto para mostrar."""


def _slug(text: str) -> str:
    return text.strip().lower()


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.gen = load_generator(str(settings.root_path))
        self.months = list(self.gen.MESES)
        self._month_by_slug = {_slug(m): m for m in self.months}
        self._lock = threading.RLock()
        self._pdf_lock = threading.Lock()
        self._sync_errors: set[str] = set()
        self._ensure_paths()
        self.state = self._load_or_init()
        self._sync_state()

    # ------------------------------------------------------------------ rutas
    def _ensure_paths(self) -> None:
        for path in (self.settings.data_dir, self.settings.thumbs_dir,
                     self.settings.uploads_dir):
            ensure_private_dir(path)
        for path in (self.settings.pics_dir, self.settings.pdf_dir):
            path.mkdir(parents=True, exist_ok=True)

    def month_from_slug(self, slug: str) -> str | None:
        return self._month_by_slug.get(_slug(slug))

    def slug_of(self, month: str) -> str:
        return _slug(month)

    # ------------------------------------------------------------------ estado
    def _load_or_init(self) -> dict:
        path = self.settings.state_file
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("estado inválido")
                if int(data.get("year", 0)) != self.settings.year:
                    raise ValueError("el año del estado no coincide")
                data.setdefault("candidates", [])
                data.setdefault("months", {})
                data.setdefault("activity", [])
                data.setdefault("generated", {})
                if not isinstance(data["candidates"], list) or not isinstance(data["months"], dict):
                    raise ValueError("estado inválido")
                for month in self.months:
                    data["months"].setdefault(month, {"photo": None})
                return data
            except (ValueError, OSError, json.JSONDecodeError) as exc:
                backup = path.with_suffix(path.suffix + ".corrupto")
                try:
                    path.replace(backup)
                except OSError:
                    pass
                raise StoreError(
                    f"El estado del dashboard no es válido ({exc}). Lo he apartado como "
                    f"{backup.name}; arráncame de nuevo para reconstruirlo desde pics/."
                ) from exc
        return self._create_initial_state()

    def _create_initial_state(self) -> dict:
        data = {
            "year": self.settings.year,
            "candidates": [],
            "months": {month: {"photo": None} for month in self.months},
            "activity": [],
            "generated": {},
        }
        migrated = 0
        for month in self.months:
            path = self.gen.find_image(month, str(self.settings.pics_dir))
            if not path:
                continue
            source = Path(path)
            try:
                candidate_id = f"inicial-{_slug(month)}"
                candidate = self._store_candidate(
                    month=month,
                    data=source.read_bytes(),
                    original_name=source.name,
                    source_kind="inicial",
                    uploader="system",
                    candidate_id=candidate_id,
                    uploaded_at=datetime.fromtimestamp(
                        source.stat().st_mtime
                    ).astimezone().isoformat(timespec="seconds"),
                )
            except (ImageRejected, OSError) as exc:
                print(f"AVISO: no puedo importar {path}: {exc}", file=sys.stderr)
                continue
            data["candidates"].append(candidate)
            data["months"][month] = {
                "photo": candidate_id,
                "selected_at": now_iso(),
                "selected_by": "system",
            }
            migrated += 1
        if migrated:
            self._append_activity(
                data,
                "inicio",
                user="system",
                month=None,
                candidate_id=None,
                filename=None,
                detail=f"{migrated} fotos existentes",
            )
        self._write_state(data)
        return data

    def _write_state(self, data: dict | None = None) -> None:
        data = self.state if data is None else data
        atomic_write_bytes(
            self.settings.state_file,
            json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"),
            mode=0o600,
        )

    def _save(self) -> None:
        self._write_state(self.state)

    def _append_activity(self, data: dict, action: str, *, user: str, month: str | None,
                         candidate_id: str | None, filename: str | None,
                         detail: str | None = None) -> None:
        data.setdefault("activity", []).insert(0, {
            "ts": now_iso(),
            "user": user,
            "action": action,
            "month": month,
            "candidate": candidate_id,
            "filename": filename,
            **({"detail": detail} if detail else {}),
        })
        del data["activity"][80:]

    def _log(self, action: str, *, user: str, month: str | None, candidate_id: str | None,
             filename: str | None, detail: str | None = None) -> None:
        self._append_activity(
            self.state, action, user=user, month=month, candidate_id=candidate_id,
            filename=filename, detail=detail,
        )

    def snapshot(self) -> dict:
        with self._lock:
            self._sync_state()
            return copy.deepcopy(self.state)

    def _candidate(self, candidate_id: str | None) -> dict | None:
        if not candidate_id:
            return None
        for candidate in self.state["candidates"]:
            if candidate.get("id") == candidate_id:
                return candidate
        return None

    def get_candidate(self, candidate_id: str) -> dict | None:
        with self._lock:
            candidate = self._candidate(candidate_id)
            return copy.deepcopy(candidate) if candidate else None

    def candidates_for(self, month: str, state: dict | None = None) -> list[dict]:
        data = state or self.state
        return [copy.deepcopy(c) for c in data["candidates"] if c.get("month") == month]

    def selected_for(self, month: str, state: dict | None = None) -> dict | None:
        data = state or self.state
        candidate_id = data["months"].get(month, {}).get("photo")
        candidate = self._candidate(candidate_id)
        return copy.deepcopy(candidate) if candidate else None

    # ------------------------------------------------------------------ sincronía con pics/
    def _sync_state(self) -> None:
        """Mantiene el estado coherente con los ficheros reales de pics/AAAA."""
        changed = False
        for month in self.months:
            month_state = self.state["months"].setdefault(month, {"photo": None})
            selected = self._candidate(month_state.get("photo"))
            canonical = self.gen.find_image(month, str(self.settings.pics_dir))

            if selected and not self.settings.resolve(selected["path"]).is_file():
                selected = None
                month_state["photo"] = None
                changed = True
            if selected is None:
                if month_state.get("photo") is None and canonical and month not in self._sync_errors:
                    try:
                        candidate = self._ingest_canonical(month, canonical)
                    except ImageRejected as exc:
                        self._sync_errors.add(month)
                        print(f"AVISO: no puedo leer {canonical}: {exc}", file=sys.stderr)
                        continue
                    self.state["candidates"].append(candidate)
                    month_state.update({
                        "photo": candidate["id"],
                        "selected_at": now_iso(),
                        "selected_by": "system",
                    })
                    selected = candidate
                    changed = True
                else:
                    if month_state.get("photo") is not None:
                        month_state["photo"] = None
                        changed = True
                    continue

            if selected is None:
                continue
            selected_path = self.settings.resolve(selected["path"])
            if canonical:
                canonical_path = Path(canonical)
                same_extension = canonical_path.suffix.lower() == Path(selected["path"]).suffix.lower()
                same_size = canonical_path.stat().st_size == int(selected.get("size", -1))
            else:
                same_extension = same_size = False
            if not canonical or not same_extension or not same_size:
                try:
                    self._write_canonical(month, selected)
                    changed = True
                except OSError as exc:
                    print(f"AVISO: no puedo escribir la foto de {month}: {exc}", file=sys.stderr)
        if changed:
            self._save()

    def _ingest_canonical(self, month: str, canonical: str) -> dict:
        path = Path(canonical)
        candidate_id = f"rec-{self.gen.MESES.index(month) + 1:02d}-{secrets.token_hex(3)}"
        return self._store_candidate(
            month=month,
            data=path.read_bytes(),
            original_name=path.name,
            source_kind="recuperada",
            uploader="system",
            candidate_id=candidate_id,
            uploaded_at=datetime.fromtimestamp(path.stat().st_mtime).astimezone()
            .isoformat(timespec="seconds"),
        )

    # ------------------------------------------------------------------ candidatas
    def _store_candidate(self, *, month: str, data: bytes, original_name: str,
                         source_kind: str, uploader: str, candidate_id: str,
                         uploaded_at: str | None = None) -> dict:
        meta = save_upload(data, original_name, self.settings, candidate_id, self.gen)
        return {
            "id": candidate_id,
            "month": month,
            "uploader": uploader,
            "source": source_kind,
            "uploaded_at": uploaded_at or now_iso(),
            **meta,
        }

    def _new_id(self) -> str:
        return "foto-%s-%s" % (
            datetime.now().strftime("%Y%m%d-%H%M%S"),
            secrets.token_hex(3),
        )

    def _duplicate_in_month(self, month: str, sha256: str) -> dict | None:
        for candidate in self.state["candidates"]:
            if candidate.get("month") == month and candidate.get("sha256") == sha256:
                return candidate
        return None

    def add_uploads(self, month: str, uploads: list[tuple[str, bytes]],
                    uploader: str) -> tuple[list[dict], list[str], bool]:
        """Guarda hasta todas las fotos válidas. Devuelve (añadidas, errores, auto_elegida)."""
        if month not in self.months:
            raise StoreError("Mes no válido.")
        if not uploads:
            raise StoreError("No has seleccionado ninguna foto.")
        if len(uploads) > 30:
            raise StoreError("Máximo 30 fotos por subida.")
        added: list[dict] = []
        errors: list[str] = []
        auto_selected = False
        for name, data in uploads:
            try:
                if len(data) == 0:
                    raise ImageRejected("El fichero está vacío.")
                if len(data) > self.settings.max_file_bytes:
                    raise ImageRejected(
                        f"pesa {len(data) / 1024 / 1024:.1f} MB y el máximo son "
                        f"{self.settings.max_file_bytes / 1024 / 1024:.0f} MB"
                    )
                sha = sha256_hex(data)
                with self._lock:
                    duplicate = self._duplicate_in_month(month, sha)
                    if duplicate:
                        raise ImageRejected("esta misma foto ya está subida en este mes")
                candidate_id = self._new_id()
                candidate = self._store_candidate(
                    month=month,
                    data=data,
                    original_name=name,
                    source_kind="subida",
                    uploader=uploader,
                    candidate_id=candidate_id,
                )
            except ImageRejected as exc:
                errors.append(f"{name}: {exc}")
                continue
            with self._lock:
                duplicate = self._duplicate_in_month(month, candidate["sha256"])
                if duplicate:
                    remove_files(self.settings, candidate_id, candidate["path"])
                    errors.append(f"{name}: esta misma foto ya está subida en este mes")
                    continue
                self.state["candidates"].append(candidate)
                self._log("subir", user=uploader, month=month, candidate_id=candidate_id,
                          filename=candidate["original_name"])
                added.append(candidate)
                self._save()

        if added:
            with self._lock:
                if not self.state["months"].get(month, {}).get("photo"):
                    self.select(month, added[0]["id"], uploader)
                    auto_selected = True
        return added, errors, auto_selected

    def select(self, month: str, candidate_id: str, user: str) -> dict:
        with self._lock:
            candidate = self._candidate(candidate_id)
            if not candidate:
                raise StoreError("La foto ya no existe.")
            if candidate.get("month") != month:
                raise StoreError("Esa foto no pertenece a este mes.")
            if not self.settings.resolve(candidate["path"]).is_file():
                raise StoreError("No encuentro el fichero de esa foto.")
            current = self.state["months"].setdefault(month, {"photo": None})
            if current.get("photo") != candidate_id:
                self._write_canonical(month, candidate)
                current.update({
                    "photo": candidate_id,
                    "selected_at": now_iso(),
                    "selected_by": user,
                })
                self._log("elegir", user=user, month=month, candidate_id=candidate_id,
                          filename=candidate["original_name"])
                self._save()
            self._sync_errors.discard(month)
            return copy.deepcopy(candidate)

    def rotate(self, candidate_id: str, user: str, clockwise: bool) -> dict:
        with self._lock:
            candidate = self._candidate(candidate_id)
            if not candidate:
                raise StoreError("La foto ya no existe.")
            if not self.settings.resolve(candidate["path"]).is_file():
                raise StoreError("No encuentro el fichero de esa foto.")
            try:
                meta = rotate_candidate(
                    self.settings, candidate["path"],
                    clockwise=clockwise, generator=self.gen,
                )
            except ImageRejected as exc:
                raise StoreError(str(exc)) from exc
            candidate.update(meta)
            month = candidate["month"]
            if self.state["months"].get(month, {}).get("photo") == candidate_id:
                try:
                    self._write_canonical(month, candidate)
                except OSError as exc:
                    raise StoreError(
                        f"No se ha podido actualizar la foto elegida de {month}: {exc}"
                    ) from exc
            self._log("girar", user=user, month=month, candidate_id=candidate_id,
                      filename=candidate["original_name"],
                      detail="derecha" if clockwise else "izquierda")
            self._save()
            return copy.deepcopy(candidate)

    def _write_canonical(self, month: str, candidate: dict) -> None:
        source = self.settings.resolve(candidate["path"])
        extension = Path(candidate["path"]).suffix
        self.settings.pics_dir.mkdir(parents=True, exist_ok=True)
        target = self.settings.pics_dir / f"{month}{extension}"
        atomic_write_bytes(target, source.read_bytes(), mode=0o644)
        # Si antes había otro formato para el mismo mes, sobra.
        for ext in self.gen.EXT:
            for candidate_ext in (ext, ext.upper()):
                other = self.settings.pics_dir / f"{month}{candidate_ext}"
                if other.name != target.name and other.exists():
                    try:
                        other.unlink()
                    except OSError:
                        pass

    def delete(self, candidate_id: str, user: str, is_admin: bool) -> dict:
        with self._lock:
            candidate = self._candidate(candidate_id)
            if not candidate:
                raise StoreError("La foto ya no existe.")
            if candidate.get("uploader") != user and not is_admin:
                raise StoreError("Solo quien la subió (o Salva) puede borrar esta foto.")
            month = candidate["month"]
            if self.state["months"].get(month, {}).get("photo") == candidate_id:
                raise StoreError(
                    "Esa es la foto elegida para el calendario. Elige otra antes de borrarla."
                )
            remove_files(self.settings, candidate_id, candidate["path"])
            self.state["candidates"] = [
                c for c in self.state["candidates"] if c.get("id") != candidate_id
            ]
            self._log("borrar", user=user, month=month, candidate_id=candidate_id,
                      filename=candidate["original_name"])
            self._save()
            return copy.deepcopy(candidate)

    # ------------------------------------------------------------------ días especiales
    def _read_specials(self) -> list[dict]:
        path = self.settings.specials_file
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = copy.deepcopy(getattr(self.gen, "SPECIAL_DAYS", []))
        except (OSError, ValueError):
            raw = []
        if not isinstance(raw, list):
            raw = []
        specials = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                month = int(item.get("month"))
                day = int(item.get("day"))
            except (TypeError, ValueError):
                continue
            if not (1 <= month <= 12) or not (1 <= day <= 31):
                continue
            specials.append({
                "month": month,
                "day": day,
                "title": str(item.get("title") or "").strip(),
                "image": str(item.get("image") or "").strip(),
            })
        specials.sort(key=lambda s: (s["month"], s["day"]))
        return specials

    def _write_specials(self, specials: list[dict]) -> None:
        lines = ["["]
        for i, spec in enumerate(specials):
            line = "  " + json.dumps(spec, ensure_ascii=False)
            lines.append(line + ("," if i < len(specials) - 1 else ""))
        lines.append("]")
        atomic_write_bytes(
            self.settings.specials_file,
            ("\n".join(lines) + "\n").encode("utf-8"),
            mode=0o644,
        )

    @staticmethod
    def _safe_image_name(name: str) -> bool:
        return bool(name) and "/" not in name and "\\" not in name and not name.startswith(".")

    def _special_view(self, spec: dict) -> dict:
        view = dict(spec)
        name = str(spec.get("image") or "")
        path = self.settings.specials_dir / name if self._safe_image_name(name) else None
        if path is not None and path.is_file():
            stat = path.stat()
            view["image_exists"] = True
            view["image_version"] = f"{stat.st_mtime_ns}-{stat.st_size}"
            view["image_size"] = stat.st_size
        else:
            view["image_exists"] = False
            view["image_version"] = ""
            view["image_size"] = 0
        return view

    def specials(self) -> list[dict]:
        with self._lock:
            return [self._special_view(s) for s in self._read_specials()]

    def special_image_path(self, index: int) -> Path | None:
        with self._lock:
            specials = self._read_specials()
            if not (0 <= index < len(specials)):
                return None
            name = str(specials[index].get("image") or "")
            if not self._safe_image_name(name):
                return None
            path = self.settings.specials_dir / name
            return path if path.is_file() else None

    def _validate_special(self, month: int, day: int, title: str,
                          specials: list[dict], ignore_index: int | None = None) -> str:
        if not (1 <= month <= 12):
            raise StoreError("Mes no válido.")
        max_day = calendar.monthrange(self.settings.year, month)[1]
        if not (1 <= day <= max_day):
            raise StoreError(
                f"{self.months[month - 1]} de {self.settings.year} no tiene día {day}."
            )
        title = " ".join(str(title or "").split())
        if not title:
            raise StoreError("El título del día especial no puede estar vacío.")
        if len(title) > MAX_SPECIAL_TITLE_LEN:
            raise StoreError(
                f"Cada título puede tener como máximo {MAX_SPECIAL_TITLE_LEN} caracteres."
            )
        for i, spec in enumerate(specials):
            if ignore_index is not None and i == ignore_index:
                continue
            if spec["month"] == month and spec["day"] == day:
                raise StoreError(
                    f"Ya hay un día especial el {day} de {self.months[month - 1]}."
                )
        return title

    def add_special(self, month: int, day: int, title: str, image_name: str | None,
                    image_data: bytes | None, user: str) -> dict:
        with self._lock:
            specials = self._read_specials()
            title = self._validate_special(month, day, title, specials)
            if not image_data:
                raise StoreError("Elige una imagen para el día especial.")
            filename = f"esp-{month:02d}-{day:02d}-{secrets.token_hex(4)}.jpg"
            try:
                save_special_image(image_data, image_name or filename, self.settings, filename)
            except ImageRejected as exc:
                raise StoreError(str(exc)) from exc
            specials.append({"month": month, "day": day, "title": title, "image": filename})
            specials.sort(key=lambda s: (s["month"], s["day"]))
            self._write_specials(specials)
            self._log("especial-alta", user=user, month=self.months[month - 1],
                      candidate_id=None, filename=filename, detail=title)
            self._save()
            return self._special_view(
                {"month": month, "day": day, "title": title, "image": filename}
            )

    def update_special(self, index: int, month: int, day: int, title: str,
                       image_name: str | None, image_data: bytes | None, user: str) -> dict:
        with self._lock:
            specials = self._read_specials()
            if not (0 <= index < len(specials)):
                raise StoreError("Ese día especial ya no existe.")
            current = specials[index]
            title = self._validate_special(month, day, title, specials, ignore_index=index)
            old_image = str(current.get("image") or "")
            filename = old_image
            if image_data:
                filename = f"esp-{month:02d}-{day:02d}-{secrets.token_hex(4)}.jpg"
                try:
                    save_special_image(image_data, image_name or filename,
                                       self.settings, filename)
                except ImageRejected as exc:
                    raise StoreError(str(exc)) from exc
            current.update({"month": month, "day": day, "title": title, "image": filename})
            specials.sort(key=lambda s: (s["month"], s["day"]))
            self._write_specials(specials)
            if (image_data and old_image != filename and self._safe_image_name(old_image)
                    and not any(s.get("image") == old_image for s in specials)):
                try:
                    (self.settings.specials_dir / old_image).unlink()
                except OSError:
                    pass
            self._log("especial-editar", user=user, month=self.months[month - 1],
                      candidate_id=None, filename=filename or None, detail=title)
            self._save()
            return self._special_view(
                {"month": month, "day": day, "title": title, "image": filename}
            )

    def delete_special(self, index: int, user: str) -> dict:
        with self._lock:
            specials = self._read_specials()
            if not (0 <= index < len(specials)):
                raise StoreError("Ese día especial ya no existe.")
            removed = specials.pop(index)
            self._write_specials(specials)
            image = str(removed.get("image") or "")
            if (image and self._safe_image_name(image)
                    and not any(s.get("image") == image for s in specials)):
                try:
                    (self.settings.specials_dir / image).unlink()
                except OSError:
                    pass
            self._log("especial-borrar", user=user, month=self.months[removed["month"] - 1],
                      candidate_id=None, filename=image or None, detail=removed["title"])
            self._save()
            return removed

    # ------------------------------------------------------------------ títulos
    def _read_raw_titles(self) -> list[str]:
        try:
            lines = self.settings.titles_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        cleaned = [" ".join(line.split()) for line in lines]
        while len(cleaned) > 12 and not cleaned[-1]:
            cleaned.pop()
        return cleaned

    def read_titles(self) -> list[str]:
        lines = self._read_raw_titles()
        if len(lines) != 12:
            return [""] * 12
        return lines

    def _write_titles(self, lines: list[str]) -> None:
        if len(lines) != 12:
            raise StoreError("titles.txt tiene que tener 12 líneas.")
        for title in lines:
            if len(title) > MAX_TITLE_LEN:
                raise StoreError(f"Cada título puede tener como máximo {MAX_TITLE_LEN} caracteres.")
        atomic_write_bytes(
            self.settings.titles_file,
            ("\n".join(lines) + "\n").encode("utf-8"),
            mode=0o644,
        )

    def set_title(self, month: str, title: str, user: str) -> str:
        if month not in self.months:
            raise StoreError("Mes no válido.")
        title = " ".join(str(title or "").split())
        if len(title) > MAX_TITLE_LEN:
            raise StoreError(f"Cada título puede tener como máximo {MAX_TITLE_LEN} caracteres.")
        with self._lock:
            titles = self.read_titles()
            index = self.months.index(month)
            if titles[index] == title:
                return title
            titles[index] = title
            self._write_titles(titles)
            self._log("titulo", user=user, month=month, candidate_id=None, filename=None,
                      detail=title or "(sin texto)")
            self._save()
        return title

    # ------------------------------------------------------------------ PDFs
    def fingerprint(self) -> str:
        parts = {"year": self.settings.year, "months": {}, "titles": self._read_raw_titles()}
        for month in self.months:
            canonical = self.gen.find_image(month, str(self.settings.pics_dir))
            if canonical:
                stat = Path(canonical).stat()
                parts["months"][month] = {
                    "name": Path(canonical).name,
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                }
            else:
                parts["months"][month] = None
        for key, path in (("generator", self.settings.generator_file),
                          ("specials", self.settings.specials_file)):
            try:
                parts[key] = sha256_hex(path.read_bytes())
            except OSError:
                parts[key] = None
        specials_dir = self.settings.specials_dir
        if specials_dir.is_dir():
            parts["special_images"] = {
                p.name: {"size": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
                for p in sorted(specials_dir.iterdir()) if p.is_file()
            }
        else:
            parts["special_images"] = {}
        return hashlib.sha256(
            json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()

    def missing_months(self) -> list[str]:
        with self._lock:
            return [m for m in self.months if not self.gen.find_image(
                m, str(self.settings.pics_dir))]

    def low_dpi_months(self, state: dict | None = None) -> list[tuple[str, int]]:
        data = state or self.state
        result = []
        for month in self.months:
            candidate = self.selected_for(month, data)
            if candidate and int(candidate.get("dpi", 0)) < 300:
                result.append((month, int(candidate.get("dpi", 0))))
        return result

    def pdf_status(self) -> dict:
        with self._lock:
            generated = self.state.get("generated") or {}
            expected = [f"{m}.pdf" for m in self.months] + [
                f"calendario-{self.settings.year}.pdf"
            ]
            missing_files = [name for name in expected
                             if not (self.settings.pdf_dir / name).is_file()]
            current = self.fingerprint()
            up_to_date = bool(
                generated.get("ok")
                and generated.get("fingerprint") == current
                and not missing_files
            )
            return {
                "generated": copy.deepcopy(generated),
                "up_to_date": up_to_date,
                "missing_files": missing_files,
                "fingerprint": current,
                "missing_months": self.missing_months(),
                "low_dpi": self.low_dpi_months(),
                "pdfs": self.list_pdfs(),
            }

    def list_pdfs(self) -> list[dict]:
        names = [m + ".pdf" for m in self.months] + [
            f"calendario-{self.settings.year}.pdf"
        ]
        result = []
        for name in names:
            path = self.settings.pdf_dir / name
            if not path.is_file():
                continue
            stat = path.stat()
            result.append({
                "name": name,
                "size": stat.st_size,
                "mtime": datetime.fromtimestamp(stat.st_mtime).astimezone()
                .isoformat(timespec="seconds"),
                "combined": name.startswith("calendario-"),
                "month": name[:-4] if not name.startswith("calendario-") else None,
            })
        return result

    def generate(self, user: str) -> dict:
        with self._pdf_lock:
            with self._lock:
                self._sync_state()
                missing = [m for m in self.months if not self.gen.find_image(
                    m, str(self.settings.pics_dir))]
                if missing:
                    raise StoreError(
                        "Faltan fotos para: " + ", ".join(missing) +
                        ". Completa los 12 meses antes de generar."
                    )
                fingerprint = self.fingerprint()
                tmp_dir = tempfile.mkdtemp(prefix="pdf-", dir=str(self.settings.data_dir))
                log_parts: list[str] = []
                ok = True
                message = ""
                try:
                    commands = [
                        ("PDFs por mes", [str(self.settings.year)]),
                        ("PDF combinado", [str(self.settings.year), "--combined"]),
                    ]
                    for title, args in commands:
                        command = [
                            sys.executable, str(self.settings.generator_file),
                            *args, "--out", tmp_dir,
                        ]
                        try:
                            proc = subprocess.run(
                                command,
                                cwd=str(self.settings.root_path),
                                capture_output=True,
                                text=True,
                                encoding="utf-8",
                                errors="replace",
                                timeout=600,
                            )
                        except (OSError, subprocess.SubprocessError) as exc:
                            ok = False
                            message = f"No se ha podido lanzar el generador ({title}): {exc}"
                            log_parts.append(f"$ {' '.join(command)}\n{exc}\n")
                            break
                        output = (proc.stdout or "") + (proc.stderr or "")
                        log_parts.append(f"$ {' '.join(command)}\n{output}")
                        if proc.returncode != 0:
                            ok = False
                            message = f"El generador ha fallado en «{title}»."
                            break
                    if ok:
                        self.settings.pdf_dir.mkdir(parents=True, exist_ok=True)
                        produced = sorted(Path(tmp_dir).glob("*.pdf"))
                        if len(produced) < 13:
                            ok = False
                            message = (
                                f"El generador solo ha producido {len(produced)} PDFs "
                                "(se esperaban 13)."
                            )
                        else:
                            try:
                                for path in produced:
                                    target = self.settings.pdf_dir / path.name
                                    try:
                                        os.replace(path, target)
                                    except OSError:
                                        shutil.copy2(path, target)
                                        path.unlink()
                            except OSError as exc:
                                ok = False
                                message = f"No se han podido guardar los PDFs: {exc}"
                            else:
                                message = "PDFs generados: 12 meses + calendario completo."
                    log = "\n".join(log_parts).replace(tmp_dir, str(self.settings.pdf_dir))
                    self.state["generated"] = {
                        "at": now_iso(),
                        "by": user,
                        "ok": ok,
                        "fingerprint": fingerprint if ok else None,
                        "log": log[-12000:],
                        "message": message,
                    }
                    if ok:
                        self._log("pdf", user=user, month=None, candidate_id=None,
                                  filename=f"calendario-{self.settings.year}.pdf",
                                  detail=message)
                    else:
                        self._log("pdf-error", user=user, month=None, candidate_id=None,
                                  filename=None, detail=message)
                    self._save()
                finally:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                if not ok:
                    raise StoreError("No se han podido generar los PDFs. Mira el registro.")
                return copy.deepcopy(self.state["generated"])
