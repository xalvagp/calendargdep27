from __future__ import annotations

import http.cookiejar
import io
import json
import re
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from dashboard.auth import Auth
from dashboard.config import Settings
from dashboard.config import load_generator
from dashboard.imaging import rotate_candidate, save_upload
from dashboard.server import App, make_server
from dashboard.store import Store, StoreError

REPO_ROOT = Path(__file__).resolve().parent.parent
MONTHS = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
          "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


def jpeg_bytes(width: int = 1200, height: int = 840, color=(90, 120, 100)) -> bytes:
    im = Image.new("RGB", (width, height), color)
    out = io.BytesIO()
    im.save(out, format="JPEG", quality=92)
    return out.getvalue()


def png_bytes(width: int = 800, height: int = 600, color=(50, 90, 160)) -> bytes:
    im = Image.new("RGB", (width, height), color)
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def make_root(base: str) -> Path:
    root = Path(base)
    shutil.copy2(REPO_ROOT / "generate_calendars.py", root / "generate_calendars.py")
    shutil.copy2(REPO_ROOT / "especiales.json", root / "especiales.json")
    shutil.copytree(REPO_ROOT / "imagenes_special_days", root / "imagenes_special_days")
    pics = root / "pics" / "2027"
    pics.mkdir(parents=True)
    for index, month in enumerate(MONTHS):
        im = Image.new("RGB", (1000, 700), (40 + index * 12, 80 + index * 4, 120))
        im.save(pics / f"{month}.jpg", quality=90)
    (pics / "titles.txt").write_text(
        "\n".join(f"Pie de {month}" for month in MONTHS) + "\n", encoding="utf-8"
    )
    return root


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, base: str):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirect()
        )

    def request(self, path: str, data: bytes | None = None, headers: dict | None = None):
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            response = self.opener.open(req)
        except urllib.error.HTTPError as error:
            response = error
        body = response.read()
        response.close()
        return response.status, dict(response.headers), body

    def get(self, path: str):
        return self.request(path)

    def post(self, path: str, fields: dict[str, str]):
        body = urllib.parse.urlencode(fields).encode("utf-8")
        return self.request(
            path, data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )


