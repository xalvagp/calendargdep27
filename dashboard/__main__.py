"""Arranque del dashboard: ``python3 -m dashboard``."""
from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .auth import Auth, AuthError
from .config import DEFAULT_YEAR, Settings
from .server import App, serve
from .store import StoreError


def _print_pins(created: list[tuple[str, str, str]]) -> None:
    if not created:
        return
    print("Usuarios creados. Anota estos PIN iniciales y repártelos:")
    for uid, name, pin in created:
        print(f"  {name:<8} usuario {uid:<6} PIN {pin}")
    print("  Pueden cambiarlos en «Cuenta» al entrar. Si se pierde uno:")
    print("  python3 -m dashboard --reset-pin <usuario>")
    print()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m dashboard",
        description=f"Dashboard para subir fotos y generar los PDFs del calendario (v{__version__}).",
    )
    parser.add_argument("--host", default=os.environ.get("DASHBOARD_HOST", "0.0.0.0"),
                        help="Dirección donde escuchar (por defecto 0.0.0.0, toda la red local).")
    parser.add_argument("--port", type=int, default=int(os.environ.get("DASHBOARD_PORT", "8000")),
                        help="Puerto (por defecto 8000).")
    parser.add_argument("--year", type=int, default=None,
                        help="Año del calendario (por defecto 2027).")
    parser.add_argument("--root", default=None,
                        help="Carpeta del proyecto (por defecto, la de este código).")
    parser.add_argument("--reset-pin", metavar="USUARIO",
                        help="Genera un PIN nuevo para ese usuario y sale.")
    parser.add_argument("--list-users", action="store_true",
                        help="Lista los usuarios y sale.")
    parser.add_argument("--secure-cookie", action="store_true",
                        help="Marca la cookie como Secure (útil detrás de HTTPS).")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = Settings.from_env(root=args.root, year=args.year,
                                     secure_cookie=args.secure_cookie or None)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    try:
        auth = Auth(settings)
        created = auth.ensure_users()
    except AuthError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    _print_pins(created)

    if args.list_users:
        for uid, info in auth.users().items():
            role = "admin" if info.get("role") == "admin" else "usuario"
            print(f"{uid:<8} {info.get('name', uid):<8} {role}")
        return 0

    if args.reset_pin:
        uid = auth.resolve_user(args.reset_pin)
        if not uid:
            print(f"Error: no existe el usuario {args.reset_pin!r}.", file=sys.stderr)
            print("Usuarios: " + ", ".join(auth.users()), file=sys.stderr)
            return 2
        pin = auth.reset_pin(uid)
        print(f"Nuevo PIN para {auth.display_name(uid)} ({uid}): {pin}")
        return 0

    try:
        app = App(settings)
    except (StoreError, AuthError, RuntimeError, OSError) as exc:
        print(f"Error al arrancar: {exc}", file=sys.stderr)
        return 2
    _print_pins(app.initial_pins)
    try:
        serve(app, args.host, args.port)
    except OSError as exc:
        print(f"Error: no puedo escuchar en {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
