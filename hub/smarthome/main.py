"""Hub entrypoint: MQTT link + API/dashboard + voice + bridges in one process."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path

import uvicorn

from smarthome.api import create_app
from smarthome.bridges.base import Bridge
from smarthome.config import DEFAULT_CONFIG_DIR, load_devices, load_settings
from smarthome.devices import Registry
from smarthome.history import HistoryRecorder
from smarthome.mqtt import MqttLink
from smarthome.stats import Stats
from smarthome.store import DEFAULT_DB, Store

log = logging.getLogger("smarthome")


async def run(config_dir: Path, voice_enabled: bool) -> None:
    settings = load_settings(config_dir)
    store = Store(os.environ.get("SMARTHOME_DB") or DEFAULT_DB)
    if store.seed_from_yaml(load_devices(config_dir)):
        log.info("first start: imported rooms and devices from %s/devices.yaml", config_dir)
    registry = Registry(store)
    log.info("loaded %d devices on boards %s", len(registry.devices), sorted(registry.nodes))
    history = HistoryRecorder(registry, store)
    history.start()
    stats = Stats(registry, store)

    mqtt = MqttLink(settings.mqtt, registry)

    bridges: list[Bridge] = []
    if settings.bridges.google_home.enabled:
        from smarthome.bridges.google_home import GoogleHomeBridge
        bridges.append(GoogleHomeBridge(registry, settings.bridges.google_home))
    if settings.bridges.alexa_hue.enabled:
        from smarthome.bridges.alexa_hue import AlexaHueBridge
        bridges.append(AlexaHueBridge(registry, settings.bridges.alexa_hue))
    for b in bridges:
        registry.subscribe(b.on_state_change)

    voice = None
    if voice_enabled and settings.voice.enabled:
        try:
            from smarthome.voice.pipeline import VoiceAssistant
            voice = VoiceAssistant(settings.voice, registry, asyncio.get_running_loop())
        except ImportError as e:
            log.error("voice disabled: missing package (%s). pip install -r requirements-voice.txt", e)
        except OSError as e:  # e.g. "PortAudio library not found"
            log.error("voice disabled: %s. Install it with: sudo apt install libportaudio2", e)

    app = create_app(registry, bridges, mqtt=mqtt, voice=voice, store=store, stats=stats)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.api.host, port=settings.api.port,
                                           log_level="info", access_log=False))

    mqtt_task = asyncio.create_task(mqtt.run(), name="mqtt")
    started: list[Bridge] = []
    for b in bridges:
        try:
            await b.start()
            started.append(b)
        except Exception:
            log.exception("bridge %s failed to start", b.name)
    if voice:
        voice.start()
    log.info("dashboard: http://%s:%s", "localhost" if settings.api.host == "0.0.0.0" else settings.api.host,
             settings.api.port)
    try:
        await server.serve()
    finally:
        if voice:
            voice.stop()
        for b in started:
            await b.stop()
        mqtt_task.cancel()
        history.stop()


def cli() -> None:
    p = argparse.ArgumentParser(prog="smarthome", description="DIY smart home hub")
    p.add_argument("--config", type=Path, default=Path(os.environ.get("SMARTHOME_CONFIG", DEFAULT_CONFIG_DIR)),
                   help="folder with settings.yaml and devices.yaml")
    p.add_argument("--no-voice", action="store_true", help="run without the microphone pipeline")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(run(args.config, voice_enabled=not args.no_voice))
    except KeyboardInterrupt:
        pass
