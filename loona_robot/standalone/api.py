"""Samodzielne API i panel WWW Loony."""

import argparse
from contextlib import ExitStack, asynccontextmanager
from getpass import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
import uvicorn

from loona_robot import LoonaController
from loona_robot.http import create_web_router
from loona_robot.http.router import API, _create_router, invalid_request as invalid_request_response
from loona_robot.http.router import problem, problem_doc, validate_api_post, validate_mutation_origin
from loona_robot.http.schemas import Problem
from loona_robot.setup import fingerprint_for, read_local_config, verify_host, write_local
from loona_robot.telemetry import configured_profile_path, configured_tls

PANEL_PORT = 8780


def create_app(pilot, setup=None):
    @asynccontextmanager
    async def lifespan(_app):
        yield
        pilot.close()

    app = FastAPI(title="Loona API", version="1.0.0", docs_url=None, redoc_url=None,
                  description="Lokalny dostęp do własnej Loony. Przyjęcie polecenia nie potwierdza ruchu.",
                  lifespan=lifespan)
    @app.middleware("http")
    async def local_requests(request, call_next):
        host = request.headers.get("host", "").lower()
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", host):
            return problem(request, 400, "Użyj lokalnego adresu panelu.")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            denied = validate_mutation_origin(request)
            if denied is not None:
                return denied
            if request.url.path.startswith(API + "/setup/") and (
                    origin is None or request.headers.get("x-loona-setup") != "1"):
                return problem(request, 403, "Open setup in the local Loona panel.")
            if request.url.path.startswith(API + "/") and request.method == "POST":
                denied = validate_api_post(request)
                if denied is not None:
                    return denied
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if request.url.path == "/media/" else "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(self)"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, error):
        return problem(request, error.status_code, str(error.detail), error.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        return invalid_request_response(request, error)

    @app.exception_handler(Exception)
    async def internal_error(request, _error):
        return problem(request, 500, "Usługa nie mogła obsłużyć żądania.")

    app.include_router(_create_router(pilot, setup))
    app.include_router(create_web_router(pilot))
    generate_schema = app.openapi

    def schema():
        spec = generate_schema()
        spec.setdefault("components", {}).setdefault("schemas", {})["Problem"] = Problem.model_json_schema()
        for path in spec["paths"].values():
            for operation in path.values():
                if "422" in operation["responses"]:
                    operation["responses"]["422"] = problem_doc(422)
        return spec

    app.openapi = schema

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Uruchom lokalny panel i API")
    serve.add_argument("--config", type=Path, default=Path.cwd() / "loona.local.toml")
    serve.add_argument("--open-browser", action="store_true")
    configure = commands.add_parser("setup", help="Configure account and device in the terminal")
    configure.add_argument("--config", type=Path, default=Path.cwd() / "loona.local.toml")
    configure.add_argument("--lang", choices=("pl", "en"), default="pl")
    configure.add_argument("--open-browser", action="store_true")
    fingerprint = commands.add_parser("fingerprint", help="Odczytaj odcisk certyfikatu własnej Loony")
    fingerprint.add_argument("--host", required=True)
    fingerprint.add_argument("--config", type=Path, default=Path.cwd() / "loona.local.toml")
    login = commands.add_parser("login", help="Zapisz lokalny profil konta")
    login.add_argument("--config", type=Path, default=Path.cwd() / "loona.local.toml")
    args = parser.parse_args(argv)
    try:
        args.config = args.config.resolve()
        if args.command == "login":
            config = read_local_config(args.config)
            import sys
            from loona_robot.keyi import account_profile

            if not sys.stdin.isatty():
                raise ValueError("Logowanie wymaga lokalnego terminala.")
            tls = configured_tls(args.config, config)
            path = configured_profile_path(args.config, config)
            protected_paths = {args.config, *(file.resolve() for file in tls.values())}
            if path.resolve() in protected_paths:
                raise ValueError("Profil konta wymaga osobnego pliku poza konfiguracją i plikami TLS.")
            region = input("Region konta KEYi [EU/US/JP/CN, Enter = EU]: ").strip().upper() or "EU"
            email = input("E-mail konta Hello Loona: ").strip()
            profile = account_profile(email, getpass("Hasło Hello Loona: "), region, **tls)
            write_local(path, json.dumps(profile, indent=2) + "\n")
            if "account" in config:
                print("Zapisano profil. Panel z sekcją [account] nadal używa profilu z pliku TOML.")
            else:
                print("Zapisano lokalny profil konta.")
            return 0
        if args.command == "fingerprint":
            config = read_local_config(args.config)
            print(fingerprint_for(verify_host(args.host), configured_tls(args.config, config)))
            return 0

        setup = LoonaController(args.config)
        if args.command == "setup":
            setup_terminal(setup, args.lang)
        url = f"http://127.0.0.1:{PANEL_PORT}/"
        browser_url = f"{url}?lang={args.lang}" if args.command == "setup" else url
        with ExitStack() as stack:
            if args.open_browser:
                browser_path = next((Path(os.environ.get(key, "")) / suffix
                                     for key, suffix in (
                                         ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
                                         ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
                                     ) if (Path(os.environ.get(key, "")) / suffix).is_file()), None)
                if browser_path is None:
                    raise ValueError("Chrome or Edge was not found. Run without --open-browser.")
                browser_profile = stack.enter_context(tempfile.TemporaryDirectory(
                    prefix="loona-browser-", ignore_cleanup_errors=True))
                browser = stack.enter_context(subprocess.Popen([
                    str(browser_path), f"--user-data-dir={browser_profile}", "--no-first-run",
                    "--disable-background-networking", "--disable-features=WebRtcHideLocalIpsWithMdns",
                    browser_url,
                ]))
                stack.callback(lambda: browser.terminate() if browser.poll() is None else None)
            print(f"Panel Loona · {url}\nDokumentacja API · {url}docs", flush=True)
            uvicorn.run(create_app(setup, setup), host="127.0.0.1", port=PANEL_PORT, access_log=False,
                        proxy_headers=False,
                        timeout_graceful_shutdown=5)
    except (OSError, ValueError, EOFError) as error:
        parser.exit(1, f"Loona: {error}\n")
    return 0


def setup_terminal(setup, language):
    import sys

    en = language == "en"
    if not sys.stdin.isatty():
        raise ValueError("Setup needs an interactive terminal." if en else "Konfiguracja wymaga terminala.")
    host = verify_host(input("Loona address: " if en else "Adres Loony: ").strip())
    pin = setup.fingerprint(host)
    print(("Certificate fingerprint: " if en else "Odcisk certyfikatu: ") + pin)
    if input("Trust this device? [y/N]: " if en else "Zaufaj temu urządzeniu? [t/N]: ").lower() != ("y" if en else "t"):
        raise ValueError("Setup cancelled." if en else "Anulowano konfigurację.")
    account = {}
    if not setup.saved_profile() or input(
        "Use saved account? [Y/n]: " if en else "Użyć zapisanego konta? [T/n]: "
    ).strip().lower() == "n":
        account = {
            "region": input("KEYi region [EU/US/JP/CN, EU]: ").strip().upper() or "EU",
            "email": input("Email: " if en else "E-mail: ").strip(),
            "password": getpass("Password: " if en else "Hasło: "),
        }
    remember = input("Save locally after verification? [y/N]: " if en else
                     "Zapisać lokalnie po weryfikacji? [t/N]: ").lower() == ("y" if en else "t")
    result = setup.apply(host, pin, remember=remember, **account)
    print("Device verified." if en else "Urządzenie zweryfikowane.")
    print(json.dumps(result["readings"], ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