def csrf_of(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    if not match:
        raise AssertionError("No hay token CSRF en la página")
    return match.group(1)


def multipart(fields: dict[str, str], files: list[tuple[str, str, bytes, str]]):
    boundary = "----dashboard-test-boundary"
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    for field_name, filename, data, content_type in files:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field_name}"; '
            f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode("utf-8")
        )
        parts.append(data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return (
        f"multipart/form-data; boundary={boundary}",
        b"".join(parts),
    )


class AuthTests(unittest.TestCase):
    def test_pins_tokens_and_csrf(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            auth = Auth(settings)
            created = auth.ensure_users()
            self.assertEqual([wanted[0] for wanted in created],
                             ["marta", "clara", "nana", "salva"])
            pins = {uid: pin for uid, _name, pin in created}
            self.assertTrue(auth.verify_pin("salva", pins["salva"]))
            self.assertFalse(auth.verify_pin("salva", "000000"))
            self.assertEqual(auth.resolve_user("Nana"), "nana")
            self.assertEqual(auth.resolve_user("Naná"), "nana")

            token = auth.issue_token("salva")
            user = auth.user_from_token(token)
            self.assertEqual(user["id"], "salva")
            self.assertTrue(auth.is_admin("salva"))
            self.assertFalse(auth.is_admin("marta"))
            self.assertTrue(auth.verify_csrf(token, auth.csrf_for(token)))
            self.assertFalse(auth.verify_csrf(token, "otro"))

            new_token = auth.change_pin("salva", pins["salva"], "123456")
            self.assertIsNone(auth.user_from_token(token))
            self.assertEqual(auth.user_from_token(new_token)["id"], "salva")
            self.assertTrue(auth.verify_pin("salva", "123456"))

            new_pin = auth.reset_pin("marta")
            self.assertTrue(auth.verify_pin("marta", new_pin))
            self.assertFalse(auth.verify_pin("marta", pins["marta"]))

    def test_users_are_private_and_hashed(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            auth = Auth(settings)
            created = auth.ensure_users()
            salva_pin = next(pin for uid, _name, pin in created if uid == "salva")
            stored = json.loads(settings.users_file.read_text(encoding="utf-8"))
            self.assertNotIn(salva_pin, json.dumps(stored))
            self.assertTrue(stored["users"]["salva"]["pin"].startswith("pbkdf2_sha256$"))
            self.assertEqual(oct(settings.users_file.stat().st_mode & 0o777), "0o600")


class StoreTests(unittest.TestCase):
    def test_upload_select_title_and_pdfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            store = Store(settings)
            state = store.snapshot()
            self.assertEqual(len(state["candidates"]), 12)
            self.assertTrue(all(m["photo"] for m in state["months"].values()))

            image = jpeg_bytes(color=(200, 90, 50))
            added, errors, auto = store.add_uploads(
                "Enero", [("nueva.jpg", image)], "marta"
            )
            self.assertTrue(added)
            self.assertEqual(errors, [])
            self.assertFalse(auto)
            candidate = added[0]
            self.assertEqual((settings.root / candidate["path"]).read_bytes(), image)
            self.assertEqual(store.selected_for("Enero")["id"], "inicial-enero")

            store.select("Enero", candidate["id"], "marta")
            self.assertEqual(
                (settings.pics_dir / "Enero.jpg").read_bytes(), image
            )
            self.assertEqual(store.selected_for("Enero")["id"], candidate["id"])

            duplicate, duplicate_errors, _auto = store.add_uploads(
                "Enero", [("otra.jpg", image)], "clara"
            )
            self.assertEqual(duplicate, [])
            self.assertIn("ya está", duplicate_errors[0])

            store.set_title("Enero", "  Una   prueba  ", "clara")
            self.assertEqual(store.read_titles()[0], "Una prueba")
            store.set_title("Enero", "", "clara")
            self.assertEqual(store.read_titles()[0], "")
            self.assertEqual(len(settings.titles_file.read_text(encoding="utf-8").splitlines()), 12)

            result = store.generate("salva")
            self.assertTrue(result["ok"])
            status = store.pdf_status()
            self.assertTrue(status["up_to_date"])
            self.assertEqual(status["missing_files"], [])
            self.assertTrue((settings.pdf_dir / "calendario-2027.pdf").is_file())
            self.assertTrue((settings.pdf_dir / "Enero.pdf").is_file())
            self.assertEqual(len(list(settings.pdf_dir.glob("*.pdf"))), 13)

            store.set_title("Enero", "Otro pie", "marta")
            self.assertFalse(store.pdf_status()["up_to_date"])

    def test_selected_photo_cannot_be_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            store = Store(settings)
            with self.assertRaises(StoreError):
                store.delete("inicial-enero", "system", False)
            with self.assertRaises(StoreError):
                store.delete("inicial-enero", "marta", False)
            added, _errors, _auto = store.add_uploads(
                "Enero", [("extra.jpg", jpeg_bytes())], "marta"
            )
            store.delete(added[0]["id"], "marta", False)
            self.assertIsNone(store.get_candidate(added[0]["id"]))
            with self.assertRaises(StoreError):
                store.delete("inicial-enero", "salva", True)

    def test_rotate_updates_selected_canonical(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            store = Store(settings)
            before = store.selected_for("Enero")
            self.assertEqual((before["width"], before["height"]), (1000, 700))
            rotated = store.rotate(before["id"], "marta", True)
            self.assertEqual((rotated["width"], rotated["height"]), (700, 1000))
            self.assertEqual(rotated["orientation"], 1)
            self.assertEqual(
                (settings.pics_dir / "Enero.jpg").read_bytes(),
                (settings.root / rotated["path"]).read_bytes(),
            )
            self.assertEqual(
                (settings.thumbs_dir / f"{before['id']}-p.jpg").is_file(), True
            )
            state = store.snapshot()
            self.assertEqual(state["activity"][0]["action"], "girar")
            self.assertEqual(state["activity"][0]["detail"], "derecha")

    def test_missing_canonical_is_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            store = Store(settings)
            (settings.pics_dir / "Febrero.jpg").unlink()
            store.snapshot()
            # La foto elegida se restaura desde la candidata para no romper el
            # calendario por un borrado accidental.
            self.assertTrue((settings.pics_dir / "Febrero.jpg").is_file())
            for month in ("Marzo", "Abril"):
                (settings.pics_dir / f"{month}.jpg").unlink()
            state = store.snapshot()
            # Al no haber candidata seleccionada válida, se recupera también.
            self.assertTrue(all(store.gen.find_image(m, str(settings.pics_dir))
                                for m in store.months))

    def test_specials_management(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=Path(make_root(tmp)), year=2027)
            store = Store(settings)
            self.assertTrue(any(s["month"] == 2 and s["day"] == 10
                                for s in store.specials()))
            added = store.add_special(
                4, 3, "  Cumple   de prueba ", "x.png", png_bytes(), "marta"
            )
            self.assertEqual(added["title"], "Cumple de prueba")
            self.assertTrue(added["image"].endswith(".jpg"))
            self.assertTrue(added["image_exists"])
            with Image.open(settings.specials_dir / added["image"]) as stored:
                self.assertEqual(stored.size, (600, 450))
            with self.assertRaises(StoreError):
                store.add_special(4, 3, "Otro", "x.png", png_bytes(), "marta")
            with self.assertRaises(StoreError):
                store.add_special(2, 29, "Bisiesto", "x.png", png_bytes(), "marta")
            idx = next(i for i, s in enumerate(store.specials())
                       if s["month"] == 4 and s["day"] == 3)
            old_image = added["image"]
            edited = store.update_special(
                idx, 4, 4, "Movido", "n.png", png_bytes(), "clara"
            )
            self.assertEqual((edited["month"], edited["day"], edited["title"]),
                             (4, 4, "Movido"))
            self.assertNotEqual(edited["image"], old_image)
            self.assertFalse((settings.specials_dir / old_image).exists())
            self.assertTrue((settings.specials_dir / edited["image"]).exists())
            idx = next(i for i, s in enumerate(store.specials())
                       if s["month"] == 4 and s["day"] == 4)
            removed = store.delete_special(idx, "salva")
            self.assertEqual(removed["title"], "Movido")
            self.assertFalse((settings.specials_dir / edited["image"]).exists())
            actions = [a["action"] for a in store.snapshot()["activity"][:3]]
            self.assertIn("especial-borrar", actions)
            self.assertIn("especial-editar", actions)
            self.assertIn("especial-alta", actions)


class ImagingTests(unittest.TestCase):
    def test_jpeg_is_preserved_and_png_is_converted(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=make_root(tmp), year=2027)
            generator = load_generator(str(settings.root_path))
            original = jpeg_bytes(1400, 1000, (10, 80, 120))
            meta = save_upload(original, "foto.jpg", settings, "prueba-jpeg", generator)
            self.assertEqual((settings.root_path / meta["path"]).read_bytes(), original)
            self.assertEqual(meta["width"], 1400)
            self.assertEqual(meta["height"], 1000)
            self.assertEqual(meta["dpi"], 119)

            png = Image.new("RGBA", (1600, 1100), (250, 200, 60, 128))
            buffer = io.BytesIO()
            png.save(buffer, format="PNG")
            meta = save_upload(buffer.getvalue(), "foto.png", settings, "prueba-png", generator)
            self.assertEqual(meta["ext"], ".jpg")
            self.assertEqual(meta["format"], "JPEG")
            self.assertTrue((settings.root_path / meta["path"]).read_bytes().startswith(b"\xff\xd8"))

    def test_exif_orientation_and_heic(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=make_root(tmp), year=2027)
            generator = load_generator(str(settings.root_path))
            image = Image.new("RGB", (1600, 1200), (30, 120, 60))
            exif = image.getexif()
            exif[0x0112] = 6
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=90, exif=exif)
            meta = save_upload(buffer.getvalue(), "movil.jpg", settings, "prueba-exif", generator)
            self.assertEqual(meta["orientation"], 6)
            self.assertEqual(meta["width"], 1600)
            self.assertEqual(meta["height"], 1200)
            self.assertEqual(meta["dpi"], 108)
            with Image.open(settings.thumbs_dir / "prueba-exif-p.jpg") as preview:
                self.assertEqual(preview.size, (1200, 1600))

            try:
                import pillow_heif
                pillow_heif.register_heif_opener()
                buffer = io.BytesIO()
                image.save(buffer, format="HEIF", quality=80)
            except Exception:
                self.skipTest("pillow-heif no está disponible para crear un HEIC de prueba")
            meta = save_upload(buffer.getvalue(), "movil.heic", settings, "prueba-heic", generator)
            self.assertEqual(meta["format"], "JPEG")
            self.assertEqual(meta["ext"], ".jpg")

    def test_rotate_photo_swaps_dimensions_and_bakes_orientation(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(root=make_root(tmp), year=2027)
            generator = load_generator(str(settings.root_path))
            image = Image.new("RGB", (1200, 800), (200, 20, 20))
            image.paste((20, 20, 200), (600, 0, 1200, 800))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=95)
            meta = save_upload(buffer.getvalue(), "girar.jpg", settings, "prueba-girar", generator)
            rotated = rotate_candidate(
                settings, meta["path"], clockwise=True, generator=generator
            )
            self.assertEqual((rotated["width"], rotated["height"]), (800, 1200))
            self.assertEqual(rotated["orientation"], 1)
            self.assertNotEqual(rotated["sha256"], meta["sha256"])
            with Image.open(settings.root_path / meta["path"]) as result:
                self.assertEqual(result.size, (800, 1200))
                top = result.getpixel((400, 100))
                bottom = result.getpixel((400, 1100))
                self.assertGreater(top[0], top[2])
                self.assertGreater(bottom[2], bottom[0])
            with Image.open(settings.thumbs_dir / "prueba-girar-p.jpg") as preview:
                self.assertEqual(preview.size, (800, 1200))


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(root=make_root(self.tmp.name), year=2027)
        self.app = App(self.settings)
        self.server = make_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"
        self.pins = {uid: pin for uid, _name, pin in self.app.initial_pins}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def test_full_flow(self):
        client = Client(self.base)
        status, headers, _body = client.get("/")
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/login")

        status, headers, _body = client.post("/login", {
            "usuario": "salva", "pin": self.pins["salva"], "next": "/",
        })
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        self.assertTrue(any(c.name == "calendario_sesion" for c in client.jar))

        status, _headers, body = client.get("/")
        self.assertEqual(status, 200)
        self.assertIn("Los doce meses", body.decode("utf-8"))
        self.assertIn("Calendario 2027", body.decode("utf-8"))
        csrf = csrf_of(body.decode("utf-8"))

        content_type, payload = multipart(
            {"csrf": csrf, "mes": "Enero"},
            [("fotos", "prueba.jpg", jpeg_bytes(color=(20, 160, 90)), "image/jpeg")],
        )
        status, headers, _body = client.request(
            "/subir", data=payload, headers={"Content-Type": content_type}
        )
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/mes/enero")
        state = self.app.store.snapshot()
        added = [c for c in state["candidates"] if c["original_name"] == "prueba.jpg"]
        self.assertEqual(len(added), 1)
        candidate_id = added[0]["id"]

        status, _headers, body = client.get(f"/foto/{candidate_id}/miniatura")
        self.assertEqual(status, 200)
        self.assertEqual(_headers["Content-Type"], "image/jpeg")
        status, headers, _body = client.post(
            f"/foto/{candidate_id}/girar", {"csrf": csrf, "direction": "left"}
        )
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/mes/enero")
        rotated = self.app.store.get_candidate(candidate_id)
        self.assertEqual((rotated["width"], rotated["height"]), (840, 1200))
        status, _headers, body = client.get("/mes/enero")
        self.assertEqual(status, 200)
        self.assertIn("prueba.jpg", body.decode("utf-8"))
        # La URL de la foto cambia con el hash para no servir la imagen vieja
        # desde la caché del navegador.
        self.assertIn(
            f"/foto/{candidate_id}/miniatura?v={rotated['sha256'][:12]}",
            body.decode("utf-8"),
        )

        csrf = csrf_of(body.decode("utf-8"))
        status, _headers, _body = client.post(
            f"/foto/{candidate_id}/elegir", {"csrf": csrf}
        )
        self.assertEqual(status, 303)
        self.assertEqual(self.app.store.selected_for("Enero")["id"], candidate_id)

        status, _headers, _body = client.post("/pdfs/generar", {"csrf": csrf})
        self.assertEqual(status, 303)
        self.assertTrue(self.app.store.pdf_status()["up_to_date"])
        status, headers, _body = client.get("/pdfs/calendario-2027.pdf?descargar=1")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/pdf")
        self.assertIn("attachment", headers["Content-Disposition"])

        status, _headers, _body = client.post("/salir", {"csrf": csrf})
        self.assertEqual(status, 303)
        status, headers, _body = client.get("/")
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/login")

    def test_login_errors_csrf_and_admin_reset(self):
        client = Client(self.base)
        status, _headers, _body = client.post("/login", {
            "usuario": "marta", "pin": "000000", "next": "/",
        })
        self.assertEqual(status, 401)

        status, headers, _body = client.post("/login", {
            "usuario": "marta", "pin": self.pins["marta"], "next": "/cuenta",
        })
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/cuenta")
        status, _headers, body = client.get("/cuenta")
        self.assertEqual(status, 200)
        self.assertNotIn("Solo Salva", body.decode("utf-8"))
        csrf = csrf_of(body.decode("utf-8"))

        status, _headers, _body = client.post("/cuenta/reiniciar", {
            "csrf": csrf, "usuario": "clara",
        })
        self.assertEqual(status, 403)

        status, _headers, _body = client.post("/mes/enero/titulo", {
            "csrf": "token-falso", "titulo": "No debería",
        })
        self.assertEqual(status, 403)
        self.assertEqual(self.app.store.read_titles()[0], "Pie de Enero")

    def test_specials_page_and_management(self):
        client = Client(self.base)
        status, headers, _body = client.post("/login", {
            "usuario": "salva", "pin": self.pins["salva"], "next": "/especiales",
        })
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/especiales")
        status, _headers, body = client.get("/especiales")
        self.assertEqual(status, 200)
        self.assertIn("Días especiales", body.decode("utf-8"))
        csrf = csrf_of(body.decode("utf-8"))

        content_type, payload = multipart(
            {"csrf": csrf, "mes": "4", "dia": "5", "titulo": "Prueba especial"},
            [("imagen", "dia.png", png_bytes(), "image/png")],
        )
        status, headers, _body = client.request(
            "/especiales", data=payload, headers={"Content-Type": content_type}
        )
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/especiales")
        specials = self.app.store.specials()
        added = [s for s in specials if s["title"] == "Prueba especial"]
        self.assertEqual(len(added), 1)
        index = specials.index(added[0])
        status, headers, image = client.get(f"/especiales/{index}/imagen")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertEqual(image[:2], b"\xff\xd8")

        status, _headers, body = client.get("/especiales")
        csrf = csrf_of(body.decode("utf-8"))
        status, headers, _body = client.post(f"/especiales/{index}/editar", {
            "csrf": csrf, "mes": "4", "dia": "6", "titulo": "Editado",
        })
        self.assertEqual(status, 303)
        specials = self.app.store.specials()
        edited = [s for s in specials if s["title"] == "Editado"]
        self.assertEqual(len(edited), 1)
        self.assertEqual((edited[0]["month"], edited[0]["day"]), (4, 6))

        status, _headers, body = client.get("/especiales")
        csrf = csrf_of(body.decode("utf-8"))
        status, headers, _body = client.post(
            f"/especiales/{specials.index(edited[0])}/borrar", {"csrf": csrf}
        )
        self.assertEqual(status, 303)
        self.assertNotIn("Editado", [s["title"] for s in self.app.store.specials()])

    def test_static_login_and_health_are_public(self):
        client = Client(self.base)
        status, headers, body = client.get("/static/app.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])
        self.assertIn(".topbar", body.decode("utf-8", "replace"))
        status, _headers, body = client.get("/salud")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "year": 2027})
        status, _headers, body = client.get("/login")
        self.assertEqual(status, 200)
        self.assertIn("¿Quién eres?", body.decode("utf-8"))
        # Las páginas privadas no se sirven sin sesión.
        status, headers, _body = client.get("/pdfs")
        self.assertEqual(status, 303)
        self.assertTrue(headers["Location"].startswith("/login?next="))


if __name__ == "__main__":
    unittest.main()
