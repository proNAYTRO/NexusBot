"""Bot-wide constants shared across cogs.

Kept separate so admin gating and the brand colour live in one place instead of
being copy-pasted into every cog (they used to be redefined in five files, and
two of them imported their copy from the deleted cogs/cwl/capture.py).
"""

NEXUS_RED = 0xE8173A

# Users allowed to run admin-only commands. Both are treated identically.
ADMIN_IDS = frozenset({
    1048729773926522981,
    970651701726040074,
})


def is_admin(user_id: int) -> bool:
    """True if this Discord user id may run admin-only commands."""
    return user_id in ADMIN_IDS
