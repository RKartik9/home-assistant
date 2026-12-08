import pytest

from smarthome.intent import normalize, parse


def ids(result):
    return [(c.action, sorted(c.device_ids)) for c in result.commands]


@pytest.mark.parametrize("text, expected", [
    # English
    ("Turn off the bedroom fan", [("off", ["bedroom_fan"])]),
    ("turn on hall light", [("on", ["hall_light"])]),
    ("Switch on the TV.", [("on", ["tv_socket"])]),
    ("switch the kitchen light off", [("off", ["kitchen_light"])]),
    ("turn off all lights", [("off", ["bedroom_light", "bedside_lamp", "hall_light", "kitchen_light"])]),
    ("turn off everything", [("off", ["bedroom_fan", "bedroom_light", "bedside_lamp", "hall_fan", "hall_light",
                                      "kitchen_fan", "kitchen_light", "tv_socket"])]),
    ("turn off the bedroom", [("off", ["bedroom_fan", "bedroom_light", "bedside_lamp"])]),
    ("toggle the night lamp", [("toggle", ["bedside_lamp"])]),
    ("is the kitchen light on?", [("query", ["kitchen_light"])]),
    ("turn on the tube light", [("on", ["hall_light"])]),
    ("start the exhaust", [("on", ["kitchen_fan"])]),
    # Hinglish (romanized)
    ("bedroom ka pankha band karo", [("off", ["bedroom_fan"])]),
    ("hall ki light on kar do", [("on", ["hall_light"])]),
    ("kitchen ki batti jala do", [("on", ["kitchen_light"])]),
    ("sab lights band kar do", [("off", ["bedroom_light", "bedside_lamp", "hall_light", "kitchen_light"])]),
    ("hall ka fan chalu karo", [("on", ["hall_fan"])]),
    ("kya bedroom ka fan chalu hai", [("query", ["bedroom_fan"])]),
    # Devanagari (what Whisper may output for Hindi speech)
    ("बेडरूम का पंखा बंद करो", [("off", ["bedroom_fan"])]),
    ("हॉल की लाइट चालू करो।", [("on", ["hall_light"])]),
    ("सब लाइट बंद करो", [("off", ["bedroom_light", "bedside_lamp", "hall_light", "kitchen_light"])]),
    # Multiple clauses; room carries over to the second clause
    ("turn on the hall light and the fan", [("on", ["hall_light"]), ("on", ["hall_fan"])]),
    ("bedroom light on aur kitchen light off", [("on", ["bedroom_light"]), ("off", ["kitchen_light"])]),
    # Speech-to-text typos
    ("turn off the bedrom fan", [("off", ["bedroom_fan"])]),
    ("turn on kichen light", [("on", ["kitchen_light"])]),
])
def test_parse(registry, text, expected):
    result = parse(text, registry)
    assert result.ok, result.error
    assert ids(result) == [(a, sorted(d)) for a, d in expected]


@pytest.mark.parametrize("text, error_fragment", [
    ("turn on the fan", "Which one?"),
    ("bedroom light", "on or off"),
    ("what's the weather", "didn't understand"),
    ("", "didn't hear"),
])
def test_parse_errors(registry, text, error_fragment):
    result = parse(text, registry)
    assert not result.ok
    assert error_fragment in result.error


def test_normalize_devanagari_and_phrases():
    assert normalize("पंखा बंद करो") == "pankha band karo"
    assert normalize("Please TURN OFF the Tube-Light!") == "please off the tubelight"
