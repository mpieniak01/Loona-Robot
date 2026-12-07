"""Samodzielne API i panel WWW Loony."""

import argparse
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime
from getpass import getpass
from html import escape
from http import HTTPStatus
import ipaddress
import json
import os
from pathlib import Path
from queue import Empty, Full
import re
import subprocess
import tempfile
import time
import tomllib
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
import uvicorn

from loona_setup import Setup, SetupError, client_sdk, fingerprint_for, load_profile, valid_profile

ROOT = Path(__file__).resolve().parent
API = "/api/v1"
MAX_JPEG_BYTES = 512 * 1024
BOUNDARY = "loona-frame"
Direction = Literal["forward", "backward", "left", "right"]
ShowNumber = Literal[101, 201, 301, 401]
Phase = Literal["idle", "reading", "connecting", "active", "dance-starting", "dancing"]
MediaPhase = Literal["connecting", "accepted", "connected"]
OperationState = Literal["queued", "sent", "confirmed", "completed", "cancelled", "failed"]
MOVEMENT_COMMANDS = {
    "forward": "forward-stop", "backward": "backward-stop",
    "left": "opposite-turn-stop", "right": "turn-stop",
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class OperatorCommand(Input):
    operator_ready: Literal[True]

    @field_validator("operator_ready", mode="before")
    @classmethod
    def require_confirmation(cls, value):
        if value is not True:
            raise ValueError("Potwierdzenie musi mieć wartość true.")
        return value


class Movement(OperatorCommand):
    direction: Direction


class Action(OperatorCommand):
    action: Literal["stand", "make-a-face", "shy"]


class Show(OperatorCommand):
    number: ShowNumber

    @field_validator("number", mode="before")
    @classmethod
    def require_integer(cls, value):
        if type(value) is not int:
            raise ValueError("Numer pokazu musi być liczbą całkowitą.")
        return value


class Note(Input):
    text: Annotated[str, Field(min_length=1, max_length=280, pattern=r"\S")]


class DeviceAddress(Input):
    host: Annotated[str, Field(min_length=1, max_length=253)]


class NewAccount(Input):
    region: Literal["EU", "US", "JP", "CN"]
    email: Annotated[str, Field(min_length=1, max_length=254)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=512)]


class SetupInput(DeviceAddress):
    fingerprint: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    remember: bool = False
    account: NewAccount | None = None


class SetupInfo(BaseModel):
    configured: bool
    host: str | None
    saved_account: bool
    remembered: bool


class IceCandidate(Input):
    candidate: Annotated[str, Field(min_length=1, max_length=8192)]
    sdpMid: str | None = None
    sdpMLineIndex: Annotated[int, Field(ge=0, le=255)] | None = None
    usernameFragment: str | None = None


class OfferSignal(Input):
    type: Literal["offer"]
    sdp: Annotated[str, Field(min_length=1, max_length=64000)]


class IceSignal(Input):
    type: Literal["ice"]
    ice: IceCandidate


class BrowserState(Input):
    type: Literal["connected", "disconnected", "closed"]


class BrowserMessage(Input):
    type: Literal["error", "log"]
    text: Annotated[str, Field(max_length=1024)]


BrowserSignal = Annotated[OfferSignal | IceSignal | BrowserState | BrowserMessage,
                          Field(discriminator="type")]


class MediaEvent(BaseModel):
    type: Literal["go", "answer", "ice", "closed"]
    sdp: str | None = None
    candidate: str | None = None
    sdpMid: str | None = None
    sdpMLineIndex: int | None = None
    usernameFragment: str | None = None


class Operation(BaseModel):
    id: str
    action: str
    state: OperationState
    created_at: datetime
    updated_at: datetime
    detail: str | None


class Readings(BaseModel):
    battery: int | None
    firmware: str | None
    volume: int | None
    mode: int | None
    posture: int | None
    time: datetime
    age_seconds: float


class MediaStatus(BaseModel):
    id: str
    phase: MediaPhase
    frame_age_seconds: float | None


