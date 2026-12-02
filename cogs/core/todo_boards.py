"""/nexboard — shared to-do boards for a role.

A board is a public message in a channel that a chosen role can edit. Unlike
/nextodo's ephemeral personal list, the board is one shared message, so:

- Actions are dispatched by a single `on_interaction` listener that parses
  `custom_id` (`nexboard:{board_id}:{action}:{arg}:{page}`), mutates the JSON
  store and re-renders. No persistent view registration, no per-user UI state —
  buttons therefore keep working across restarts and for any number of boards.
- There is no "delete mode" toggle: a Section allows one accessory (used by
  Done/Undo), and shared messages can't hold per-user view state. Deletion is a
  multi-select of the current page's tasks instead.
- Pagination is shared state (anyone flipping the page moves it for everyone) —
  unavoidable on one public message.

Store: data/todo_boards.json, written atomically and guarded by an asyncio lock
because several members may click at once.

Permission model: Manage Server (or ADMIN_IDS) creates, deletes and reposts
boards. Anyone holding the board's role may add / tick / delete tasks; the
creator and admins always may. Paging the board is read-only and open to anyone.
"""

import asyncio
import json
import math
import os
import tempfile
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.constants import NEXUS_RED, is_admin
from utils.emojis import emoji
from utils.todo_helpers import (
    PRIO_ORDER,
    item_meta,
    parse_due,
    parse_priority,
    progress_bar,
)

BOARDS_FILE = "data/todo_boards.json"
MAX_BOARDS_PER_GUILD = 25
MAX_ITEMS = 100
MAX_TEXT = 150
MAX_TITLE = 80
PAGE_SIZE = 6
CID_PREFIX = "nexboard"


# ── storage ──────────────────────────────────────────────────────────────────

