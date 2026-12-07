"""Extract aircraft callsigns from spoken radio transcripts.

Handles:
  * "November one two three alpha bravo"       -> N123AB  (full US tail)
  * "Skylane three four five charlie papa"     -> 345CP   (partial tail, type C182)
  * "Cherokee 8 2 Lima"                        -> 82L     (partial tail, type P28A)
  * "United twelve thirty-four" / "United 1234" -> UAL1234 (airline)
"""
from __future__ import annotations

import re

PHONETIC = {
    "alpha": "A", "alfa": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E",
    "foxtrot": "F", "fox": "F", "golf": "G", "hotel": "H", "india": "I", "juliet": "J", "juliett": "J",
    "kilo": "K", "lima": "L", "mike": "M", "november": "N", "oscar": "O", "papa": "P",
    "quebec": "Q", "romeo": "R", "sierra": "S", "tango": "T", "uniform": "U", "victor": "V",
    "whiskey": "W", "whisky": "W", "xray": "X", "x-ray": "X", "yankee": "Y", "zulu": "Z",
}
DIGITS = {
    "zero": "0", "oh": "0", "one": "1", "won": "1", "two": "2", "to": None, "too": "2", "three": "3",
    "tree": "3", "four": "4", "fower": "4", "for": None, "five": "5", "fife": "5", "six": "6",
    "seven": "7", "eight": "8", "ait": "8", "nine": "9", "niner": "9",
}
TEENS_TENS = {
    "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15",
    "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19", "twenty": "20",
    "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80",
    "ninety": "90",
}

# Aircraft type words -> ICAO type designator prefixes (for matching ADS-B "t" field)
TYPES: dict[str, list[str]] = {
    "cessna": ["C1", "C2", "C3", "C4", "C5", "C6", "C7"], "skyhawk": ["C172"], "skylane": ["C182"], "skyline": ["C182"],
    "centurion": ["C210"], "skylark": ["C175"], "cardinal": ["C177"], "caravan": ["C208"],
    "citation": ["C25", "C5", "C6", "C7"], "stationair": ["C206", "C207"], "skymaster": ["C337"],
    "piper": ["P28", "PA", "P32", "P46"], "cherokee": ["P28A", "P28B"], "warrior": ["P28A"],
    "archer": ["P28A"], "arrow": ["P28R", "P28T"], "dakota": ["P28B"], "saratoga": ["PA32", "P32R"],
    "lance": ["PA32"], "seneca": ["PA34"], "seminole": ["PA44"], "aztec": ["PA27"], "comanche": ["PA24"],
    "navajo": ["PA31"], "malibu": ["PA46"], "meridian": ["PA46"], "cub": ["J3", "PA18"], "supercub": ["PA18"],
    "mooney": ["M20"], "bonanza": ["BE33", "BE35", "BE36"], "baron": ["BE55", "BE58"], "debonair": ["BE33"],
    "musketeer": ["BE23"], "sundowner": ["BE23"], "sierra": ["BE24"], "kingair": ["BE9", "BE20", "B350"],
    "cirrus": ["SR2"], "diamond": ["DA2", "DA4", "DA6"], "katana": ["DV20"], "grumman": ["AA1", "AA5"],
    "tiger": ["AA5"], "cheetah": ["AA5"], "husky": ["HUSK"], "citabria": ["CH7"], "decathlon": ["8KCA"],
    "pilatus": ["PC12", "PC24"], "robinson": ["R22", "R44", "R66"], "helicopter": ["R2", "R4", "R6", "EC", "B06"],
    "lifeflight": [], "lear": ["LJ"], "learjet": ["LJ"], "challenger": ["CL"], "falcon": ["FA"],
    "gulfstream": ["G"], "phenom": ["E50", "E55"], "hondajet": ["HDJT"], "tbm": ["TBM"], "vans": ["RV"],
    "rv": ["RV"], "experimental": [], "light": [], "sport": [], "ercoupe": ["ERCO"], "champ": ["CH7"],
    "taylorcraft": ["TAYB"], "luscombe": ["L8"], "stinson": ["S108"], "navion": ["NAVI"], "twin": [],
}
# Airline radiotelephony -> ICAO prefix
AIRLINES = {
    "american": "AAL", "united": "UAL", "delta": "DAL", "southwest": "SWA", "skywest": "SKW",
    "envoy": "ENY", "jetblue": "JBU", "spirit": "NKS", "frontier": "FFT", "alaska": "ASA",
    "republic": "RPA", "brickyard": "RPA", "endeavor": "EDV", "flagship": "EDV", "piedmont": "PDT",
    "fedex": "FDX", "ups": "UPS", "cactus": "AWE", "lifeguard": "", "medevac": "", "cargo": "",
    "ameriflight": "AMF", "cutter": "CTR", "lifeline": "", "flexjet": "LXJ", "executive": "EJA",
    "execjet": "EJA", "jetlinx": "JTL", "wheels": "WUP", "netjets": "EJA", "airlog": "ALG",
    "redwood": "VRD", "mountain": "MTN", "kitty": "KFS", "baron": None,
}

STOP_BEFORE = {"runway", "rwy", "heading", "altitude", "point", "thousand", "hundred", "miles", "mile",
               "degrees", "knots", "feet", "foot", "flight", "level", "squawk", "frequency", "decimal",
               "minutes", "o'clock", "oclock", "clock"}
UNITS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
         "eight": "8", "nine": "9", "niner": "9"}
