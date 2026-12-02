"""Shared helpers for the personal (/nextodo) and group (/nexboard) task lists.

Pure, cog-free functions so both lists parse dates, normalise priorities and
render rows identically. Lifted out of cogs/core/todo.py when group boards were
added; that cog keeps its own storage and UI, this module owns the shared bits.
"""

import re
from datetime import date, timedelta

from utils.emojis import emoji

PRIO_ORDER = {"high": 0, "medium": 1, "low": 2}
PRIO_DOT = {"high": "nex_dnd", "medium": "nex_idle", "low": "nex_online"}

_DUE_DAYS_RE = re.compile(r"^(\d{1,3})\s*d(?:ays?)?$", re.IGNORECASE)
_DUE_DATE_RE = re.compile(r"^(?:(\d{4})-)?(\d{1,2})[-/](\d{1,2})$")
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def parse_due(text: str, today: date) -> date | None:
    """Resolve a due string to a date, or None if unparseable.

    Accepts: today, tomorrow, `Nd` (e.g. 3d), weekday names (fri / friday →
    next occurrence, today counts as 0), and explicit dates (2026-08-01, 8/1 —
    a bare month/day rolls to next year if it's already past)."""
    t = text.strip().lower()
    if not t:
        return None
    if t in ("today", "tod"):
        return today
    if t in ("tomorrow", "tmr", "tom"):
        return today + timedelta(days=1)

    m = _DUE_DAYS_RE.match(t)
    if m:
        return today + timedelta(days=int(m.group(1)))

    if t.isalpha() and t[:3] in _WEEKDAYS:
        ahead = (_WEEKDAYS[t[:3]] - today.weekday()) % 7  # 0 → today
        return today + timedelta(days=ahead)

    m = _DUE_DATE_RE.match(t)
    if m:
        year_s, mon_s, day_s = m.groups()
        try:
            if year_s:
                return date(int(year_s), int(mon_s), int(day_s))
            d = date(today.year, int(mon_s), int(day_s))
            return d if d >= today else d.replace(year=today.year + 1)
        except ValueError:
            return None
    return None


def due_label(due_iso: str, today: date) -> str:
    """Human-friendly 'due …' label, flagging overdue dates."""
    due = date.fromisoformat(due_iso)
    pretty = due.strftime("%b %d").replace(" 0", " ")
    if due < today:
        return f"{emoji('nex_warning')} overdue ({pretty})"
    if due == today:
        return "due **today**"
    if due == today + timedelta(days=1):
        return "due tomorrow"
    return f"due {pretty} (in {(due - today).days}d)"


def progress_bar(done: int, total: int, width: int = 8) -> str:
    """Logo-emoji progress bar: filled cells left-to-right."""
    filled = round(done / total * width) if total else 0
    cells = []
    for i in range(width):
        if i == 0:
            name = "nex_bar_lstart_full" if filled > 0 else "nex_bar_lstart_empty"
        elif i == width - 1:
            name = "nex_bar_rend_full" if filled >= width else "nex_bar_rend_empty"
        else:
            name = "nex_bar_mid_full" if i < filled else "nex_bar_mid_empty"
        cells.append(emoji(name))
    return "".join(cells)


def item_meta(item: dict, today: date) -> str:
    """Priority + due line for a task row; 'done' once completed."""
    if item["done"]:
        return f"{emoji('nex_success')} done"
    parts = [f"{emoji(PRIO_DOT[item['priority']])} {item['priority']}"]
    if item["due"]:
        parts.append(due_label(item["due"], today))
    return " · ".join(parts)


def parse_priority(raw: str, default: str = "medium") -> tuple[str, str | None]:
    """Normalise free text ('h', 'High', 'M', 'low'…) to high/medium/low.

    Returns (priority, notice). `notice` is None unless the input was non-empty
    and unrecognised, in which case the caller's `default` is used and a short
    explanation is returned for the UI."""
    t = (raw or "").strip().lower()
    if not t:
        return default, None
    prio = {"h": "high", "m": "medium", "l": "low"}.get(t[:1])
    if prio is None:
        return default, f"didn't recognise priority `{t}` — using {default}"
    return prio, None
