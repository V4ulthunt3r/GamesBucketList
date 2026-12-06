#!/usr/bin/env python3
"""Render the app's CHANGELOG.md into changelog.html and changelog-de.html.

The app repo's CHANGELOG.md is the single editorial source. This script only
publishes entries with status `released` and a real date; drafts, `historical`
entries and the "Interne Quellen" notes never reach the website.

    python3 scripts/build-changelog.py              # rewrite both pages
    python3 scripts/build-changelog.py --check      # exit 1 if a page is stale
    python3 scripts/build-changelog.py path/to/CHANGELOG.md

Only the part between <!-- changelog:start --> and <!-- changelog:end --> in
each page is replaced, so nav, footer and head stay hand-written like every
other page. Standard library only, no build step for the site itself.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = SITE.parent.parent / "iOS" / "Games-Bucket-List" / "CHANGELOG.md"

START, END = "<!-- changelog:start -->", "<!-- changelog:end -->"

PAGES = {"en": SITE / "changelog.html", "de": SITE / "changelog-de.html"}

MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"],
    "de": ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
           "August", "September", "Oktober", "November", "Dezember"],
}

TEXT = {
    "en": {"version": "Version", "latest": "Latest", "meta": "Latest version {v} · released {d}",
           "empty": "No released versions yet."},
    "de": {"version": "Version", "latest": "Aktuell", "meta": "Aktuelle Version {v} · erschienen am {d}",
           "empty": "Noch keine veröffentlichten Versionen."},
}


@dataclass
class Lang:
    summary: list[str] = field(default_factory=list)   # paragraphs
    changes: list[tuple[str, str]] = field(default_factory=list)  # ("li"|"p", text)


@dataclass
class Version:
    number: str
    status: str = ""
    date: dt.date | None = None
    langs: dict[str, Lang] = field(default_factory=dict)


# ── Parsing ────────────────────────────────────────────────────────────────

def join(parts: list[str]) -> str:
    """Join wrapped lines. A line broken after a hyphen in a compound
    ("„Als Nächstes“-" / "Widget") is joined without a space; a suspended
    hyphen before a lowercase word ("Links-" / "und Rechtshänder") keeps it."""
    s = parts[0]
    for nxt in parts[1:]:
        glue = "" if re.search(r"\S-$", s) and nxt[:1].isupper() else " "
        s += glue + nxt
    return s


def blocks(lines: list[str]) -> list[tuple[str, str]]:
    """Group Markdown lines into ("li", text) bullets and ("p", text) paragraphs.
    Indented continuation lines are joined onto the item they belong to."""
    out: list[tuple[str, str]] = []
    cur: list[str] | None = None
    kind = ""
    for raw in lines + [""]:
        line = raw.rstrip()
        if not line.strip():
            if cur:
                out.append((kind, join(cur)))
            cur = None
            continue
        if line.startswith("- "):
            if cur:
                out.append((kind, join(cur)))
            cur, kind = [line[2:].strip()], "li"
        elif cur is not None:
            cur.append(line.strip())
        else:
            cur, kind = [line.strip()], "p"
    return out


def parse(text: str) -> list[Version]:
    versions: list[Version] = []
    ver: Version | None = None
    lang: str | None = None     # "de" / "en" / None (meta or internal section)
    part: str | None = None     # "summary" / "changes"
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if ver and lang and part and lang in ver.langs:
            b = blocks(buf)
            if part == "summary":
                ver.langs[lang].summary = [t for _, t in b]
            else:
                ver.langs[lang].changes = b
        buf = []

    for line in text.splitlines():
        if m := re.match(r"^## (\d+(?:\.\d+)+)\s*$", line):
            flush()
            ver, lang, part = Version(m.group(1)), None, None
            versions.append(ver)
        elif line.startswith("## "):          # "Pflege und Format" etc.
            flush()
            ver, lang, part = None, None, None
        elif ver is None:
            continue
        elif m := re.match(r"^### (de|en)\s*$", line):
            flush()
            lang, part = m.group(1), None
            ver.langs[lang] = Lang()
        elif line.startswith("### "):         # "Interne Quellen" — never published
            flush()
            lang, part = None, None
        elif line.startswith("#### "):
            flush()
            head = line[5:].strip().lower()
            # Anything else (e.g. "Popup-Gruß") is app-only and never published.
            part = {"kurzfassung": "summary", "summary": "summary",
                    "änderungen": "changes", "changes": "changes"}.get(head)
        elif lang is None and (m := re.match(r"^- Status: `(\w+)`", line)):
            ver.status = m.group(1)
        elif lang is None and (m := re.match(r"^- Veröffentlicht: (\S+)", line)):
            try:
                ver.date = dt.date.fromisoformat(m.group(1))
            except ValueError:
                ver.date = None
        elif part:
            buf.append(line)
    flush()
    return versions


def released(versions: list[Version]) -> list[Version]:
    out = []
    for v in versions:
        if v.status != "released":
            continue
        problems = []
        if v.date is None:
            problems.append("no release date")
        for code in PAGES:
            if code not in v.langs or not v.langs[code].changes:
                problems.append(f"no '{code}' changes")
        if problems:
            sys.exit(f"CHANGELOG: version {v.number} is `released` but has {', '.join(problems)}.")
        out.append(v)
    return out


# ── Rendering ──────────────────────────────────────────────────────────────

def inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def fmt_date(d: dt.date, code: str) -> str:
    month = MONTHS[code][d.month - 1]
    return f"{d.day}. {month} {d.year}" if code == "de" else f"{d.day} {month} {d.year}"


def anchor(number: str) -> str:
    return "v" + number.replace(".", "-")


def render(versions: list[Version], code: str) -> str:
    t = TEXT[code]
    if not versions:
        return f'<p class="doc-meta">{t["empty"]}</p>'
    first = versions[0]
    out = [f'<p class="doc-meta">{t["meta"].format(v=first.number, d=fmt_date(first.date, code))}</p>', ""]
    for i, v in enumerate(versions):
        lg = v.langs[code]
        out.append(f'<section class="cl-entry" id="{anchor(v.number)}">')
        out.append('  <div class="cl-head">')
        badge = f' <span class="chip cl-latest">{t["latest"]}</span>' if i == 0 else ""
        out.append(f'    <h2><a href="#{anchor(v.number)}">{t["version"]} {v.number}</a>{badge}</h2>')
        out.append(f'    <time datetime="{v.date.isoformat()}">{fmt_date(v.date, code)}</time>')
        out.append("  </div>")
        for p in lg.summary:
            out.append(f'  <p class="cl-lead">{inline(p)}</p>')
        open_list = False
        for kind, txt in lg.changes:
            if kind == "li" and not open_list:
                out.append("  <ul>")
                open_list = True
            if kind != "li" and open_list:
                out.append("  </ul>")
                open_list = False
            out.append(f"    <li>{inline(txt)}</li>" if kind == "li" else f"  <p>{inline(txt)}</p>")
        if open_list:
            out.append("  </ul>")
        out.append("</section>")
        out.append("")
    return "\n".join(out).rstrip()


def splice(page: str, body: str, path: Path) -> str:
    a, b = page.find(START), page.find(END)
    if a < 0 or b < a:
        sys.exit(f"{path.name}: markers {START} … {END} not found.")
    indent = page[page.rfind("\n", 0, a) + 1:a]
    body = "\n".join((indent + l) if l else l for l in body.splitlines())
    return page[: a + len(START)] + "\n" + body + "\n" + indent + page[b:]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("source", nargs="?", type=Path, default=DEFAULT_SOURCE,
                    help=f"path to the app's CHANGELOG.md (default: {DEFAULT_SOURCE})")
    ap.add_argument("--check", action="store_true", help="only report whether the pages are up to date")
    args = ap.parse_args()

    if not args.source.is_file():
        sys.exit(f"CHANGELOG not found: {args.source}")
    versions = released(parse(args.source.read_text(encoding="utf-8")))

    stale = []
    for code, path in PAGES.items():
        page = path.read_text(encoding="utf-8")
        new = splice(page, render(versions, code), path)
        if new != page:
            stale.append(path.name)
            if not args.check:
                path.write_text(new, encoding="utf-8")

    listed = ", ".join(v.number for v in versions) or "none"
    if args.check:
        if stale:
            sys.exit(f"Out of date: {', '.join(stale)} — run scripts/build-changelog.py")
        print(f"Up to date ({listed}).")
    else:
        print(f"Published versions: {listed}. " + (f"Updated {', '.join(stale)}." if stale else "No changes."))


if __name__ == "__main__":
    main()
