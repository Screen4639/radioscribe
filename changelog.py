"""Parses CHANGELOG.md's `## [version] - date` sections into structured
entries for the dashboard's Version History dialog, and renders each
entry's body into a small, safe HTML subset.

No external markdown library -- CHANGELOG.md only ever uses a handful of
constructs (### subheadings, `-` bullets with wrapped continuation lines,
inline code/bold/links), so a tiny purpose-built renderer keeps this
dependency-free like the rest of the project. Text is HTML-escaped before
any tag is introduced, so this is safe to run on the remote copy fetched
from GitHub, not just the local file.
"""

import html
import re

_VERSION_HEADER_RE = re.compile(r"^## \[(?P<version>[^\]]+)\]\s*-\s*(?P<date>.+)$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")


def parse_entries(text: str) -> list[dict]:
    """Returns entries in the order they appear in the file (newest-first,
    matching this project's convention), each a dict with "version", "date",
    and "body_html". Content before the first version header (the file's
    title/legend) is ignored."""
    entries = []
    current = None
    body_lines: list[str] = []

    def flush():
        if current is not None:
            entries.append({**current, "body_html": _render_body(body_lines)})

    for line in text.splitlines():
        match = _VERSION_HEADER_RE.match(line)
        if match:
            flush()
            current = {"version": match.group("version"), "date": match.group("date").strip()}
            body_lines = []
        elif current is not None:
            body_lines.append(line)
    flush()
    return entries


def _inline(text: str) -> str:
    text = html.escape(text)
    text = _LINK_RE.sub(lambda m: f'<a href="{m.group(2)}" target="_blank" rel="noopener">{m.group(1)}</a>', text)
    text = _CODE_RE.sub(lambda m: f"<code>{m.group(1)}</code>", text)
    text = _BOLD_RE.sub(lambda m: f"<strong>{m.group(1)}</strong>", text)
    return text


def _render_body(lines: list[str]) -> str:
    parts: list[str] = []
    ul_open = False
    bullet = None

    def close_bullet():
        nonlocal bullet
        if bullet is not None:
            parts.append(f"<li>{_inline(bullet)}</li>")
            bullet = None

    def close_list():
        nonlocal ul_open
        close_bullet()
        if ul_open:
            parts.append("</ul>")
            ul_open = False

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            close_list()
            parts.append(f"<h4>{_inline(stripped[4:])}</h4>")
        elif stripped.startswith("- "):
            close_bullet()
            if not ul_open:
                parts.append("<ul>")
                ul_open = True
            bullet = stripped[2:]
        elif bullet is not None:
            bullet += " " + stripped  # wrapped continuation line of the current bullet
        else:
            close_list()
            parts.append(f"<p>{_inline(stripped)}</p>")
    close_list()
    return "".join(parts)
