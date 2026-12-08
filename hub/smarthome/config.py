"""Load config/settings.yaml and config/devices.yaml into typed models."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_DIR = PROJECT_ROOT / "config"


class MqttSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = 1883
    username: Optional[str] = None
    password: Optional[str] = None
    base_topic: str = "home"


class ApiSettings(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8123


class TtsSettings(BaseModel):
    enabled: bool = True
    voice_model: str = "models/piper/en_US-lessac-medium.onnx"
    voice_model_hi: Optional[str] = "models/piper/hi_IN-pratham-medium.onnx"  # Hindi replies; null = English only


class VoiceSettings(BaseModel):
    enabled: bool = True
    input_device: Optional[str | int] = None
    wake_word: str = "hey buddy"
    wake_threshold: float = 0.5
    stt_model: str = "small"
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"
    language: Optional[str] = None
    max_command_seconds: float = 8.0
    end_silence_ms: int = 700
    tts: TtsSettings = TtsSettings()
    beep: bool = True
    wake_reply: bool = True              # say "Yes?" / "हाँ जी?" after the wake word (instead of the beep)
    wake_reply_en: str = "Yes?"
    wake_reply_hi: str = "हाँ जी?"
    default_reply_language: Literal["en", "hi"] = "hi"


class AlexaHueSettings(BaseModel):
    enabled: bool = False
    port: int = 80
    advertise_ip: Optional[str] = None


class GoogleHomeSettings(BaseModel):
    enabled: bool = False
    project_id: str = ""
    client_id: str = "smarthome-google"
    client_secret: str = ""
    link_pin: str = ""


class BridgeSettings(BaseModel):
    alexa_hue: AlexaHueSettings = AlexaHueSettings()
    google_home: GoogleHomeSettings = GoogleHomeSettings()


class Settings(BaseModel):
    mqtt: MqttSettings = MqttSettings()
    api: ApiSettings = ApiSettings()
    voice: VoiceSettings = VoiceSettings()
    bridges: BridgeSettings = BridgeSettings()


DeviceType = Literal["light", "fan", "switch"]


class RoomConfig(BaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)


class DeviceConfig(BaseModel):
    id: str
    name: str
    type: DeviceType
    room: Optional[str] = None
    node: str
    channel: int = Field(ge=1, le=64)
    aliases: list[str] = Field(default_factory=list)
    watts: Optional[float] = Field(default=None, ge=0)

    @field_validator("id")
    @classmethod
    def _id_slug(cls, v: str) -> str:
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"device id '{v}' must contain only letters, digits, '_' or '-'")
        return v


class DevicesFile(BaseModel):
    rooms: dict[str, RoomConfig] = Field(default_factory=dict)
    devices: list[DeviceConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "DevicesFile":
        seen_ids, seen_ch = set(), set()
        for d in self.devices:
            if d.id in seen_ids:
                raise ValueError(f"duplicate device id '{d.id}'")
            if (d.node, d.channel) in seen_ch:
                raise ValueError(f"{d.node} channel {d.channel} is used by two devices")
            if d.room and d.room not in self.rooms:
                # Auto-create rooms that are referenced but not declared.
                self.rooms[d.room] = RoomConfig(name=d.room.replace("_", " ").title())
            seen_ids.add(d.id)
            seen_ch.add((d.node, d.channel))
        return self


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_settings(config_dir: Path = DEFAULT_CONFIG_DIR) -> Settings:
    # secrets.yaml (git-ignored) has the same shape as settings.yaml and overrides it, e.g.
    #   mqtt: {password: "..."}
    data = _merge(_read_yaml(config_dir / "settings.yaml"), _read_yaml(config_dir / "secrets.yaml"))
    settings = Settings.model_validate(data)
    env = os.environ
    if env.get("SMARTHOME_MQTT_PASSWORD"):
        settings.mqtt.password = env["SMARTHOME_MQTT_PASSWORD"]
    if env.get("SMARTHOME_GOOGLE_CLIENT_SECRET"):
        settings.bridges.google_home.client_secret = env["SMARTHOME_GOOGLE_CLIENT_SECRET"]
    if env.get("SMARTHOME_GOOGLE_LINK_PIN"):
        settings.bridges.google_home.link_pin = env["SMARTHOME_GOOGLE_LINK_PIN"]
    return settings


def load_devices(config_dir: Path = DEFAULT_CONFIG_DIR) -> DevicesFile:
    return DevicesFile.model_validate(_read_yaml(config_dir / "devices.yaml"))


def resolve_path(p: str) -> Path:
    """Paths in settings are relative to the project root."""
    path = Path(p).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path