class Event(BaseModel):
    id: int
    time: datetime
    message: str


class EventPage(BaseModel):
    events: list[Event]
    next_after: int


class Status(BaseModel):
    phase: Phase
    mode: int | None
    posture: int | None
    busy: bool
    readings: Readings | None
    media: MediaStatus | None
    events: list[Event]
    drive_state: Literal["unknown", "moving", "stop_sent"]


class Preset(BaseModel):
    id: Literal["make-a-face", "shy"]
    label: str


class MediaCapabilities(BaseModel):
    video: bool
    listen: bool
    talk: bool


class Capabilities(BaseModel):
    movements: list[Direction]
    actions: list[Preset]
    shows: list[ShowNumber]
    media: MediaCapabilities


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str


def problem(request, status, detail, headers=None, code=None):
    data = Problem(title=HTTPStatus(status).phrase, status=status, detail=detail,
                   instance=request.url.path)
    body = data.model_dump()
    if code:
        body["code"] = code
    return JSONResponse(body, status_code=status, headers=headers,
                        media_type="application/problem+json")


def problem_doc(status):
    return {"description": HTTPStatus(status).phrase, "content": {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}},
    }}


COMMAND = {"status_code": 202, "response_model": Operation, "responses": {
    202: {"headers": {"Location": {"description": "Adres stanu polecenia", "schema": {"type": "string"}}}},
    409: problem_doc(409), 413: problem_doc(413), 415: problem_doc(415), 422: problem_doc(422),
}}
MEDIA_ERRORS = {410: problem_doc(410)}
FRAME_ERRORS = {**MEDIA_ERRORS, 503: problem_doc(503)}


def stream_frames(video):
    after = -1
    while not video.closed:
        jpeg, sequence, _epoch = video.get_frame(after=after, timeout=1)
        if jpeg is None:
            time.sleep(0.06)
            continue
        after = sequence
        header = f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n\r\n"
        yield header.encode("ascii") + jpeg + b"\r\n"