def _default_store() -> dict:
    return {"next_id": 1, "boards": []}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _load_store() -> dict:
    if not os.path.exists(BOARDS_FILE):
        return _default_store()
    try:
        with open(BOARDS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return _default_store()
    if not isinstance(data, dict):
        return _default_store()
    data.setdefault("next_id", 1)
    data.setdefault("boards", [])
    if not isinstance(data["boards"], list):
        data["boards"] = []
    for board in data["boards"]:
        board.setdefault("items", [])
        board.setdefault("message_id", None)
        ids = [i.get("id", 0) for i in board["items"]]
        board.setdefault("next_item_id", max(ids, default=0) + 1)
    return data


def _save_store(store: dict) -> None:
    """Atomic write: a crash mid-save can't truncate the board list."""
    os.makedirs("data", exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir="data", prefix=".todo_boards", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(store, f, indent=2)
        os.replace(tmp_path, BOARDS_FILE)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


class BoardStore:
    """In-memory view of todo_boards.json plus the write lock."""

    def __init__(self):
        self.lock = asyncio.Lock()
        self.data = _load_store()

    def save(self) -> None:
        _save_store(self.data)

    def get(self, board_id: int) -> Optional[dict]:
        return next((b for b in self.data["boards"] if b["id"] == board_id), None)

    def for_guild(self, guild_id: int) -> list[dict]:
        return [b for b in self.data["boards"] if b["guild_id"] == guild_id]

    def draft(self, *, guild_id: int, channel_id: int, title: str,
              role_id: int, created_by: int) -> dict:
        """Build a board with the next id without committing it — so a failed
        post leaves no orphan entry."""
        return {
            "id": self.data["next_id"],
            "guild_id": guild_id,
            "channel_id": channel_id,
            "message_id": None,
            "title": title,
            "role_id": role_id,
            "created_by": created_by,
            "created_at": _now_iso(),
            "next_item_id": 1,
            "items": [],
        }

    def commit(self, board: dict) -> None:
        self.data["next_id"] += 1
        self.data["boards"].append(board)
        self.save()

    def remove(self, board_id: int) -> None:
        self.data["boards"] = [b for b in self.data["boards"] if b["id"] != board_id]
        self.save()


# ── rendering ────────────────────────────────────────────────────────────────

def _sorted_items(board: dict) -> list[dict]:
    """Open tasks first (high→low priority, soonest due, oldest), done last."""
    return sorted(
        board["items"],
        key=lambda t: (
            t["done"],
            PRIO_ORDER.get(t["priority"], 1),
            t["due"] or "9999-12-31",
            t["id"],
        ),
    )


def _row_meta(item: dict, today) -> str:
    if item["done"]:
        who = f" by <@{item['done_by']}>" if item.get("done_by") else ""
        return f"{emoji('nex_success')} done{who}"
    return f"added by <@{item.get('added_by', 0)}> · {item_meta(item, today)}"


def _cid(board_id: int, action: str, arg: int, page: int) -> str:
    return f"{CID_PREFIX}:{board_id}:{action}:{arg}:{page}"


def build_board_layout(board: dict, page: int = 0) -> discord.ui.LayoutView:
    """Render one page of a board. Pure: derives everything from the board dict,
    so the interaction listener can rebuild without holding view state."""
    today = datetime.now(timezone.utc).date()
    items = _sorted_items(board)
    total = len(items)
    done_count = sum(1 for i in board["items"] if i["done"])
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    shown = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    view = discord.ui.LayoutView(timeout=None)
    container = discord.ui.Container(accent_color=NEXUS_RED)

    container.add_item(discord.ui.TextDisplay(
        f"## {emoji('nn_nexus')} {board['title']}\n"
        f"{progress_bar(done_count, total)} **{done_count}/{total}** done"
        f"   ·   <@&{board['role_id']}> can edit"
    ))
    container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))

    if not shown:
        container.add_item(discord.ui.TextDisplay(
            "-# No tasks yet — use **➕ Add task** below." if not total
            else "-# Nothing on this page."
        ))

    for item in shown:
        btn = discord.ui.Button(
            label="Undo" if item["done"] else "Done",
            style=discord.ButtonStyle.secondary if item["done"] else discord.ButtonStyle.success,
            custom_id=_cid(board["id"], "toggle", item["id"], page),
        )
        text = f"~~{item['text']}~~" if item["done"] else f"**{item['text']}**"
        container.add_item(discord.ui.Section(
            discord.ui.TextDisplay(f"{text}\n-# {_row_meta(item, today)}"),
            accessory=btn,
        ))

    container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))

    add_btn = discord.ui.Button(
        label="➕ Add task", style=discord.ButtonStyle.primary,
        custom_id=_cid(board["id"], "add", 0, page),
    )
    clear_btn = discord.ui.Button(
        label="🧹 Clear done", style=discord.ButtonStyle.secondary,
        disabled=done_count == 0,
        custom_id=_cid(board["id"], "clear", 0, page),
    )
    container.add_item(discord.ui.ActionRow(add_btn, clear_btn))

    if shown:
        select = discord.ui.Select(
            placeholder="Select tasks to delete…",
            min_values=1,
            max_values=len(shown),
            custom_id=_cid(board["id"], "del", 0, page),
            options=[
                discord.SelectOption(
                    label=item["text"][:80],
                    value=str(item["id"]),
                    description=("done" if item["done"] else item["priority"]),
                )
                for item in shown
            ],
        )
        container.add_item(discord.ui.ActionRow(select))

    if pages > 1:
        prev_btn = discord.ui.Button(
            emoji=emoji("nex_prev"), style=discord.ButtonStyle.secondary,
            disabled=page == 0, custom_id=_cid(board["id"], "page", page - 1, page),
        )
        next_btn = discord.ui.Button(
            emoji=emoji("nex_next"), style=discord.ButtonStyle.secondary,
            disabled=page >= pages - 1, custom_id=_cid(board["id"], "page", page + 1, page),
        )
        container.add_item(discord.ui.ActionRow(prev_btn, next_btn))

    container.add_item(discord.ui.TextDisplay(
        f"-# Page {page + 1}/{pages}  ·  {total} task(s)  ·  {total - done_count} open"
    ))
    view.add_item(container)
    return view


# ── add modal ────────────────────────────────────────────────────────────────

