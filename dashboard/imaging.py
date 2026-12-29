"""Validación, conversión y miniaturas de las fotos subidas."""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

try:  # Las fotos de iPhone suelen venir en HEIC.
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover - depende del entorno
    pillow_heif = None

from .config import Settings, atomic_write_bytes, ensure_private_dir
from .config import load_generator


MAX_PIXELS = 60_000_000
THUMB_SIZE = 720
PREVIEW_SIZE = 1700
JPEG_QUALITY = 94
SPECIAL_IMAGE_MAX = 600
SPECIAL_JPEG_QUALITY = 90

_SOF_MARKERS = (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF)
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class ImageRejected(ValueError):
    """La imagen no se puede usar; el mensaje se muestra al usuario."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean_original_name(name: str) -> str:
    name = Path(str(name or "foto")).name
    name = "".join(ch for ch in name if ord(ch) >= 32 and ch not in "\r\n\t")
    name = name.strip() or "foto"
    return name[:180]


def _jpeg_info_bytes(data: bytes) -> tuple[int, int, int, int]:
    """(ancho, alto, componentes, bits) leído de los marcadores SOF."""
    if data[:2] != b"\xff\xd8":
        raise ImageRejected("El fichero no es un JPEG válido.")
    i, n = 2, len(data)
    while i < n - 4:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:
            break
        if i + 4 > n:
            break
        seglen = int.from_bytes(data[i + 2:i + 4], "big")
        if seglen < 2:
            break
        if marker in _SOF_MARKERS:
            if i + 9 >= n:
                break
            precision = data[i + 4]
            height = int.from_bytes(data[i + 5:i + 7], "big")
            width = int.from_bytes(data[i + 7:i + 9], "big")
            components = data[i + 9]
            return width, height, components, precision
        i += 2 + seglen
    raise ImageRejected("No encuentro las dimensiones del JPEG.")


def _open_image(data: bytes) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(data))
        width, height = im.size
        if width <= 0 or height <= 0:
            raise ImageRejected("La imagen no tiene dimensiones válidas.")
        if width * height > MAX_PIXELS:
            raise ImageRejected(
                f"La imagen es demasiado grande ({width}×{height}); el máximo son "
                f"{MAX_PIXELS // 1_000_000} megapíxeles."
            )
        im.load()
        return im
    except ImageRejected:
        raise
    except Image.DecompressionBombError as exc:
        raise ImageRejected("La imagen es demasiado grande para procesarla.") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageRejected(
            "No se reconoce el formato de la imagen. Usa JPEG, TIFF, PNG, WebP o HEIC."
        ) from exc


def _rotate_like_pdf(im: Image.Image, orientation: int) -> Image.Image:
    """Misma orientación que aplica generate_calendars.py (solo 3, 6 y 8)."""
    if orientation == 3:
        return im.transpose(Image.Transpose.ROTATE_180)
    if orientation == 6:
        return im.transpose(Image.Transpose.ROTATE_270)
    if orientation == 8:
        return im.transpose(Image.Transpose.ROTATE_90)
    return im


def _to_rgb(im: Image.Image) -> Image.Image:
    if im.mode == "RGB":
        return im
    if im.mode in ("RGBA", "LA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return im.convert("RGB")


def _convert_to_jpeg(data: bytes) -> tuple[bytes, int, int]:
    """Decodifica y hornea la orientación EXIF; devuelve (jpeg, ancho, alto)."""
    im = _open_image(data)
    try:
        if getattr(im, "is_animated", False):
            im.seek(0)
        im = ImageOps.exif_transpose(im)
        im = _to_rgb(im)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=JPEG_QUALITY, subsampling=0)
        return out.getvalue(), im.width, im.height
    except (ValueError, OSError) as exc:
        raise ImageRejected("No se ha podido convertir la imagen a JPEG.") from exc


def _thumb_bytes(path: Path, *, orientation: int, size: int, quality: int,
                 generator) -> bytes:
    try:
        im = Image.open(path)
        im.load()
    except Exception:
        if path.suffix.lower() in (".tif", ".tiff"):
            width, height, rgb = generator.tiff_to_rgb(str(path))
            im = Image.frombytes("RGB", (width, height), rgb)
        else:
            raise
    if orientation:
        im = _rotate_like_pdf(im, orientation)
    im = _to_rgb(im)
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    im.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def _scaled_jpeg(im: Image.Image, size: int, quality: int) -> bytes:
    """Miniatura JPEG a partir de una imagen ya orientada."""
    small = im.copy()
    small.thumbnail((size, size), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    small.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def compute_dpi(generator, width: int, height: int, orientation: int) -> int:
    disp_w, disp_h = (height, width) if orientation in (6, 8) else (width, height)
    dpi = min(
        disp_w / (generator.CONTENT_W / 25.4),
        disp_h / (generator.PHOTO_H / 25.4),
    )
    return int(round(dpi))


def _check_id(candidate_id: str) -> None:
    if not _ID_RE.match(candidate_id):
        raise ValueError("Identificador de foto no válido")


def save_upload(data: bytes, original_name: str, settings: Settings,
                candidate_id: str, generator=None) -> dict:
    """Valida y guarda una foto como candidata. Devuelve sus metadatos."""
    _check_id(candidate_id)
    if not data:
        raise ImageRejected("El fichero está vacío.")
    if len(data) > settings.max_file_bytes:
        raise ImageRejected(
            f"El fichero pesa {len(data) / 1024 / 1024:.1f} MB; el máximo por foto son "
            f"{settings.max_file_bytes / 1024 / 1024:.0f} MB."
        )
    generator = generator or load_generator(str(settings.root_path))
    ensure_private_dir(settings.uploads_dir)
    ensure_private_dir(settings.thumbs_dir)

    original_name = clean_original_name(original_name)
    try:
        opened = _open_image(data)
        fmt = opened.format or ""
        pil_width, pil_height = opened.size
        opened.close()
    except ImageRejected:
        raise

    if fmt == "GIF":
        raise ImageRejected("Los GIF animados no sirven para el calendario; usa JPEG o PNG.")
    if fmt not in ("JPEG", "MPO", "TIFF", "PNG", "WEBP", "HEIF", "AVIF"):
        raise ImageRejected(f"Formato {fmt or 'desconocido'} no soportado; usa JPEG.")

    tmp_path: Path | None = None
    final_bytes: bytes
    extension: str
    width, height = pil_width, pil_height
    orientation = 1

    try:
        if fmt in ("JPEG", "MPO") and data[:2] == b"\xff\xd8":
            jw, jh, components, precision = _jpeg_info_bytes(data)
            if precision == 8 and components in (1, 3, 4):
                final_bytes = data
                extension = ".jpg"
                width, height = jw, jh
                try:
                    with Image.open(io.BytesIO(data)) as exif_im:
                        orientation = int(exif_im.getexif().get(0x0112, 1) or 1)
                except Exception:
                    orientation = 1
            else:
                final_bytes, width, height = _convert_to_jpeg(data)
                extension = ".jpg"
                orientation = 1

        elif fmt == "TIFF":
            # El generador solo entiende TIFF RGB sin comprimir. Para no
            # duplicar esa lógica aquí, se valida con sus propias funciones.
            fd_tmp = settings.uploads_dir / f".{candidate_id}.tmp.tif"
            atomic_write_bytes(fd_tmp, data, mode=0o600)
            tmp_path = fd_tmp
            try:
                tw, th, _rgb = generator.tiff_to_rgb(str(fd_tmp))
                supported = True
            except Exception:
                supported = False
            if supported:
                final_bytes = data
                extension = ".tif"
                width, height = tw, th
                orientation = 1
            else:
                final_bytes, width, height = _convert_to_jpeg(data)
                extension = ".jpg"
                orientation = 1

        else:
            final_bytes, width, height = _convert_to_jpeg(data)
            extension = ".jpg"
            orientation = 1
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass

    path = settings.uploads_dir / f"{candidate_id}{extension}"
    atomic_write_bytes(path, final_bytes, mode=0o600)

    try:
        thumb = _thumb_bytes(
            path, orientation=orientation, size=THUMB_SIZE, quality=82, generator=generator
        )
        preview = _thumb_bytes(
            path, orientation=orientation, size=PREVIEW_SIZE, quality=86, generator=generator
        )
        atomic_write_bytes(settings.thumbs_dir / f"{candidate_id}-t.jpg", thumb, mode=0o600)
        atomic_write_bytes(settings.thumbs_dir / f"{candidate_id}-p.jpg", preview, mode=0o600)
    except Exception as exc:
        for leftover in (path, settings.thumbs_dir / f"{candidate_id}-t.jpg",
                         settings.thumbs_dir / f"{candidate_id}-p.jpg"):
            try:
                leftover.unlink()
            except OSError:
                pass
        raise ImageRejected(
            "La imagen se ha podido leer pero no generar su vista previa. "
            "Prueba a exportarla como JPEG normal."
        ) from exc

    return {
        "path": settings.relative(path),
        "ext": extension,
        "width": width,
        "height": height,
        "orientation": orientation,
        "dpi": compute_dpi(generator, width, height, orientation),
        "size": len(final_bytes),
        "sha256": sha256_hex(final_bytes),
        "original_name": original_name,
        "format": "JPEG" if extension == ".jpg" else "TIFF",
    }


def rotate_candidate(settings: Settings, relative_path: str, *,
                     clockwise: bool, generator=None) -> dict:
    """Gira 90° una foto candidata y regenera sus miniaturas.

    La orientación EXIF se hornea en los píxeles, de modo que la foto y su
    miniatura quedan giradas de forma permanente. Devuelve los metadatos que
    cambian (ancho, alto, orientación, ppp, tamaño y hash).
    """
    path = settings.resolve(relative_path)
    suffix = path.suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".tif", ".tiff"):
        raise ImageRejected("Solo se pueden girar fotos JPEG o TIFF.")
    if not path.is_file():
        raise ImageRejected("No encuentro el fichero de la foto.")
    generator = generator or load_generator(str(settings.root_path))
    try:
        im = Image.open(path)
        im.load()
    except Exception:
        if suffix in (".tif", ".tiff"):
            width, height, rgb = generator.tiff_to_rgb(str(path))
            im = Image.frombytes("RGB", (width, height), rgb)
        else:
            raise ImageRejected("No se ha podido abrir la foto.")
    try:
        im = ImageOps.exif_transpose(im)
        im = _to_rgb(im)
        method = Image.Transpose.ROTATE_270 if clockwise else Image.Transpose.ROTATE_90
        im = im.transpose(method)
        out = io.BytesIO()
        if suffix in (".tif", ".tiff"):
            im.save(out, format="TIFF", compression="raw")
        else:
            im.save(out, format="JPEG", quality=JPEG_QUALITY, subsampling=0)
        data = out.getvalue()
        thumb = _scaled_jpeg(im, THUMB_SIZE, 82)
        preview = _scaled_jpeg(im, PREVIEW_SIZE, 86)
    except (ValueError, OSError) as exc:
        raise ImageRejected("No se ha podido girar la foto.") from exc

    ensure_private_dir(settings.thumbs_dir)
    atomic_write_bytes(path, data, mode=0o600)
    candidate_id = path.stem
    atomic_write_bytes(settings.thumbs_dir / f"{candidate_id}-t.jpg", thumb, mode=0o600)
    atomic_write_bytes(settings.thumbs_dir / f"{candidate_id}-p.jpg", preview, mode=0o600)

    width, height = im.size
    return {
        "width": width,
        "height": height,
        "orientation": 1,
        "dpi": compute_dpi(generator, width, height, 1),
        "size": len(data),
        "sha256": sha256_hex(data),
    }


def save_special_image(data: bytes, original_name: str, settings: Settings,
                       filename: str) -> dict:
    """Guarda la imagen de un día especial como JPEG compatible con el generador.

    Acepta los mismos formatos que las fotos de los meses (JPEG, TIFF, PNG,
    WebP o HEIC), hornea la orientación EXIF y limita el lado mayor para que
    los PDFs no crezcan de más. Devuelve sus metadatos básicos.
    """
    if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
        raise ImageRejected("Nombre de imagen no válido.")
    if not data:
        raise ImageRejected("El fichero está vacío.")
    if len(data) > settings.max_file_bytes:
        raise ImageRejected(
            f"El fichero pesa {len(data) / 1024 / 1024:.1f} MB; el máximo por imagen son "
            f"{settings.max_file_bytes / 1024 / 1024:.0f} MB."
        )
    try:
        im = _open_image(data)
        if getattr(im, "is_animated", False):
            im.seek(0)
        im = ImageOps.exif_transpose(im)
        im = _to_rgb(im)
        im.thumbnail((SPECIAL_IMAGE_MAX, SPECIAL_IMAGE_MAX), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=SPECIAL_JPEG_QUALITY, subsampling=0)
        payload = out.getvalue()
    except ImageRejected:
        raise
    except (ValueError, OSError) as exc:
        raise ImageRejected("No se ha podido convertir la imagen del día especial.") from exc

    settings.specials_dir.mkdir(parents=True, exist_ok=True)
    target = settings.specials_dir / filename
    atomic_write_bytes(target, payload, mode=0o644)
    return {"width": im.width, "height": im.height, "size": len(payload)}


def remove_files(settings: Settings, candidate_id: str, relative_path: str) -> None:
    path = settings.resolve(relative_path)
    for target in (path,
                   settings.thumbs_dir / f"{candidate_id}-t.jpg",
                   settings.thumbs_dir / f"{candidate_id}-p.jpg"):
        try:
            target.unlink()
        except OSError:
            pass
