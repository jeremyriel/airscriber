"""House style check for AirScriber prose (README, docs, UI copy).

Rules (errors fail the check):
  - no em dashes or en dashes
  - no semicolons in prose
  - no negative parallelism: "not X but Y", "X, not Y", "it's not X, it's Y"
  - no "rather than" and no "instead of"
  - no paragraph, list item or table cell that starts in bold
  - no "In short" style openers and no "What it does" / "Why it matters" lead-ins
Warnings (printed for review): subordinate clauses opened by because, if, when, so, while, and long sentences.

Usage: python tools/style_lint.py [paths...]   (defaults to README.md, docs/, CONTRIBUTING.md, SECURITY.md, CHANGELOG.md)
Code blocks, inline code, HTML tags, URLs and table separator rows are ignored.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ["README.md", "docs", "CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md"]

ERRORS = [
    (re.compile("[—–]"), "em or en dash"),
    (re.compile(r"(?<![&\w#]);(?!\w+;)"), "semicolon"),
    (re.compile(r"\brather than\b", re.I), '"rather than"'),
    (re.compile(r"\binstead of\b", re.I), '"instead of"'),
    (re.compile(r"\bnot\b[^.!?]{1,60}?,?\s+but\b", re.I), '"not X but Y" pattern'),
    (re.compile(r",\s+not\s+\w+", re.I), '"X, not Y" pattern'),
    (re.compile(r"\b(it'?s|this is|that'?s)\s+not\b[^.!?]{1,60}?[,.]\s*(it'?s|this is|that'?s)\b", re.I), "negative parallelism"),
    (re.compile(r"^\s*(in short|in summary|bottom line|tl;?dr)\b", re.I), '"In short" style opener'),
    (re.compile(r"\b(what it does|why it matters)\s*:", re.I), "lead-in label"),
]
WARN = [
    (re.compile(r"(^|[,(]\s*|\.\s+)(because|if|when|so|while)\b", re.I), "subordinate clause word"),
]
BOLD_START = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+|>\s*)?(\*\*|__)")
CELL_BOLD = re.compile(r"\|\s*(\*\*|__)")


def strip(line: str) -> str:
    line = re.sub(r"`[^`]*`", "", line)
    line = re.sub(r"<[^>]+>", "", line)
    line = re.sub(r"\]\([^)]*\)", "]", line)
    line = re.sub(r"https?://\S+", "", line)
    line = line.replace("&nbsp;", " ").replace("&amp;", "&")
    return line


def check(path: Path):
    errs, warns = [], []
    in_code = False
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if raw.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", raw):
            continue
        line = strip(raw)
        if BOLD_START.search(raw):
            errs.append((n, "starts in bold", raw.strip()))
        if raw.lstrip().startswith("|") and CELL_BOLD.search(raw):
            errs.append((n, "table cell starts in bold", raw.strip()))
        for rx, why in ERRORS:
            if rx.search(line):
                errs.append((n, why, raw.strip()))
        for rx, why in WARN:
            if rx.search(line):
                warns.append((n, why, raw.strip()))
        for sent in re.split(r"(?<=[.!?])\s+", line):
            if len(sent.split()) > 32:
                warns.append((n, f"long sentence ({len(sent.split())} words)", sent.strip()[:90]))
    return errs, warns


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    targets = argv or DEFAULT
    files = []
    for t in targets:
        p = (ROOT / t) if not Path(t).is_absolute() else Path(t)
        if p.is_dir():
            files += sorted(p.rglob("*.md"))
        elif p.exists():
            files.append(p)
    total_e = total_w = 0
    for f in files:
        errs, warns = check(f)
        rel = f.relative_to(ROOT) if f.is_relative_to(ROOT) else f
        for n, why, txt in errs:
            print(f"ERROR {rel}:{n}: {why}: {txt[:110]}")
        for n, why, txt in warns:
            print(f"warn  {rel}:{n}: {why}: {txt[:110]}")
        total_e += len(errs)
        total_w += len(warns)
    print(f"\n{len(files)} files, {total_e} errors, {total_w} warnings")
    return 1 if total_e else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
