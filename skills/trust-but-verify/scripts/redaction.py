"""Make text from other processes safe to log, store and draw."""

from __future__ import annotations

import re
import unicodedata

import parsers

CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)\s*[:=]\s*[\"']?)[^\s\"',;]{6,}"),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|gh[pou]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|AKIA[0-9A-Z]{16})\b"),
)
# Commands are displayed as typed, so credentials passed as arguments need their own patterns.
ARGUMENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)((?:^|\s)--?[\w-]*(?:token|secret|passwd|password|api-?key|access-?key)(?:\s+|=))"
        r"(?:\"[^\"]*\"|'[^']*'|\S+)"
    ),
    re.compile(r"((?:^|\s)(?:-u\s*|--(?:proxy-)?user(?:\s+|=))[\"']?[^\s:\"']+:)[^\s\"']+"),
    re.compile(r"(://[^/\s:@]*:)[^/\s@]+(?=@)"),
)
MAX_DISPLAY_INPUT = 2000


def sanitize_log_text(text: str) -> str:
    return CONTROL_CHARS_RE.sub(" ", parsers.strip_ansi(text))


def redact_secrets(text: str) -> str:
    cleaned = sanitize_log_text(text)
    cleaned = SECRET_PATTERNS[0].sub(r"\1[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[1].sub(r"\1[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[2].sub("[REDACTED]", cleaned)
    return cleaned


def one_line(text: str) -> str:
    """Drop every control, bidi and format character. Terminals act on them."""
    visible = parsers.strip_ansi(text[:MAX_DISPLAY_INPUT])
    return " ".join("".join(" " if unicodedata.category(ch)[0] in "CZ" else ch for ch in visible).split())


def display(text: str, limit: int) -> str:
    # Redact before cutting, because a cut can leave half a secret that no pattern matches.
    cleaned = redact_secrets(text[:MAX_DISPLAY_INPUT])
    for pattern in ARGUMENT_PATTERNS:
        cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
    cleaned = one_line(cleaned)
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"