RUNWAY_TOKEN = re.compile(r"(0?[1-9]|[12]\d|3[0-6])[lcr]")
TAIL_RE = re.compile(r"^N[1-9](?:\d{0,4}|\d{0,3}[A-HJ-NP-Z]|\d{0,2}[A-HJ-NP-Z]{2})$")
PARTIAL_RE = re.compile(r"^\d{1,4}[A-HJ-NP-Z]{0,2}$|^\d{0,3}[A-HJ-NP-Z]{1,2}$")


def _tokens(text: str) -> list[str]:
    t = text.lower().replace("x-ray", "xray").replace("king air", "kingair").replace("super cub", "supercub")
    t = t.replace("life flight", "lifeflight").replace("honda jet", "hondajet").replace("van's", "vans")
    t = re.sub(r"[^a-z0-9' ]+", " ", t.replace("-", " "))
    words = [w for w in t.split() if w]
    # Compose "thirty four" -> "34" (airline flight numbers are often spoken in pairs)
    out: list[str] = []
    i = 0
    while i < len(words):
        w = words[i]
        if w in TEENS_TENS and TEENS_TENS[w].endswith("0") and int(TEENS_TENS[w]) >= 20 \
                and i + 1 < len(words) and words[i + 1] in UNITS:
            out.append(TEENS_TENS[w][0] + UNITS[words[i + 1]])
            i += 2
            continue
        out.append(w)
        i += 1
    return out


def _chars(tok: str) -> str | None:
    """Return the callsign characters a token represents, or None if it doesn't."""
    if tok in PHONETIC:
        return PHONETIC[tok]
    if tok in DIGITS:
        return DIGITS[tok]
    if tok in TEENS_TENS:
        return TEENS_TENS[tok]
    if re.fullmatch(r"\d{1,5}", tok):
        return tok
    if re.fullmatch(r"n?\d{1,5}[a-z]{0,2}", tok):  # whisper sometimes writes "N123AB" / "345cp"
        return tok.upper()
    return None


def extract(text: str) -> list[dict]:
    """Return a list of {callsign, kind, type, type_prefixes, spoken} dicts (deduped, in order)."""
    toks = _tokens(text)
    found: list[dict] = []
    i = 0
    while i < len(toks):
        tok = toks[i]
        prev = toks[i - 1] if i > 0 else ""
        # --- airline: "<telephony> <digits...>"
        if tok in AIRLINES and AIRLINES[tok] is not None and i + 1 < len(toks):
            j, digits = i + 1, ""
            while j < len(toks) and (c := _chars(toks[j])) and c.isdigit():
                digits += c
                j += 1
            if 1 <= len(digits) <= 4 and AIRLINES[tok]:
                found.append({"callsign": AIRLINES[tok] + digits, "kind": "airline", "type": None,
                              "type_prefixes": [], "spoken": " ".join(toks[i:j])})
                i = j
                continue
        # --- runway designator written as one token ("28r", "9l"): never a callsign
        if RUNWAY_TOKEN.fullmatch(tok):
            i += 1
            continue
        # --- run of callsign characters
        c = _chars(tok)
        if c is None or prev in STOP_BEFORE:
            i += 1
            continue
        j, run = i, ""
        while j < len(toks) and (cj := _chars(toks[j])) is not None and toks[j] not in STOP_BEFORE:
            if toks[j] in TEENS_TENS:
                break  # "ten miles", "twenty..." - tails are spoken digit by digit
            if j > i and AIRLINES.get(toks[j]) and j + 1 < len(toks) and (_chars(toks[j + 1]) or "").isdigit():
                break  # "... 28 right, Delta 961": an airline callsign starts here
            # US tails are digits followed by up to 2 letters: once letters start, digits end the run.
            letters_started = any(ch.isalpha() for ch in run[1:]) or (run[:1].isalpha() and run[:1] != "N")
            if cj.isdigit() and letters_started:
                break
            run += cj
            j += 1
            if len(run) >= 7 or sum(ch.isalpha() for ch in run[1:]) >= 2:
                break
        spoken = " ".join(toks[i:j])
        # look back up to 2 tokens for an aircraft type word
        type_word = next((toks[k] for k in (i - 1, i - 2) if k >= 0 and toks[k] in TYPES), None)
        if run.startswith("N") and TAIL_RE.match(run) and len(run) >= 3:
            found.append({"callsign": run, "kind": "tail", "type": type_word,
                          "type_prefixes": TYPES.get(type_word, []), "spoken": spoken})
        elif (type_word or tok in PHONETIC or len(run) >= 3) and PARTIAL_RE.match(run) \
                and any(ch.isdigit() for ch in run) and any(ch.isalpha() for ch in run) and len(run) >= 2:
            if type_word or len(run) >= 3:
                found.append({"callsign": run, "kind": "partial", "type": type_word,
                              "type_prefixes": TYPES.get(type_word, []), "spoken": spoken})
        elif type_word and run.isdigit() and 2 <= len(run) <= 5 and prev == type_word:
            # e.g. "Cherokee 345" - digits only, still a partial tail
            found.append({"callsign": run, "kind": "partial", "type": type_word,
                          "type_prefixes": TYPES.get(type_word, []), "spoken": spoken})
        i = max(j, i + 1)
    seen, out = set(), []
    for f in found:
        if f["callsign"] not in seen:
            seen.add(f["callsign"])
            out.append(f)
    return out


def normalize(cs: str) -> str:
    """Normalize a callsign string coming from the LLM or ADS-B."""
    return re.sub(r"[^A-Z0-9]", "", (cs or "").upper())