class BoardAddModal(discord.ui.Modal, title="Add a task"):
    def __init__(self, cog: "TodoBoards", board: dict, page: int):
        super().__init__()
        self.cog = cog
        self.board = board
        self.page = page
        self.task = discord.ui.TextInput(
            label="Task", max_length=MAX_TEXT, required=True,
        )
        self.priority = discord.ui.TextInput(
            label="Priority (high / medium / low)", required=False,
            max_length=10, default="medium",
        )
        self.due = discord.ui.TextInput(
            label="Due (today, fri, 3d, 2026-12-05)", required=False,
            max_length=20, placeholder="no due date",
        )
        self.add_item(self.task)
        self.add_item(self.priority)
        self.add_item(self.due)

    async def on_submit(self, interaction: discord.Interaction):
        if self.cog.store.get(self.board["id"]) is None:
            await interaction.response.send_message(
                f"{emoji('nex_warning')} This board was deleted.", ephemeral=True
            )
            return

        if len(self.board["items"]) >= MAX_ITEMS:
            await interaction.response.send_message(
                f"This board is full ({MAX_ITEMS} tasks) — delete some first.",
                ephemeral=True,
            )
            return

        notices = []
        priority, prio_notice = parse_priority(self.priority.value)
        if prio_notice:
            notices.append(prio_notice)

        due_iso = None
        due_raw = self.due.value.strip()
        if due_raw:
            parsed = parse_due(due_raw, datetime.now(timezone.utc).date())
            if parsed:
                due_iso = parsed.isoformat()
            else:
                notices.append(
                    f"couldn't read due date `{due_raw}` — try today, fri, 3d, or 2026-12-05"
                )

        async with self.cog.store.lock:
            self.board["items"].append({
                "id": self.board["next_item_id"],
                "text": self.task.value.strip()[:MAX_TEXT],
                "done": False,
                "done_by": None,
                "priority": priority,
                "due": due_iso,
                "added_by": interaction.user.id,
                "created": _now_iso(),
            })
            self.board["next_item_id"] += 1
            self.cog.store.save()

        await self.cog.refresh(
            interaction, self.board, self.page,
            notice=" · ".join(notices) if notices else None,
        )


# ── cog ──────────────────────────────────────────────────────────────────────