def create_app(pilot, setup=None, *, status_only=False):
    @asynccontextmanager
    async def lifespan(_app):
        yield
        pilot.close()

    app = FastAPI(title="Loona API", version="1.0.0", docs_url=None, redoc_url=None,
                  description="Lokalny dostęp do własnej Loony. Przyjęcie polecenia nie potwierdza ruchu.",
                  lifespan=lifespan)
    router = APIRouter(prefix=API, responses={
        400: problem_doc(400), 403: problem_doc(403), 500: problem_doc(500),
    })

    @app.middleware("http")
    async def local_requests(request, call_next):
        host = request.headers.get("host", "").lower()
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", host):
            return problem(request, 400, "Użyj lokalnego adresu panelu.")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if ((origin is not None and origin.lower() != f"http://{host}")
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                return problem(request, 403, "Polecenie musi pochodzić z lokalnej aplikacji.")
            if request.url.path.startswith(API + "/setup/") and (
                    origin is None or request.headers.get("x-loona-setup") != "1"):
                return problem(request, 403, "Open setup in the local Loona panel.")
            if request.url.path.startswith(API + "/") and request.method == "POST":
                content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
                length = request.headers.get("content-length")
                if content_type == "application/json" and length and length.isdecimal() and int(length) > 65536:
                    return problem(request, 413, "Treść JSON przekracza 64 KiB.")
                if content_type not in ("application/json", "image/jpeg") and (
                        length not in (None, "0") or "transfer-encoding" in request.headers):
                    return problem(request, 415, "Użyj JSON lub właściwego typu klatki JPEG.")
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
        fields = [".".join(str(part) for part in item["loc"][1:]) or str(item["loc"][0])
                  for item in error.errors()]
        return problem(request, 422, "Sprawdź pola: " + ", ".join(dict.fromkeys(fields)) + ".")

    @app.exception_handler(Exception)
    async def internal_error(request, _error):
        return problem(request, 500, "Usługa nie mogła obsłużyć żądania.")

    def submit(action, response, **parameters):
        try:
            operation = pilot.submit(action, parameters)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        response.headers["Location"] = f"{API}/operations/{operation['id']}"
        return operation

    def media_for(peer):
        media = pilot.get_media(peer)
        if media is None:
            raise HTTPException(410, "Ta sesja audio i wideo jest już zamknięta.")
        return media

    @app.exception_handler(SetupError)
    async def setup_error(request, error):
        return problem(request, 409, str(error), code=error.code)

    if setup is not None:
        def setup_host(host):
            try:
                return verify_host(host)
            except ValueError:
                raise SetupError("invalid_host", "Enter the address of your Loona.") from None

        @router.get("/setup", response_model=SetupInfo, tags=["Setup"])
        def setup_info():
            return setup.info()

        @router.post("/setup/device", tags=["Setup"], responses={409: problem_doc(409)})
        def inspect_device(body: DeviceAddress):
            return {"fingerprint": fingerprint_for(setup_host(body.host))}

        @router.post("/setup/apply", tags=["Setup"], responses={409: problem_doc(409)})
        def configure(body: SetupInput):
            account = body.account
            return setup.apply(
                setup_host(body.host), body.fingerprint, remember=body.remember,
                region=account.region if account else None, email=account.email.strip() if account else None,
                password=account.password.get_secret_value() if account else None,
            )

    @router.get("/status", response_model=Status, tags=["Stan"])
    def get_status():
        """Aktualna sesja, stan napędu oraz ostatni odczyt urządzenia."""
        return pilot.status()

    @router.get("/capabilities", response_model=Capabilities, tags=["Stan"])
    def get_capabilities():
        """Dostępne kierunki, gotowe akcje, warianty pokazu i rodzaje mediów."""
        if status_only:
            return {"movements": [], "actions": [], "shows": [],
                    "media": {"video": False, "listen": False, "talk": False}}
        return {"movements": list(MOVEMENT_COMMANDS),
                "actions": [{"id": "make-a-face", "label": "Zrób minę"},
                            {"id": "shy", "label": "Zawstydzenie"}],
                "shows": [101, 201, 301, 401],
                "media": {"video": True, "listen": True, "talk": True}}

    @router.post("/status/refresh", **COMMAND, tags=["Stan"])
    def refresh_status(response: Response):
        """Poproś o odczyt urządzenia. Rozłączona Loona nie przejdzie w tryb pilota."""
        return submit("read-state", response)

    @router.post("/pilot", **COMMAND, tags=["Pilot"])
    def open_pilot(response: Response):
        """Otwórz sesję i poczekaj na potwierdzenie trybu pilota."""
        return submit("open", response)

    @router.delete("/pilot", **COMMAND, tags=["Pilot"])
    def close_pilot(response: Response):
        """Zleć zamknięcie sesji. Robot może wrócić do autonomii."""
        return submit("close", response)

    @router.post("/movements", **COMMAND, tags=["Pilot"])
    def move(body: Movement, response: Response):
        """Wykonaj krótki ruch w wybranym kierunku z osobnym STOP."""
        return submit(MOVEMENT_COMMANDS[body.direction], response, observed_ready=body.operator_ready)

    @router.post("/actions", **COMMAND, tags=["Pilot"])
    def action(body: Action, response: Response):
        """Zleć wstanie lub wykonanie gotowej akcji."""
        return submit(body.action, response, observed_ready=body.operator_ready)

    @router.post("/shows", **COMMAND, tags=["Pilot"])
    def show(body: Show, response: Response):
        """Uruchom wariant pokazu w osobnej sesji robota."""
        return submit("dance", response, number=body.number, observed_ready=body.operator_ready)

    @router.post("/stop", **COMMAND, tags=["Pilot"])
    def stop(response: Response):
        """Przerwij ruch, akcję lub pokaz w aktualnej sesji."""
        return submit("stop", response)

    @router.get("/operations/{operation_id}", response_model=Operation, tags=["Dziennik"],
                responses={404: problem_doc(404)})
    def get_operation(operation_id: str):
        """Odczytaj status przyjętego polecenia."""
        operation = pilot.operation(operation_id)
        if operation is None:
            raise HTTPException(404, "Polecenie jest nieznane lub wygasło.")
        return operation

    @router.get("/events", response_model=EventPage, tags=["Dziennik"])
    def list_events(after: Annotated[int, Query(ge=0)] = 0,
                    limit: Annotated[int, Query(ge=1, le=150)] = 50):
        """Odczytaj kolejne wpisy dziennika od wskazanego identyfikatora."""
        events = [event for event in pilot.status(touch=False)["events"] if event["id"] > after][:limit]
        return {"events": events, "next_after": events[-1]["id"] if events else after}

    @router.post("/notes", **COMMAND, tags=["Dziennik"])
    def note(body: Note, response: Response):
        """Zapisz obserwację operatora w dzienniku sesji."""
        return submit("note", response, text=body.text)

    @router.post("/media", **COMMAND, tags=["Media"])
    def open_media(response: Response):
        """Rozpocznij negocjację WebRTC w aktywnej sesji pilota."""
        return submit("media-open", response)

    @router.delete("/media/{peer}", **COMMAND, tags=["Media"])
    def close_media(peer: str, response: Response):
        """Zamknij wskazaną sesję audio i wideo."""
        media_for(peer)
        return submit("media-close", response, media_id=peer)

    @router.get("/media/{peer}/status", response_model=MediaStatus, tags=["Media"],
                responses=MEDIA_ERRORS)
    def media_status(peer: str):
        """Odczytaj stan negocjacji i wiek ostatniej klatki."""
        media = media_for(peer)
        return {"id": peer, "phase": media.phase,
                "frame_age_seconds": media.video.status()["frame_age_seconds"]}

    @router.get("/media/{peer}/events", response_model=MediaEvent | None,
                response_model_exclude_none=True, tags=["Media"], responses=MEDIA_ERRORS)
    def media_events(peer: str):
        """Pobierz kolejne zdarzenie sygnalizacji WebRTC."""
        try:
            return media_for(peer).to_browser.get(timeout=1)
        except Empty:
            return None

    @router.post("/media/{peer}/signal", status_code=204, tags=["Media"],
                 responses={**MEDIA_ERRORS, 429: problem_doc(429), 422: problem_doc(422)})
    def media_signal(peer: str, body: BrowserSignal):
        """Podaj ofertę SDP, kandydata ICE lub stan połączenia przeglądarki."""
        try:
            media_for(peer).to_robot.put_nowait(body.model_dump(exclude_unset=True))
        except Full as error:
            raise HTTPException(429, "Kolejka sygnalizacji jest pełna.") from error
        return Response(status_code=204)

    @router.post("/media/{peer}/frame", status_code=204, tags=["Media"],
                 responses={**MEDIA_ERRORS, 413: problem_doc(413), 415: problem_doc(415)},
                 openapi_extra={"requestBody": {"required": True, "content": {
                     "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                 }}})
    async def publish_frame(peer: str, request: Request):
        """Opublikuj klatkę odebraną przez klienta WebRTC."""
        media = media_for(peer)
        if request.headers.get("content-type", "").split(";", 1)[0] != "image/jpeg":
            raise HTTPException(415, "Oczekiwano klatki JPEG.")
        payload = bytearray()
        async for part in request.stream():
            if len(payload) + len(part) > MAX_JPEG_BYTES:
                raise HTTPException(413, "Klatka przekracza 512 KiB.")
            payload.extend(part)
        if not (payload.startswith(b"\xff\xd8") and payload.endswith(b"\xff\xd9")):
            raise HTTPException(400, "Niepoprawna klatka JPEG.")
        if pilot.get_media(peer) is not media:
            raise HTTPException(410, "Sesja mediów zamknęła się podczas wysyłania klatki.")
        media.video.publish(bytes(payload))
        return Response(status_code=204)

    @router.get("/media/{peer}/frame.jpg", response_class=Response, tags=["Media"],
                responses={**FRAME_ERRORS, 200: {"content": {
                    "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                }}})
    def get_frame(peer: str):
        """Zwróć ostatnią świeżą klatkę obrazu."""
        video = media_for(peer).video
        frame, _sequence, _epoch = video.get_frame()
        if frame is None:
            raise HTTPException(503, "Brak świeżej klatki.")
        return Response(frame, media_type="image/jpeg")

    @router.get("/media/{peer}/stream.mjpg", response_class=StreamingResponse, tags=["Media"],
                responses={**FRAME_ERRORS, 200: {"content": {"multipart/x-mixed-replace": {}}}})
    def media_stream(peer: str):
        """Udostępnij świeże klatki jako strumień MJPEG."""
        video = media_for(peer).video
        if not video.status()["ready"]:
            raise HTTPException(503, "Brak świeżej klatki.")
        return StreamingResponse(stream_frames(video),
                                 media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}")

    app.include_router(router)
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

    @app.get("/", include_in_schema=False)
    def panel():
        return FileResponse(ROOT / "web" / "index.html", media_type="text/html")

    @app.get("/panel.css", include_in_schema=False)
    def stylesheet():
        return FileResponse(ROOT / "web" / "panel.css", media_type="text/css")

    @app.get("/panel.js", include_in_schema=False)
    def javascript():
        return FileResponse(ROOT / "web" / "panel.js", media_type="text/javascript")

    @app.get("/i18n.js", include_in_schema=False)
    def translations():
        return FileResponse(ROOT / "web" / "i18n.js", media_type="text/javascript")

    @app.get("/media/", include_in_schema=False)
    def media_page(peer: str):
        media_for(peer)
        return FileResponse(ROOT / "loona_webrtc.html", media_type="text/html")

    @app.get("/docs", include_in_schema=False, response_class=HTMLResponse)
    def reference(lang: Literal["pl", "en"] = "pl"):
        english = lang == "en"
        entries = (
            f"<tr><td><strong>{method.upper()}</strong></td><td><code>{escape(path)}</code></td>"
            f"<td>{escape(operation.get('summary' if english else 'description', ''))}</td></tr>"
            for path, methods in app.openapi()["paths"].items() for method, operation in methods.items()
        )
        return f'<!doctype html><html lang="{lang}">' + """<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Loona API</title>
<style>
body{margin:2rem auto;padding:0 1rem;max-width:70rem;font:1rem/1.5 system-ui;color:#e5eceb;background:#141d20}
a{color:#8ce8ce} table{width:100%;border-collapse:collapse}
td,th{padding:.6rem;text-align:left;border-bottom:1px solid #435157} code{overflow-wrap:anywhere}
</style>
""" + ("""<main><a href="/?lang=en">Loona panel</a><h1>Loona API</h1>
<p><a href="/openapi.json">OpenAPI 3.1 specification in JSON</a>.</p>
<p>HTTP 202 means the command was accepted. The <code>Location</code> header points to its status.</p>
<table><thead><tr><th>Method</th><th>Path</th><th>Operation</th></tr></thead><tbody>
""" if english else """<main><a href="/?lang=pl">Panel Loona</a><h1>Loona API</h1>
<p>Specyfikacja <a href="/openapi.json">OpenAPI 3.1 w JSON</a>.</p>
<p>Odpowiedź 202 oznacza przyjęcie polecenia. Nagłówek <code>Location</code> wskazuje jego stan.</p>
<table><thead><tr><th>Metoda</th><th>Ścieżka</th><th>Operacja</th></tr></thead><tbody>
""") + "".join(entries) + "</tbody></table></main></html>"

    return app


def verify_host(host):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not all(re.fullmatch(r"(?!-)[a-zA-Z0-9-]{1,63}(?<!-)", part)
                                     for part in host.rstrip(".").split(".")):
            raise ValueError("Podaj adres IP lub nazwę własnej Loony w sieci.") from None
    else:
        if address.is_unspecified or address.is_multicast:
            raise ValueError("Podaj adres własnej Loony w sieci.")
    return host


def load_config(path):
    with path.open("rb") as file:
        config = tomllib.load(file)
    host = config.get("host")
    fingerprint = config.get("certificate_sha256")
    if not isinstance(host, str) or not isinstance(fingerprint, str):
        raise ValueError("W konfiguracji podaj host i certificate_sha256.")
    fingerprint = fingerprint.replace(":", "").lower()
    if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise ValueError("Odcisk SHA-256 musi zawierać 64 cyfry szesnastkowe.")
    for key in ("profile", "sdk_dir"):
        if key in config:
            if not isinstance(config[key], str) or not config[key]:
                raise ValueError(f"Wartość {key} musi być ścieżką.")
            config[key] = path.parent / Path(os.path.expandvars(config[key])).expanduser()
    return verify_host(host), fingerprint, config


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Uruchom lokalny panel i API")
    serve.add_argument("--config", type=Path, default=ROOT / "loona.local.toml")
    serve.add_argument("--port", type=int, default=8771)
    serve.add_argument("--open-browser", action="store_true")
    configure = commands.add_parser("setup", help="Configure account and device in the terminal")
    configure.add_argument("--config", type=Path, default=ROOT / "loona.local.toml")
    configure.add_argument("--sdk-dir", type=Path)
    configure.add_argument("--port", type=int, default=8771)
    configure.add_argument("--lang", choices=("pl", "en"), default="pl")
    configure.add_argument("--open-browser", action="store_true")
    fingerprint = commands.add_parser("fingerprint", help="Odczytaj odcisk certyfikatu własnej Loony")
    fingerprint.add_argument("--host", required=True)
    fingerprint.add_argument("--sdk-dir", type=Path)
    login = commands.add_parser("login", help="Zapisz lokalny profil konta")
    login.add_argument("--sdk-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command in ("serve", "setup"):
            if not 1 <= args.port <= 65535:
                parser.error("Port musi należeć do zakresu 1–65535.")
            host, pin, config = load_config(args.config) if args.config.is_file() else (None, None, {})
            sdk_dir = getattr(args, "sdk_dir", None) or config.get("sdk_dir")
        else:
            sdk_dir = args.sdk_dir
        if sdk_dir:
            os.environ["LOONA_SDK_DIR"] = str(sdk_dir.expanduser().resolve())

        if args.command == "login":
            client_sdk().login()
            return 0
        if args.command == "fingerprint":
            print(fingerprint_for(verify_host(args.host)))
            return 0

        status_only = "tls" in config
        if status_only:
            from loona_native_panel import NativePanel
            from loona_status import configured_profile, prepare_connection

            if args.command == "setup":
                raise ValueError("Native status mode uses the saved profile and settings in the config file.")
            tls_values = config["tls"]
            if not isinstance(tls_values, dict) or set(tls_values) != {"ca", "client_cert", "client_key"}:
                raise ValueError("Set ca, client_cert and client_key in the [tls] section.")
            if any(not isinstance(value, str) or not value.strip() for value in tls_values.values()):
                raise ValueError("TLS settings must be local file paths.")
            tls = {key: args.config.parent / Path(os.path.expandvars(value)).expanduser()
                   for key, value in tls_values.items()}
            profile = configured_profile(args.config, config)
            prepare_connection(host, pin, profile, **tls)
            pilot = NativePanel(host, pin, profile, tls)
            setup = None
        else:
            profile = config.get("account")
            try:
                sdk = client_sdk()
                if not valid_profile(profile):
                    profile = load_profile(config.get("profile", sdk.PROFILE))
            except SetupError:
                profile = None
            setup = Setup(args.config, host=host, pin=pin, profile=profile, sdk_dir=sdk_dir)
            pilot = setup
        if args.command == "setup":
            setup_terminal(setup, args.lang)
        url = f"http://127.0.0.1:{args.port}/"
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
            uvicorn.run(create_app(pilot, setup, status_only=status_only), host="127.0.0.1", port=args.port, access_log=False,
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
    pin = fingerprint_for(host)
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
