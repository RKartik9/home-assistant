"""Turn a sentence (English, Hinglish or Devanagari Hindi) into device actions.

Examples that work:
  "turn off the bedroom fan"         "bedroom ka pankha band karo"
  "hall ki light on kar do"          "सब लाइट बंद करो"
  "switch off all lights"            "is the kitchen light on?"
  "turn on the fan and the light in the hall"
  "isko band karo" / "turn it off"   (follow-up: uses the device(s) from the last command)
  "on" / "band"                      (answer to "Should I turn X on or off?")

It is deliberately forgiving: speech-to-text misspellings, fused words ("bandkardo"), "of" for
"off", unknown Devanagari words (transliterated, then fuzzy-matched) and lots of synonyms.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Optional

from rapidfuzz import fuzz, process

from smarthome.devices import Device, Registry

# --- Devanagari -> romanized words (applied word by word) -------------------
DEVANAGARI = {
    "बंद": "band", "बन्द": "band", "चालू": "chalu", "चालु": "chalu", "शुरू": "shuru", "शुरु": "shuru",
    "ऑन": "on", "आन": "on", "ओन": "on", "ऑफ": "off", "ऑफ़": "off", "आफ": "off", "ओफ": "off",
    "पंखा": "pankha", "पंखे": "pankhe", "पंखें": "pankhe", "पँखा": "pankha", "फैन": "fan", "फ़ैन": "fan",
    "लाइट": "light", "लाईट": "light", "लाइटें": "lights", "लाइट्स": "lights", "बत्ती": "batti",
    "बत्तियां": "battiyan", "बत्तियाँ": "battiyan", "बल्ब": "bulb", "ट्यूबलाइट": "tubelight", "रोशनी": "roshni",
    "लैंप": "lamp", "सॉकेट": "socket", "प्लग": "plug", "स्विच": "switch", "टीवी": "tv",
    "एग्जॉस्ट": "exhaust", "एग्जास्ट": "exhaust", "एग्ज़ॉस्ट": "exhaust",
    "सब": "sab", "सभी": "sabhi", "सारी": "saari", "सारे": "saare", "सारा": "saara", "दोनों": "dono",
    "करो": "karo", "कर": "kar", "करें": "karo", "कीजिए": "karo", "कीजिये": "karo", "दो": "do", "दें": "do",
    "दीजिए": "do", "दीजिये": "do", "देना": "dena", "दे": "de",
    "की": "ki", "का": "ka", "के": "ke", "में": "mein", "वाली": "wali", "वाला": "wala", "और": "aur", "भी": "bhi",
    "क्या": "kya", "है": "hai", "हैं": "hai", "जला": "jala", "जलाओ": "jalao", "जलादो": "jalao",
    "बुझा": "bujha", "बुझाओ": "bujhao", "चला": "chala", "चलाओ": "chalao", "स्टार्ट": "start", "स्टॉप": "stop",
    "खोल": "khol", "खोलो": "kholo", "लगा": "laga", "लगाओ": "lagao", "हटाओ": "hatao", "उल्टा": "ulta",
    "बेडरूम": "bedroom", "किचन": "kitchen", "रसोई": "rasoi", "हॉल": "hall", "हाल": "hall",
    "रूम": "room", "कमरा": "room", "कमरे": "room", "बेड": "bed", "लिविंग": "living", "ड्राइंग": "drawing",
    "घर": "ghar", "टर्न": "turn", "प्लीज़": "please", "प्लीज": "please", "ज़रा": "zara", "जरा": "zara",
    "इसे": "ise", "इसको": "isko", "उसे": "use", "उसको": "usko", "इन्हें": "inhe", "उन्हें": "unhe",
    "इनको": "inko", "उनको": "unko", "वो": "wo", "ये": "ye", "यह": "ye", "वह": "wo",
    "नहीं": "nahi", "ना": "na", "जी": "ji", "भाई": "bhai", "यार": "yaar",
}

ON_WORDS = {
    "on", "onn", "chalu", "chaalu", "chaloo", "chalao", "chala", "chalaa", "jala", "jalao", "jalaa", "jalado",
    "start", "enable", "activate", "shuru", "khol", "kholo", "open", "laga", "lagao", "lagado",
}
OFF_WORDS = {
    "off", "band", "bandh", "bund", "bujha", "bujhao", "bujhaa", "bujhado", "stop", "disable", "deactivate",
    "shut", "close", "hatao", "kill", "cut",
}
TOGGLE_WORDS = {"toggle", "flip", "ulta", "palat"}
QUERY_WORDS = {"kya", "status", "check", "whether"}
QUERY_LEADERS = {"is", "are", "what", "what's", "whats"}
# "kya aap light on kar sakte ho?" is a request, not a question
IMPERATIVE = {"karo", "kardo", "karde", "kar", "kariye", "kijiye", "do", "de", "dijiye", "dena", "sakte",
              "sakti", "sakta", "please", "plz", "jalao", "bujhao", "chalao"}
ALL_WORDS = {"all", "every", "everything", "sab", "sabhi", "saari", "saare", "sare", "sari", "saara", "sara",
             "puri", "poori", "dono", "both"}
CONJUNCTIONS = {"and", "aur", "also", "plus", "then", "phir"}
PRONOUNS = {"it", "isko", "usko", "ise", "use", "inhe", "unhe", "inko", "unko", "them", "that", "this", "those",
            "these", "wo", "woh", "ye", "yeh"}

TYPE_WORDS = {
    "light": {"light", "lite", "lamp", "bulb", "batti", "tubelight", "tube", "led", "roshni", "chandelier"},
    "fan": {"fan", "pankha", "pankhe", "panka", "pankhaa", "phan", "exhaust"},
    "switch": {"switch", "socket", "plug", "point", "outlet"},
}
PLURAL_TYPE_WORDS = {"lights", "lamps", "bulbs", "battiyan", "battiya", "fans", "pankhe", "switches", "sockets",
                     "plugs", "leds"}
PLURAL_TO_SINGULAR = {
    "lights": "light", "lamps": "lamp", "bulbs": "bulb", "battiyan": "batti", "battiya": "batti",
    "fans": "fan", "switches": "switch", "sockets": "socket", "plugs": "plug", "leds": "led",
}

# Extra names for common rooms; used when the home has a room whose name contains the key.
ROOM_SYNONYMS = {
    "hall": ["living", "living room", "drawing", "drawing room", "lounge", "baithak"],
    "living": ["hall", "drawing", "lounge"],
    "kitchen": ["rasoi", "kitchn"],
    "bedroom": ["bed room", "sleeping room"],
    "bathroom": ["washroom", "toilet", "bath room"],
}

FILLER = {
    "the", "a", "an", "please", "plz", "pls", "kindly", "turn", "kar", "karo", "kardo", "karde", "kariye",
    "kijiye", "dijiye", "karna", "karen", "kare", "do", "de", "dena", "ki", "ka", "ke", "ko", "mein", "me",
    "mai", "in", "of", "wala", "wali", "wale", "hey", "hi", "hello", "ok", "okay", "jarvis", "buddy", "now",
    "abhi", "zara", "jara", "jaldi", "can", "you", "could", "would", "will", "hai", "ho", "raha", "rahi", "my",
    "it", "is", "are", "to", "for", "room", "yaar", "bhai", "bro", "dost", "ji", "sir", "thoda", "it's", "its",
    "set", "make", "put", "na", "bhi", "ghar", "house", "home", "just", "sakte", "sakti", "sakta", "aap",
    "tum", "mujhe", "liye", "jo", "wahan", "yahan", "wali", "go", "ahead", "again",
}

_PUNCT = re.compile(r"[^\w\sऀ-ॣ०-ॿ']")
_DEVANAGARI_CHAR = re.compile(r"[ऀ-ॿ]")

# --- crude Devanagari -> Latin transliteration for words not in DEVANAGARI ----
_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h", "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "फ़": "f", "ड़": "r", "ढ़": "rh",
}
_VOWELS = {"अ": "a", "आ": "a", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o",
           "औ": "au", "ऑ": "o", "ऋ": "ri"}
_MATRAS = {"ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
           "ॉ": "o", "ृ": "ri", "ं": "n", "ँ": "n", "ः": "h"}
_VIRAMA, _NUKTA = "्", "़"


def transliterate(word: str) -> str:
    """'बेडरूम' -> 'bedaroom'. Rough, but close enough for the fuzzy matcher to finish the job."""
    out: list[str] = []
    i, n = 0, len(word)
    while i < n:
        ch = word[i]
        if i + 1 < n and word[i + 1] == _NUKTA and ch + _NUKTA in _CONS:
            ch, i = ch + _NUKTA, i + 1
        if ch in _CONS:
            out.append(_CONS[ch])
            nxt = word[i + 1] if i + 1 < n else ""
            if nxt in _MATRAS and nxt not in "ंँः":
                out.append(_MATRAS[nxt])
                i += 1
            elif nxt == _VIRAMA:
                i += 1
            elif i + 1 < n:  # inherent 'a' (dropped at the end of a word)
                out.append("a")
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
        elif not _DEVANAGARI_CHAR.match(ch):
            out.append(ch)
        i += 1
    return "".join(out)


def is_hindi(text: str) -> bool:
    """Does this sentence look Hindi/Hinglish (so we should answer in Hindi)?"""
    if _DEVANAGARI_CHAR.search(text):
        return True
    words = set(_PUNCT.sub(" ", text.lower()).split())
    markers = {"ka", "ki", "ke", "karo", "kardo", "karde", "kar", "band", "bandh", "chalu", "chaalu", "jala",
               "jalao", "bujha", "bujhao", "pankha", "pankhe", "batti", "sab", "saari", "saare", "mein", "hai",
               "kya", "aur", "chala", "chalao", "dijiye", "kijiye", "isko", "usko", "bhi", "zara", "shuru",
               "kholo", "dena", "rasoi"}
    return len(words & markers) >= 1


def normalize(text: str) -> str:
    text = text.lower().replace("-", " ").replace("।", " ").replace("॥", " ")
    text = _PUNCT.sub(" ", text)
    words = []
    for w in text.split():
        if w in DEVANAGARI:
            words.append(DEVANAGARI[w])
        elif _DEVANAGARI_CHAR.search(w):
            words.append(transliterate(w))
        else:
            words.append(w)
    out = " ".join(words)
    # Common multi-word / fused forms
    out = re.sub(r"\btube light\b", "tubelight", out)
    out = re.sub(r"\bbed room\b", "bedroom", out)
    out = re.sub(r"\b(band|bandh|on|off|chalu|chaalu|shuru)(kar\w*|do|de|dijiye|kijiye)\b", r"\1 \2", out)
    # "of" is a very common speech-to-text spelling of "off"
    out = re.sub(r"\b(turn|switch|light|fan|lights|fans|pankha|batti|socket) of\b", r"\1 off", out)
    out = re.sub(r"\bof (kar|karo|kardo|karde|kar do|kijiye|dijiye|do)\b", r"off \1", out)
    out = re.sub(r"\bof$", "off", out)
    out = re.sub(r"\b(turn|switch|power|shut) (on|off|down)\b",
                 lambda m: "off" if m.group(2) in ("off", "down") else "on", out)
    return out


@dataclass
class Command:
    action: str                       # on | off | toggle | query
    device_ids: list[str] = field(default_factory=list)


@dataclass
class ParseResult:
    commands: list[Command] = field(default_factory=list)
    error: Optional[str] = None
    error_hi: Optional[str] = None
    normalized: str = ""
    pending_ids: list[str] = field(default_factory=list)  # devices we asked "on or off?" about

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.commands)

    def fail(self, en: str, hi: str) -> "ParseResult":
        self.error, self.error_hi = en, hi
        return self


@dataclass
class Context:
    """Short-term memory between commands, for follow-ups like "isko band karo" or a bare "on"."""
    last_ids: list[str] = field(default_factory=list)
    last_ts: float = 0.0
    pending_ids: list[str] = field(default_factory=list)
    pending_ts: float = 0.0
    memory_s: float = 120.0
    pending_s: float = 30.0

    def recent(self, now: Optional[float] = None) -> list[str]:
        now = time.time() if now is None else now
        return self.last_ids if now - self.last_ts <= self.memory_s else []

    def pending(self, now: Optional[float] = None) -> list[str]:
        now = time.time() if now is None else now
        return self.pending_ids if now - self.pending_ts <= self.pending_s else []

    def update(self, result: ParseResult) -> None:
        now = time.time()
        if result.ok:
            ids = [i for c in result.commands for i in c.device_ids]
            self.last_ids, self.last_ts = list(dict.fromkeys(ids)), now
            self.pending_ids = []
        elif result.pending_ids:
            self.pending_ids, self.pending_ts = result.pending_ids, now
            self.last_ids, self.last_ts = result.pending_ids, now


class _Vocab:
    """Phrases that identify devices and rooms, normalized the same way as input."""

    def __init__(self, registry: Registry):
        self.devices = registry.all()
        self.device_phrases: list[tuple[str, Device]] = []
        for d in self.devices:
            for p in [d.name, *d.aliases]:
                n = _core(normalize(p))
                if n:
                    self.device_phrases.append((n, d))
        # Longest first so "bedroom light" wins over "light"-ish aliases
        self.device_phrases.sort(key=lambda x: -len(x[0]))

        self.room_phrases: list[tuple[str, str]] = []
        for rid, room in registry.rooms.items():
            names = {rid.replace("_", " "), room.name, *room.aliases}
            base = " ".join(normalize(x) for x in names)
            for key, syns in ROOM_SYNONYMS.items():
                if _contains(base, key):
                    names |= set(syns)
            for p in names:
                n = _core(normalize(p))
                if n:
                    self.room_phrases.append((n, rid))
        self.room_phrases.sort(key=lambda x: -len(x[0]))

        known = set(ON_WORDS | OFF_WORDS | TOGGLE_WORDS | QUERY_WORDS | ALL_WORDS | PLURAL_TYPE_WORDS)
        for words in TYPE_WORDS.values():
            known |= words
        for phrase, _ in self.device_phrases + [(p, None) for p, _ in self.room_phrases]:
            known |= set(phrase.split())
        self.known_set = known
        self.known_words = sorted(w for w in known if len(w) >= 4)

    def _fix(self, w: str, cutoff: float) -> Optional[str]:
        hit = process.extractOne(w, self.known_words, scorer=fuzz.ratio, score_cutoff=cutoff)
        return hit[0] if hit else None

    def correct_typos(self, words: list[str]) -> list[str]:
        """Fix speech-to-text misspellings ("bedrom" -> "bedroom", "bad room" -> "bedroom")."""
        out: list[str] = []
        i = 0
        while i < len(words):
            w = words[i]
            if w in self.known_set or w in FILLER:
                out.append(w)
                i += 1
                continue
            # Two words that should be one ("bad room", "kit chen")
            if i + 1 < len(words) and words[i + 1] not in self.known_set:
                joined = self._fix(w + words[i + 1], 85)
                if joined:
                    out.append(joined)
                    i += 2
                    continue
            if len(w) >= 4:
                out.append(self._fix(w, 80 if len(w) >= 5 else 86) or w)
            else:
                out.append(w)
            i += 1
        return out


def _core(text: str) -> str:
    """Drop filler words so "hall ki light" matches the name "Hall Light"."""
    return " ".join(w for w in text.split() if w not in FILLER)


def _contains(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def _split_clauses(words: list[str]) -> list[list[str]]:
    clauses, cur = [], []
    for w in words:
        if w in CONJUNCTIONS:
            if cur:
                clauses.append(cur)
            cur = []
        else:
            cur.append(w)
    if cur:
        clauses.append(cur)
    return clauses


def _detect_action(words: list[str]) -> Optional[str]:
    ws = set(words)
    asks = bool(ws & QUERY_WORDS) or (bool(words) and words[0] in QUERY_LEADERS)
    if asks and not (ws & IMPERATIVE and ws & (ON_WORDS | OFF_WORDS)):
        return "query"
    if ws & TOGGLE_WORDS:
        return "toggle"
    # If both appear, the last one wins ("on nahi, off karo")
    last = None
    for w in words:
        if w in ON_WORDS:
            last = "on"
        elif w in OFF_WORDS:
            last = "off"
    return last


def _names(devs: list[Device], hindi: bool = False) -> str:
    names = [d.name for d in devs]
    sep = " या " if hindi else " or "
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + sep + names[-1]


TYPE_HI = {"light": "लाइट", "fan": "पंखा", "switch": "स्विच"}


def parse(text: str, registry: Registry, ctx: Optional[Context] = None) -> ParseResult:
    vocab = _Vocab(registry)
    norm = normalize(text)
    words = vocab.correct_typos(norm.split())
    result = ParseResult(normalized=" ".join(words))
    if not _core(" ".join(words)):
        return result.fail("I didn't hear a command.", "कुछ सुनाई नहीं दिया।")

    global_action = _detect_action(words)
    last_room: Optional[str] = None
    last_action = global_action
    asked: list[Device] = []

    for clause_words in _split_clauses(words):
        clause = _core(" ".join(clause_words))
        action = _detect_action(clause_words) or last_action
        last_action = action

        # 1. Exact device name / alias phrases
        matched: list[Device] = []
        remaining = clause
        for phrase, dev in vocab.device_phrases:
            if _contains(remaining, phrase):
                if dev not in matched:
                    matched.append(dev)
                remaining = f" {remaining} ".replace(f" {phrase} ", " ").strip()

        # 2. Room / type / "all" filters
        room = None
        for phrase, rid in vocab.room_phrases:
            if _contains(clause, phrase):
                room = rid
                break
        types = {t for t, ws in TYPE_WORDS.items() for w in clause_words
                 if w in ws or PLURAL_TO_SINGULAR.get(w) in ws}
        if "switch" in types and (len(types) > 1 or clause_words[0] == "switch"):
            types.discard("switch")  # "switch the light off": verb, not a device type
        want_all = bool(set(clause_words) & (ALL_WORDS | PLURAL_TYPE_WORDS))

        if not matched and (room or types or want_all):
            scope_room = room or (last_room if types and not want_all else None)
            candidates = [d for d in vocab.devices
                          if (scope_room is None or d.room == scope_room)
                          and (not types or d.type in types)]
            if not candidates:
                where = f" in the {registry.rooms[scope_room].name}" if scope_room else ""
                where_hi = f"{registry.rooms[scope_room].name} में " if scope_room else ""
                what = "/".join(sorted(types)) or "device"
                what_hi = "/".join(TYPE_HI[t] for t in sorted(types)) or "डिवाइस"
                return result.fail(f"I couldn't find any {what}{where}.", f"{where_hi}कोई {what_hi} नहीं मिला।")
            if len(candidates) == 1 or want_all or (scope_room and not types):
                matched = candidates
            else:
                # "bedroom light" (singular): prefer the device actually named "... Light"
                spoken = set(clause_words) & {w for ws in TYPE_WORDS.values() for w in ws}
                named = [d for d in candidates if spoken & set(normalize(d.name).split())]
                if len(named) == 1:
                    matched = named
                elif scope_room:
                    matched = candidates
                else:
                    return result.fail(f"Which one? {_names(candidates)}.",
                                       f"कौन सा? {_names(candidates, True)}?")

        # 3. Fuzzy fallback on the leftover words
        content = [w for w in clause_words if w not in FILLER and w not in ON_WORDS and w not in OFF_WORDS
                   and w not in TOGGLE_WORDS and w not in QUERY_WORDS and w not in PRONOUNS
                   and w not in {"nahi", "not"}]
        if not matched and content:
            leftover = " ".join(content)
            hit = process.extractOne(leftover, [p for p, _ in vocab.device_phrases],
                                     scorer=fuzz.WRatio, score_cutoff=80)
            if hit:
                matched = [vocab.device_phrases[hit[2]][1]]

        # 4. Follow-ups: "isko band karo", "turn it off", or just "off" after we asked "on or off?"
        if not matched and ctx is not None and not content:
            if set(clause_words) & PRONOUNS or set(clause_words) & ALL_WORDS:
                ids = ctx.recent()
            else:
                ids = ctx.pending() or (ctx.recent() if action and len(words) <= 3 else [])
            matched = [registry.devices[i] for i in ids if i in registry.devices]

        if room:
            last_room = room
        elif matched and len({d.room for d in matched}) == 1:
            last_room = matched[0].room

        if not matched:
            continue
        if action is None:
            asked = matched
            continue
        result.commands.append(Command(action=action, device_ids=[d.id for d in matched]))

    if not result.commands and asked:
        result.pending_ids = [d.id for d in asked]
        return result.fail(f"Should I turn {_names(asked)} on or off?",
                           f"{_names(asked, True)} चालू करूँ या बंद?")
    if not result.commands:
        return result.fail("Sorry, I didn't understand which device you meant.",
                           "समझ नहीं आया, कौन सा डिवाइस?")
    return result