class TodoBoards(commands.Cog):
    """Shared role-editable to-do boards — /nexboard."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.store = BoardStore()

    # -- helpers --------------------------------------------------------------

    @staticmethod
    def can_manage(user: discord.abc.User) -> bool:
        if is_admin(user.id):
            return True
        perms = getattr(user, "guild_permissions", None)
        return bool(perms and perms.manage_guild)

    @staticmethod
    def can_edit(board: dict, user: discord.abc.User) -> bool:
        if is_admin(user.id) or user.id == board["created_by"]:
            return True
        return any(r.id == board["role_id"] for r in getattr(user, "roles", ()))

    async def refresh(self, interaction: discord.Interaction, board: dict,
                      page: int, notice: Optional[str] = None):
        layout = build_board_layout(board, page)
        try:
            await interaction.response.edit_message(view=layout)
        except discord.NotFound:
            await interaction.response.send_message(
                f"{emoji('nex_error')} The board message is gone — run "
                f"`/nexboard repost board:{board['id']}`.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            await interaction.response.send_message(
                f"{emoji('nex_error')} Couldn't update the board: `{exc}`",
                ephemeral=True,
            )
            return
        if notice:
            await interaction.followup.send(notice, ephemeral=True)

    async def _resolve_channel(self, guild: discord.Guild, channel_id: int):
        channel = guild.get_channel(channel_id) or guild.get_thread(channel_id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden):
                return None
        return channel

    # -- interaction listener -------------------------------------------------

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        """Dispatch every board button/select. Nothing is registered as a view,
        so this is what keeps boards alive across restarts."""
        if interaction.type is not discord.InteractionType.component:
            return
        data = interaction.data or {}
        cid = data.get("custom_id") or ""
        if not cid.startswith(f"{CID_PREFIX}:"):
            return

        parts = cid.split(":")
        if len(parts) != 5:
            return
        try:
            board_id, arg, page = int(parts[1]), int(parts[3]), int(parts[4])
        except ValueError:
            return
        action = parts[2]

        board = self.store.get(board_id)
        if board is None:
            await interaction.response.send_message(
                f"{emoji('nex_warning')} This board no longer exists.", ephemeral=True
            )
            return

        if interaction.guild is None or interaction.guild.id != board["guild_id"]:
            await interaction.response.send_message(
                f"{emoji('nex_error')} This board belongs to another server.", ephemeral=True
            )
            return

        # Paging is read-only: anyone who can see the board may browse it.
        if action == "page":
            await self.refresh(interaction, board, arg)
            return

        if not self.can_edit(board, interaction.user):
            await interaction.response.send_message(
                f"{emoji('nex_locked')} You need <@&{board['role_id']}> to edit this board.",
                ephemeral=True,
            )
            return

        if action == "add":
            await interaction.response.send_modal(BoardAddModal(self, board, page))
            return

        if action == "toggle":
            async with self.store.lock:
                item = next((i for i in board["items"] if i["id"] == arg), None)
                if item is not None:
                    item["done"] = not item["done"]
                    item["done_by"] = interaction.user.id if item["done"] else None
                    item["done_at"] = _now_iso() if item["done"] else None
                    self.store.save()

        elif action == "clear":
            async with self.store.lock:
                board["items"] = [i for i in board["items"] if not i["done"]]
                self.store.save()

        elif action == "del":
            raw = data.get("values") or []
            ids = {int(v) for v in raw if str(v).isdigit()}
            if ids:
                async with self.store.lock:
                    board["items"] = [i for i in board["items"] if i["id"] not in ids]
                    self.store.save()

        else:
            return

        await self.refresh(interaction, board, page)

    # -- slash commands -------------------------------------------------------

    board = app_commands.Group(
        name="nexboard",
        description="Shared to-do boards that a role can edit",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    async def board_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[int]]:
        current_lower = current.lower()
        out = []
        for b in self.store.for_guild(interaction.guild_id or 0):
            label = f"#{b['id']} — {b['title']}"
            if current_lower in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=b["id"]))
        return out[:25]

    @board.command(name="create", description="[Manage Server] Post a shared to-do board")
    @app_commands.describe(
        title="Board title, shown in the header",
        role="Role whose members may add / tick / delete tasks",
        channel="Where to post it (default: this channel)",
    )
    async def board_create(
        self,
        interaction: discord.Interaction,
        title: str,
        role: discord.Role,
        channel: Optional[discord.TextChannel] = None,
    ):
        if not self.can_manage(interaction.user):
            await interaction.response.send_message(
                f"{emoji('nex_error')} You need **Manage Server** to create boards.",
                ephemeral=True,
            )
            return

        target = channel or interaction.channel
        if not isinstance(target, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message(
                f"{emoji('nex_error')} Boards need a text channel or thread.",
                ephemeral=True,
            )
            return

        if len(self.store.for_guild(interaction.guild_id)) >= MAX_BOARDS_PER_GUILD:
            await interaction.response.send_message(
                f"{emoji('nex_error')} This server already has {MAX_BOARDS_PER_GUILD} boards.",
                ephemeral=True,
            )
            return

        me = interaction.guild.me
        perms = target.permissions_for(me)
        if not (perms.view_channel and perms.send_messages):
            await interaction.response.send_message(
                f"{emoji('nex_error')} I can't post in {target.mention} — I need "
                "**View Channel** and **Send Messages** there.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        board = self.store.draft(
            guild_id=interaction.guild_id,
            channel_id=target.id,
            title=title.strip()[:MAX_TITLE] or "To-do board",
            role_id=role.id,
            created_by=interaction.user.id,
        )

        try:
            message = await target.send(view=build_board_layout(board, 0))
        except discord.HTTPException as exc:
            await interaction.followup.send(
                f"{emoji('nex_error')} Couldn't post the board: `{exc}`", ephemeral=True
            )
            return

        board["message_id"] = message.id
        self.store.commit(board)

        await interaction.followup.send(
            f"{emoji('nex_success')} Board **#{board['id']}** posted in {target.mention}. "
            f"<@&{role.id}> can now edit it.\n{message.jump_url}",
            ephemeral=True,
        )

    @board.command(name="list", description="[Manage Server] List this server's boards")
    async def board_list(self, interaction: discord.Interaction):
        if not self.can_manage(interaction.user):
            await interaction.response.send_message(
                f"{emoji('nex_error')} You need **Manage Server** to list boards.",
                ephemeral=True,
            )
            return

        boards = self.store.for_guild(interaction.guild_id)
        if not boards:
            await interaction.response.send_message(
                f"{emoji('nex_info')} No boards yet — create one with `/nexboard create`.",
                ephemeral=True,
            )
            return

        lines = []
        for b in boards:
            done = sum(1 for i in b["items"] if i["done"])
            jump = (
                f" · [jump](https://discord.com/channels/{b['guild_id']}/{b['channel_id']}/{b['message_id']})"
                if b.get("message_id") else " · *message missing*"
            )
            lines.append(
                f"**#{b['id']} · {b['title']}** — <#{b['channel_id']}> · <@&{b['role_id']}> · "
                f"{done}/{len(b['items'])} done{jump}"
            )

        view = discord.ui.LayoutView(timeout=None)
        container = discord.ui.Container(accent_color=NEXUS_RED)
        container.add_item(discord.ui.TextDisplay(
            f"## {emoji('nn_nexus')} Shared boards ({len(boards)})"
        ))
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        container.add_item(discord.ui.TextDisplay("\n".join(lines)))
        view.add_item(container)
        await interaction.response.send_message(view=view, ephemeral=True)

    @board.command(name="delete", description="[Manage Server] Delete a board and its message")
    @app_commands.autocomplete(board=board_autocomplete)
    @app_commands.describe(board="Which board to delete")
    async def board_delete(self, interaction: discord.Interaction, board: int):
        if not self.can_manage(interaction.user):
            await interaction.response.send_message(
                f"{emoji('nex_error')} You need **Manage Server** to delete boards.",
                ephemeral=True,
            )
            return

        entry = self.store.get(board)
        if entry is None or entry["guild_id"] != interaction.guild_id:
            await interaction.response.send_message(
                f"{emoji('nex_error')} No board with that id here.", ephemeral=True
            )
            return

        view = discord.ui.View(timeout=60)
        confirm = discord.ui.Button(label="Delete", style=discord.ButtonStyle.danger)
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)

        async def do_delete(inner: discord.Interaction):
            channel = await self._resolve_channel(inner.guild, entry["channel_id"])
            if channel is not None and entry.get("message_id"):
                try:
                    msg = await channel.fetch_message(entry["message_id"])
                    await msg.delete()
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass
            self.store.remove(entry["id"])
            await inner.response.edit_message(
                content=f"{emoji('nex_success')} Deleted board **#{entry['id']} · {entry['title']}**.",
                view=None,
            )

        async def do_cancel(inner: discord.Interaction):
            await inner.response.edit_message(content="Cancelled.", view=None)

        confirm.callback = do_delete
        cancel.callback = do_cancel
        view.add_item(confirm)
        view.add_item(cancel)

        await interaction.response.send_message(
            f"Delete board **#{entry['id']} · {entry['title']}** and its message? "
            f"This removes all {len(entry['items'])} task(s).",
            view=view,
            ephemeral=True,
        )

    @board.command(name="repost", description="[Manage Server] Re-post a board whose message was deleted")
    @app_commands.autocomplete(board=board_autocomplete)
    @app_commands.describe(board="Which board to re-post")
    async def board_repost(self, interaction: discord.Interaction, board: int):
        if not self.can_manage(interaction.user):
            await interaction.response.send_message(
                f"{emoji('nex_error')} You need **Manage Server** to re-post boards.",
                ephemeral=True,
            )
            return

        entry = self.store.get(board)
        if entry is None or entry["guild_id"] != interaction.guild_id:
            await interaction.response.send_message(
                f"{emoji('nex_error')} No board with that id here.", ephemeral=True
            )
            return

        channel = await self._resolve_channel(interaction.guild, entry["channel_id"])
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message(
                f"{emoji('nex_error')} The board's channel no longer exists — "
                "delete this board and create a new one.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        old_id = entry.get("message_id")
        try:
            message = await channel.send(view=build_board_layout(entry, 0))
        except discord.HTTPException as exc:
            await interaction.followup.send(
                f"{emoji('nex_error')} Couldn't post the board: `{exc}`", ephemeral=True
            )
            return

        entry["message_id"] = message.id
        self.store.save()

        if old_id:
            try:
                old = await channel.fetch_message(old_id)
                await old.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

        await interaction.followup.send(
            f"{emoji('nex_success')} Re-posted board **#{entry['id']}** in "
            f"{channel.mention}.\n{message.jump_url}",
            ephemeral=True,
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(TodoBoards(bot))
