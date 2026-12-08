"""Execute a parsed sentence against the registry and build a short, friendly reply.

Shared by the voice pipeline and the /api/command endpoint. Hindi/Hinglish commands get Hindi replies.
"""
from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Optional

from smarthome.devices import DeviceError, Registry
from smarthome.intent import Context, is_hindi, parse

# One conversation per hub is enough for a home: follow-ups ("isko band karo") use this.
CONTEXT = Context()

REPLIES = {
    "en": {
        "on": ["{n} on.", "Done, {n} on.", "Okay, {n} is on."],
        "off": ["{n} off.", "Done, {n} off.", "Okay, {n} is off."],
        "is_on": "{n} is on", "is_off": "{n} is off", "unknown": "not sure about {n}",
        "offline": "{n} {verb} offline", "and": " and ", "huh": "Sorry, I didn't get that.",
    },
    "hi": {
        # Phrasings the offline Hindi voice pronounces clearly (it struggles with "ऑफ़" and "हो गया!")
        "on": ["{n} चालू कर दिया।", "जी, {n} चालू कर दिया।", "लीजिए, {n} चालू।"],
        "off": ["{n} बंद कर दिया।", "जी, {n} बंद कर दिया।", "लीजिए, {n} बंद।"],
        "is_on": "{n} चालू है", "is_off": "{n} बंद है", "unknown": "{n} का पता नहीं",
        "offline": "{n} अभी ऑफ़लाइन है", "and": " और ", "huh": "समझ नहीं आया, फिर से बोलिए।",
    },
}


@dataclass
class Reply:
    text: str
    ok: bool
    heard: str
    actions: list[dict] = field(default_factory=list)
    lang: str = "en"

    def to_dict(self) -> dict:
        return {"reply": self.text, "ok": self.ok, "heard": self.heard, "actions": self.actions, "lang": self.lang}


def _join(names: list[str], lang: str) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + REPLIES[lang]["and"] + names[-1]


def reply_language(text: str, stt_lang: Optional[str] = None) -> str:
    return "hi" if stt_lang == "hi" or is_hindi(text) else "en"


async def handle_text(text: str, registry: Registry, source: str = "text", stt_lang: Optional[str] = None,
                      ctx: Optional[Context] = CONTEXT) -> Reply:
    lang = reply_language(text, stt_lang)
    R = REPLIES[lang]
    result = parse(text, registry, ctx)
    if ctx is not None:
        ctx.update(result)
    if not result.ok:
        msg = (result.error_hi if lang == "hi" else result.error) or R["huh"]
        return Reply(text=msg, ok=False, heard=text, lang=lang)

    done: dict[str, list[str]] = {"on": [], "off": []}
    status: list[str] = []
    failed: list[str] = []
    actions: list[dict] = []

    for cmd in result.commands:
        devices = [registry.get(i) for i in cmd.device_ids]
        if cmd.action == "query":
            for d in devices:
                key = "unknown" if d.on is None else ("is_on" if d.on else "is_off")
                line = R[key].format(n=d.name)
                if not d.available:
                    line += " (offline)" if lang == "en" else " (ऑफ़लाइन)"
                status.append(line)
            continue

        async def run(dev_id: str, action: str):
            return await registry.command(dev_id, action, source)  # type: ignore[arg-type]

        outcomes = await asyncio.gather(*(run(d.id, cmd.action) for d in devices), return_exceptions=True)
        for d, outcome in zip(devices, outcomes):
            if isinstance(outcome, DeviceError):
                failed.append(d.name)
            elif isinstance(outcome, BaseException):
                raise outcome
            else:
                state = "on" if outcome else "off"
                done[state].append(d.name)
                actions.append({"device": d.id, "state": state})

    parts = []
    for state in ("on", "off"):
        if done[state]:
            parts.append(random.choice(R[state]).format(n=_join(done[state], lang)).rstrip(".।"))
    if status:
        parts.append(", ".join(status))
    if failed:
        parts.append(R["offline"].format(n=_join(failed, lang), verb="is" if len(failed) == 1 else "are"))
    end = "।" if lang == "hi" else "."
    text_reply = ". ".join(p[0].upper() + p[1:] for p in parts if p) + end
    if text_reply.endswith("!" + end):
        text_reply = text_reply[:-1]
    return Reply(text=text_reply, ok=not failed, heard=text, actions=actions, lang=lang)
