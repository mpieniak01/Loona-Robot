"""Loona API routes reusable by standalone and hosted installations."""

from http import HTTPStatus
from queue import Empty, Full
import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from loona_robot.blockly import DISPLAY_TYPES, MAX_DISPLAY_BYTES, InvalidDisplayMedia
from loona_robot.controller import BRIGHTNESS_MAX, BRIGHTNESS_MIN, HEAD_ACTIONS, POSE_AXES, PRESET_ACTIONS
from loona_robot.setup import SetupError, verify_host
from loona_robot.transport import PILOT_POSE
from loona_robot.settings import PRIVACY_SWITCHES, RECHARGE_KEYS, RECHARGE_LIMITS
from .schemas import (
    Action, BlocklyEarLights, Brightness, BrowserSignal, Capabilities, Configuration, DeviceAddress, EventPage,
    MediaEvent, MediaStatus,
    Movement, Note, Operation, OperatorCommand, PilotHeartbeat, Pose, PrivacySetting, Problem, RechargeSettings, SetupInfo, SetupInput, Show, Status,
)

API = "/api/v1"
MAX_JPEG_BYTES = 512 * 1024
BOUNDARY = "loona-frame"
MOVEMENT_COMMANDS = {
    "forward": "forward-stop", "backward": "backward-stop",
    "left": "opposite-turn-stop", "right": "turn-stop",
}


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
        "application/problem+json": {"schema": Problem.model_json_schema()},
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


def validate_mutation_origin(request):
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}".lower()
    if (origin is not None and origin.lower() != expected
            or request.headers.get("sec-fetch-site", "").lower() == "cross-site"):
        return problem(request, 403, "Polecenie musi pochodzić z tej samej aplikacji.")
    return None


