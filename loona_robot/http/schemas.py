"""Request and response models shared by the standalone and Venom routers."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


Direction = Literal["forward", "backward", "left", "right"]
PoseAxis = Literal["head", "left-ear", "right-ear"]
ShowNumber = Literal[101, 201, 301, 401]
Phase = Literal["idle", "reading", "connecting", "active", "dance-starting", "dancing"]
MediaPhase = Literal["connecting", "accepted", "connected"]
OperationState = Literal["queued", "sent", "confirmed", "completed", "cancelled", "failed"]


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
    movement_token: Annotated[str, Field(min_length=36, max_length=36)]
    direction: Direction


class Action(OperatorCommand):
    action: Literal["stand", "make-a-face", "shy", "raise-head", "lower-head"]


class Brightness(Input):
    level: int


class PrivacySetting(Input):
    key: Literal["camera", "microphone", "voice_interaction", "ai_draw"]
    enabled: bool


class RechargeSettings(Input):
    settings: dict[str, bool | int]


class BlocklyEarLights(Input):
    enabled: bool


class Pose(OperatorCommand):
    axis: PoseAxis
    position: int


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
    brightness: int | None = None
    mode: int | None
    posture: int | None
    time: datetime
    age_seconds: float
    battery_age_seconds: float | None = Field(default=None, ge=0)
    settings: dict[str, bool | int | str] | None = None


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


class ChargeCycleStatus(BaseModel):
    id: str
    phase: Literal["releasing", "waiting_for_dock", "charging", "recovering", "completed", "cancelled", "failed"]
    target_battery: int
    battery: int | None
    mode: int | None
    detail: str
    session_operation: str | None
    previous_session_operation: str | None = None


class Status(BaseModel):
    charge_cycle: ChargeCycleStatus | None = None
    movement_token: str | None = None
    phase: Phase
    mode: int | None
    posture: int | None
    busy: bool
    readings: Readings | None
    media: MediaStatus | None
    media_stopping: bool = False
    events: list[Event]
    drive_state: Literal["unknown", "moving", "stop_sent"]
    pose: dict[PoseAxis, int] | None = None


class Preset(BaseModel):
    id: Literal["make-a-face", "shy", "raise-head", "lower-head"]
    label: str


class MediaCapabilities(BaseModel):
    video: bool
    listen: bool
    talk: bool


class PoseRange(BaseModel):
    min: int
    max: int
    home: int


class BrightnessRange(BaseModel):
    min: int
    max: int


class Capabilities(BaseModel):
    movements: list[Direction]
    actions: list[Preset]
    pose: dict[PoseAxis, PoseRange]
    brightness: BrightnessRange
    shows: list[ShowNumber]
    blockly_display: bool = False
    privacy_switches: list[str] = Field(default_factory=list)
    charging_cycle: bool = True
    recharge_settings: list[str] = Field(default_factory=list)
    recharge_limits: dict[str, BrightnessRange] = Field(default_factory=dict)
    media: MediaCapabilities


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str


class Configuration(BaseModel):
    configured: bool


class PilotHeartbeat(Input):
    operation_id: Annotated[str, Field(min_length=1, max_length=64)]
