"""Robustness: many ways of saying the same thing, follow-ups, and replies in the speaker's language."""
import asyncio

import pytest

from smarthome.assistant import handle_text
from smarthome.intent import Context, is_hindi, parse, transliterate
from smarthome.voice.wakeword import phrase_variants

LIGHTS = ["bedroom_light", "bedside_lamp", "hall_light", "kitchen_light"]


def ids(result):
    return [(c.action, sorted(c.device_ids)) for c in result.commands]


@pytest.mark.parametrize("text, expected", [
    # different verbs / synonyms
    ("bedroom ka light on kardo", [("on", ["bedroom_light"])]),
    ("Bedroom ka Light, Off kar to.", [("off", ["bedroom_light"])]),
    ("bedroom ki light bandkardo", [("off", ["bedroom_light"])]),
    ("bedroom ki light ondo", None),  # nonsense verb -> no action; must not crash
    ("hall ka pankha shuru karo", [("on", ["hall_fan"])]),
    ("kitchen ki light kholo", [("on", ["kitchen_light"])]),
    ("hall ki batti bujhado", [("off", ["hall_light"])]),
    ("please switch on the hall fan", [("on", ["hall_fan"])]),
    ("can you turn the bedroom fan off please", [("off", ["bedroom_fan"])]),
    ("kya aap hall ki light on kar sakte ho", [("on", ["hall_light"])]),
    ("hey buddy turn on the kitchen light", [("on", ["kitchen_light"])]),
    # speech-to-text slips
    ("turn of the bedroom light", [("off", ["bedroom_light"])]),
    ("bedroom light of kar do", [("off", ["bedroom_light"])]),
    ("turn on the bad room light", [("on", ["bedroom_light"])]),
    ("turn on the bed room fan", [("on", ["bedroom_fan"])]),
    ("turn on the kichan light", [("on", ["kitchen_light"])]),
    ("bedroom ka panka band karo", [("off", ["bedroom_fan"])]),
    ("hall ki lite on karo", [("on", ["hall_light"])]),
    # room synonyms
    ("living room ki light on karo", [("on", ["hall_light"])]),
    ("drawing room ka fan band karo", [("off", ["hall_fan"])]),
    # all / everything
    ("ghar ki saari lights band kar do", [("off", LIGHTS)]),
    ("sab kuch band karo", [("off", ["bedroom_fan", "bedroom_light", "bedside_lamp", "hall_fan", "hall_light",
                                     "kitchen_fan", "kitchen_light", "tv_socket"])]),
    # Devanagari, including words not in the dictionary (transliterated + fuzzy)
    ("बेडरूम की लाइट ऑन करो", [("on", ["bedroom_light"])]),
    ("किचन का एग्ज़ॉस्ट चालू करो", [("on", ["kitchen_fan"])]),
    ("हॉल का पंखा शुरू करो", [("on", ["hall_fan"])]),
])
def test_many_phrasings(registry, text, expected):
    r = parse(text, registry)
    if expected is None:
        return
    assert r.ok, (text, r.error, r.normalized)
    assert ids(r) == [(a, sorted(d)) for a, d in expected]


def test_followup_pronoun(registry):
    ctx = Context()
    first = parse("bedroom ka fan on karo", registry, ctx)
    ctx.update(first)
    second = parse("isko band karo", registry, ctx)
    assert ids(second) == [("off", ["bedroom_fan"])]
    third = parse("turn it on", registry, ctx)
    assert ids(third) == [("on", ["bedroom_fan"])]


def test_followup_answer_to_question(registry):
    ctx = Context()
    q = parse("bedroom light", registry, ctx)
    assert not q.ok and "on or off" in q.error and q.pending_ids == ["bedroom_light"]
    ctx.update(q)
    assert ids(parse("on", registry, ctx)) == [("on", ["bedroom_light"])]


def test_followup_ignored_without_context(registry):
    assert not parse("isko band karo", registry).ok
    assert not parse("off", registry, Context()).ok


def test_query_vs_polite_request(registry):
    assert ids(parse("kya hall ki light chalu hai", registry)) == [("query", ["hall_light"])]
    assert ids(parse("kya hall ki light chalu kar doge please", registry)) == [("on", ["hall_light"])]


def test_unrelated_speech_is_rejected(registry):
    for text in ["what's the weather", "hello how are you", "play some music", "Thank you."]:
        assert not parse(text, registry).ok, text


def test_language_detection():
    assert is_hindi("bedroom ka light on kardo")
    assert is_hindi("बत्ती जलाओ")
    assert not is_hindi("turn on the bedroom light")
    assert transliterate("बेडरूम").startswith("bed")


def test_hindi_reply(registry, sender):
    r = asyncio.run(handle_text("hall ka pankha band karo", registry, ctx=None))
    assert r.lang == "hi" and "Hall Fan" in r.text and ("बंद" in r.text or "ऑफ़" in r.text)
    r = asyncio.run(handle_text("turn on the hall fan", registry, ctx=None))
    assert r.lang == "en" and "Hall Fan" in r.text
    r = asyncio.run(handle_text("bedroom light", registry, ctx=None))
    assert r.text.endswith("चालू करूँ या बंद?") is False  # English input -> English question
    r = asyncio.run(handle_text("bedroom ki light", registry, ctx=None))
    assert "चालू करूँ या बंद" in r.text


def test_wake_phrase_variants():
    assert phrase_variants("hey buddy")[:2] == ["hey buddy", "hi buddy"]
    assert phrase_variants("Hey_Buddy")[0] == "hey buddy"
    assert phrase_variants("computer") == ["computer"]


def test_hindi_speech_spelling():
    from smarthome.voice.tts import hindi_speech
    assert hindi_speech("जी, Bedroom Light बंद कर दिया।") == "जी, बेड रूम लाइट बंद कर दिया।"
    assert hindi_speech("Hall Fan और TV Socket") == "हाल फैन और टीवी सोकेट"
    assert hindi_speech("Zebra Lamp") == "Zebra लैंप"  # unknown words are left alone
