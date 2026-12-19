"""Classify Markdown sections for Cold review delivery and coverage."""

from __future__ import annotations

import re

LENS_HEADER = re.compile(r"(?im)^#{2,4}[ \t]+Lens:[ \t]*([\w-]+)[ \t]*$")
LIST_PREFIX = re.compile(r"^(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)+")
FINDING_START = re.compile(r"(?m)^\[P[0-3]\][ \t]*")
FINDING_FIELDS = ("Location", "Problem", "Evidence", "Target state", "Verification")
GAP = re.compile(r"(?m)^(?:#{1,6}[ \t]+|Findings:[ \t]*|\|[^\n]*?\|[ \t]*)?Uncovered\b")
GAP_DETAIL = re.compile(r"[ \t:：|]*(?:\n(?![A-Za-z ]+:|No findings|#|\[P))?[^ \n\t:：|]")


def _section_state(body: str) -> str:
    # A Markdown separator before the next Lens is outside the clean verdict.
    body = re.sub(r"(?m)^-{3,}\s*\Z", "", body)
    if re.search(r"(?m)^\[P[0-3]?$", body):
        return "malformed"
    parts = FINDING_START.split(body)
    if not re.search(r"(?m)^Inspected scope:[ \t]*(?:\n(?![A-Za-z ]+:|No findings|Uncovered|#)[ \t]*)?\S", parts[0]):
        return "malformed"
    if not all(
        finding
        and not finding.startswith("\n")
        and all(re.search(rf"(?m)^{field}:[ \t]*\S", finding) for field in FINDING_FIELDS)
        for finding in parts[1:]
    ):
        return "malformed"
    if GAP.search(body):
        return "partial" if all(GAP_DETAIL.match(body, gap.end()) for gap in GAP.finditer(body)) else "malformed"
    if len(parts) > 1 or re.search(r"(?m)^(?:Findings:[ \t]*)?No findings[.]?\Z", body.rstrip()):
        return "complete"
    return "malformed"


def section_states(report: str) -> dict[str, str]:
    # Quoted examples inside fenced blocks cannot establish coverage.
    lines = []
    fence = ""
    for line in report.splitlines():
        text = line.strip()
        if fence:
            if text.startswith(fence) and not text.strip(fence[0]):
                fence = ""
            continue
        text = LIST_PREFIX.sub("", text)
        if text.startswith(("```", "~~~")):
            fence = text[: len(text) - len(text.lstrip(text[0]))]
        else:
            lines.append(text.replace("`", "").replace("**", ""))
    sections = LENS_HEADER.split("\n".join(lines))
    states = {}
    for lens, body in zip(sections[1::2], sections[2::2]):
        key = lens.lower()
        state = _section_state(body)
        if key not in states or state == "malformed" or states[key] == "complete":
            states[key] = state
    return states
