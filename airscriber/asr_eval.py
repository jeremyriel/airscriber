"""Score transcription models against the user's corrections (word error rate)."""
from __future__ import annotations

import re

DIGITS = "zero one two three four five six seven eight nine".split()
NATO = {w: w[0] for w in ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november "
                          "oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee zulu").split()}
NATO["alfa"], NATO["juliett"] = "a", "j"
SPOKEN = {"niner": "nine", "tree": "three", "fife": "five", "x-ray": "xray", "x ray": "xray", "ok": "okay",
          "zulu": "zulu"}


def words(text: str) -> list[str]:
    """Normalise so formatting differences don't count as errors: lowercase, digits spelled out one by one
    ("345CP" -> "three four five c p" stays comparable to "three four five charlie papa" only partially, so
    single letters are kept as letters), radio pronunciations folded ("niner" -> "nine")."""
    t = (text or "").lower()
    for k, v in SPOKEN.items():
        t = re.sub(rf"\b{re.escape(k)}\b", v, t)
    # Tail numbers / idents written compactly ("345cp", "n123ab") -> one token per character.
    t = re.sub(r"\b[a-z]*\d[a-z0-9]*\b", lambda m: " ".join(m.group(0)), t)
    toks = re.findall(r"[a-z]+|\d", t)
    out = []
    for x in toks:
        if x.isdigit():
            out.append(DIGITS[int(x)])
        else:
            out.append(NATO.get(x, x))          # "charlie" == "c"
    return out


def edit_distance(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def wer(reference: str, hypothesis: str) -> tuple[int, int]:
    """(word errors, reference words)."""
    ref, hyp = words(reference), words(hypothesis)
    return edit_distance(ref, hyp), max(len(ref), 1)


def score_models(rows: list[dict]) -> dict:
    """rows: corrected transmissions with model/raw_text and alt_model/alt_text.
    Returns per model: clips, errors, ref_words, wer (0..1), plus 'paired' = clips scored for both models."""
    out: dict[str, dict] = {}
    paired = 0
    for r in rows:
        ref = r["corrected_text"]
        hyps = [(r.get("model"), r.get("raw_text")), (r.get("alt_model"), r.get("alt_text"))]
        hyps = [(m, h) for m, h in hyps if m and h]
        if len(hyps) == 2:
            paired += 1
        for m, h in hyps:
            e, n = wer(ref, h)
            s = out.setdefault(m, {"clips": 0, "errors": 0, "ref_words": 0})
            s["clips"] += 1
            s["errors"] += e
            s["ref_words"] += n
    for s in out.values():
        s["wer"] = round(s["errors"] / max(s["ref_words"], 1), 3)
    return {"models": out, "paired": paired}


def pick_best(scores: dict, current: str | None, min_paired: int = 5, margin: float = 0.05) -> str | None:
    """Model to make primary, or None to keep the current one. Needs min_paired clips scored for both models
    and a WER at least `margin` better (e.g. 0.05 = 5 points)."""
    models = scores["models"]
    if scores["paired"] < min_paired or len(models) < 2:
        return None
    best = min(models, key=lambda m: models[m]["wer"])
    if best == current or current not in models:
        return None
    return best if models[current]["wer"] - models[best]["wer"] >= margin else None