def validate_api_post(request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    length = request.headers.get("content-length")
    if request.url.path.endswith("/blockly/display"):
        if content_type not in DISPLAY_TYPES:
            return problem(request, 415, "Wyślij plik JPG lub MP4.")
        if length and length.isdecimal() and int(length) > MAX_DISPLAY_BYTES:
            return problem(request, 413, "Plik przekracza 8 MiB.")
        return None
    if content_type == "application/json" and length and length.isdecimal() and int(length) > 65536:
        return problem(request, 413, "Treść JSON przekracza 64 KiB.")
    if content_type not in ("application/json", "image/jpeg") and (
            length not in (None, "0") or "transfer-encoding" in request.headers):
        return problem(request, 415, "Użyj JSON lub właściwego typu klatki JPEG.")
    return None


class LoonaRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def route(request):
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                denied = validate_mutation_origin(request)
                if denied is not None:
                    return denied
            if request.method == "POST":
                denied = validate_api_post(request)
                if denied is not None:
                    return denied
            try:
                return await handle(request)
            except SetupError as error:
                return problem(request, 409, str(error), code=error.code)
            except RequestValidationError as error:
                return invalid_request(request, error)
            except StarletteHTTPException as error:
                return problem(request, error.status_code, str(error.detail), error.headers)

        return route


def invalid_request(request, error):
    fields = [".".join(str(part) for part in item["loc"][1:]) or str(item["loc"][0])
              for item in error.errors()]
    return problem(request, 422, "Sprawdź pola: " + ", ".join(dict.fromkeys(fields)) + ".")


def create_router(controller, *, prefix=API, setup_enabled=True, passive_status=False):
    setup = controller if setup_enabled else None
    return _create_router(controller, setup, prefix=prefix, passive_status=passive_status)


def _create_router(pilot, setup, *, prefix=API, passive_status=False):
    router = APIRouter(prefix=prefix, route_class=LoonaRoute, responses={
        400: problem_doc(400), 403: problem_doc(403), 422: problem_doc(422), 500: problem_doc(500),
    })

    def submit(action, response, **parameters):
        try:
            operation = pilot.submit(action, parameters)
        except InvalidDisplayMedia as error:
            raise HTTPException(422, str(error)) from error
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        response.headers["Location"] = f"{prefix}/operations/{operation['id']}"
        return operation

    def media_for(peer):
        media = pilot.get_media(peer)
        if media is None:
            raise HTTPException(410, "Ta sesja audio i wideo jest już zamknięta.")
        return media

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
            return {"fingerprint": setup.fingerprint(setup_host(body.host))}

        @router.post("/setup/apply", tags=["Setup"], responses={409: problem_doc(409)})
        def configure(body: SetupInput):
            account = body.account
            return setup.apply(
                setup_host(body.host), body.fingerprint, remember=body.remember,
                region=account.region if account else None, email=account.email.strip() if account else None,
                password=account.password.get_secret_value() if account else None,
            )

    if setup is None:
        @router.get("/configuration", response_model=Configuration, tags=["Stan"])
        def configuration():
            return {"configured": pilot.info()["configured"]}

    if passive_status:
        @router.post("/pilot/heartbeat", status_code=204, tags=["Pilot"], responses={409: problem_doc(409)})
        def heartbeat(body: PilotHeartbeat):
            """Podtrzymaj sesję identyfikatorem operacji, która ją otworzyła."""
            if not pilot.refresh_session(body.operation_id):
                raise HTTPException(409, "Sesja pilota została zakończona.")
            return Response(status_code=204)

    @router.get("/status", response_model=Status, tags=["Stan"])
    def get_status(response: Response):
        """Aktualna sesja, stan napędu oraz ostatni odczyt urządzenia."""
        response.headers["Cache-Control"] = "no-store"
        return pilot.status(touch=not passive_status)

    @router.get("/capabilities", response_model=Capabilities, tags=["Stan"])
    def get_capabilities():
        """Dostępne kierunki, akcje, warianty pokazu i rodzaje mediów."""
        return {"movements": list(MOVEMENT_COMMANDS),
                "actions": [{"id": name, "label": spec[1]}
                            for name, spec in (PRESET_ACTIONS | HEAD_ACTIONS).items()],
                "pose": {axis: {"min": minimum, "max": maximum, "home": PILOT_POSE[fields[0]]}
                         for axis, (fields, minimum, maximum, _) in POSE_AXES.items()},
                "brightness": {"min": BRIGHTNESS_MIN, "max": BRIGHTNESS_MAX},
                "shows": [101, 201, 301, 401],
                "blockly_display": True,
                "privacy_switches": list(PRIVACY_SWITCHES),
                "recharge_settings": list(RECHARGE_KEYS),
                "recharge_limits": {key: {"min": low, "max": high} for key, (low, high) in RECHARGE_LIMITS.items()},
                "media": {"video": True, "listen": True, "talk": True}}

    @router.post("/charging/start", **COMMAND, tags=["Pilot"])
    def start_charging(body: OperatorCommand, response: Response):
        return submit("charge-start", response, observed_ready=body.operator_ready)

    @router.post("/charging/cancel", **COMMAND, tags=["Pilot"])
    def cancel_charging(response: Response):
        return submit("charge-cancel", response)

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
        return submit(MOVEMENT_COMMANDS[body.direction], response, observed_ready=body.operator_ready,
                      movement_token=body.movement_token)

    @router.post("/actions", **COMMAND, tags=["Pilot"])
    def action(body: Action, response: Response):
        """Zleć wstanie, ruch głowy lub wykonanie gotowej akcji."""
        return submit(body.action, response, observed_ready=body.operator_ready)

    @router.post("/brightness", **COMMAND, tags=["Pilot"])
    def brightness(body: Brightness, response: Response):
        """Ustaw jasność ekranu i sprawdź wartość odczytaną z Loony."""
        return submit("brightness", response, level=body.level)

    @router.post("/settings/privacy", **COMMAND, tags=["Pilot"])
    def privacy(body: PrivacySetting, response: Response):
        """Ustaw przełącznik prywatności i potwierdź przez odczyt systemowy."""
        return submit("privacy", response, key=body.key, enabled=body.enabled)

    @router.post("/settings/recharge", **COMMAND, tags=["Pilot"])
    def recharge(body: RechargeSettings, response: Response):
        return submit("recharge", response, settings=body.settings)

    @router.post("/blockly/ear-lights", **COMMAND, tags=["Pilot"])
    def blockly_ear_lights(body: BlocklyEarLights, response: Response):
        """Uruchom program Blockly ustawiający światła obu uszu."""
        return submit("blockly-ear-lights", response, enabled=body.enabled)

    @router.post("/blockly/display", **COMMAND, tags=["Pilot"], openapi_extra={"requestBody": {
        "required": True, "content": {
            kind: {"schema": {"type": "string", "format": "binary"}} for kind in DISPLAY_TYPES
        },
    }})
    async def blockly_display(request: Request, response: Response):
        """Wyświetl własny JPEG lub krótki klip MP4 (do 8 MiB)."""
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > MAX_DISPLAY_BYTES:
                raise HTTPException(413, "Plik przekracza 8 MiB.")
            data.extend(part)
        if not data:
            raise HTTPException(422, "Wybierz niepusty plik JPG lub MP4.")
        content_type = request.headers["content-type"].split(";", 1)[0].lower()
        return submit("blockly-display", response, content_type=content_type, data=bytes(data))

    @router.post("/pose", **COMMAND, tags=["Pilot"])
    def pose(body: Pose, response: Response):
        """Ustaw głowę lub jedno ucho, wysyłając ramkę z zerową prędkością kół."""
        return submit("pose", response, axis=body.axis, position=body.position,
                      observed_ready=body.operator_ready)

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

    return router
