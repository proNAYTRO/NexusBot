# AGENTS.md

Canonical guidance for agents working in this repo (renamed from `CLAUDE.md` —
same purpose, same content source of truth). Read this before changing code.

## What this is

KreweNexus is a general-purpose Discord bot:

- **Clash of Clans tools** — account linking, profile cards, clan lookups, weekly
  Ranked standings, battle-log browsing with copyable armies.
- **Server utilities** — reminders (slash + natural language), personal to-dos,
  shared role-editable to-do boards, emoji/sticker stealing, forum cloning,
  role-permission copying, clan showcase embeds, war-timer voice channels.

**Deliberately not in this repo.** The SQLite war-capture pipeline, CWL capture,
roster allocation, `/nexstats`, the ClashKing client and the Nexdle card-trading
feature were all removed. Do not reintroduce them or import them:

`utils/db.py`, `cogs.cwl.*`, `utils.clashking`, `utils.roster_scoring`,
`utils.roster_parser`, `utils.import_clashperk`, `cogs/clash/trading_cog.py`,
`_trade_store.py`, `_troop_data.py`, `_troop_emojis.py`.

`openpyxl` is no longer a dependency. Nothing in the bot opens a database; all
state is JSON under `data/`.

## Quick start

```
pip install -r requirements.txt
python main.py
```

Requires `.env` (gitignored):

| Key | Used for |
|---|---|
| `BOT_TOKEN` | Discord bot login |
| `COC_API_KEY` | every Clash of Clans API call (caller IP must be whitelisted on the CoC developer portal) |

There is **no test suite**. Verification is: import every cog, then start the bot
and exercise the command in Discord (see "Verifying a change").

## Architecture

### Cog loading

`main.py` walks `cogs/` and loads every `.py` whose filename doesn't start with
`_` as a discord.py extension (`cogs/<group>/<file>.py` → `cogs.<group>.<file>`).
Consequences:

- Adding a command needs **no registration** — drop the file in a cog folder.
  `_`-prefixed modules (`_clan_embed_store.py`) are libraries, never loaded.
- There are **no `__init__.py` files** (namespace packages). Don't add them.
- A failed import is logged as `COG FAIL` and startup continues. A broken import
  therefore silently removes commands instead of crashing — **always read the
  startup log after a refactor**.

### Startup sync

On `on_ready`, `main.py` re-syncs the complete global slash-command set with
`bulk_upsert_global_commands`, preserving an existing type-4 entry-point command.
Deleting or renaming a slash command therefore propagates on the next restart —
no manual cleanup in the Discord UI.

Sync is **global only** (no per-guild sync), so command changes appear everywhere
after a restart.

### Intents

`discord.Intents.default()` plus `message_content = True`. `message_content` is
required by the prefix commands (`!nteal`, `!nayteal`) and by the natural-language
reminder listener. Don't drop it.

### Command types

- `@app_commands.command` / `@app_commands.Group` — slash commands (almost all).
- `@commands.command` — prefix commands, prefix `!`.

### Cog anatomy

```python
class Thing(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="nexthing", description="What it does")
    async def nexthing(self, interaction: discord.Interaction):
        ...

async def setup(bot: commands.Bot):
    await bot.add_cog(Thing(bot))
```

### UI conventions

Most commands use **Components V2** (`discord.ui.LayoutView` + `Container` /
`TextDisplay` / `Section` / `Separator` / `MediaGallery` / `ActionRow`; requires
discord.py ≥ 2.6). Standard shape:

```python
view = discord.ui.LayoutView(timeout=None)
container = discord.ui.Container(accent_color=NEXUS_RED)
container.add_item(discord.ui.TextDisplay(f"## {emoji('nn_nexus')} Title\nbody"))
view.add_item(container)
```

**The `IS_COMPONENTS_V2` flag is permanent.** A message first sent with a
`LayoutView` must be edited with a `LayoutView` forever — never `content=` or
`embed=`. Multi-stage flows therefore rebuild a `LayoutView` for each stage.

Known classic `Embed`+`View` outliers: `cogs/admin/clan_embeds.py` (dark-purple
embeds), `cogs/clash/countdowns.py`, and the results embed in
`cogs/core/emotes.py`. Converting them is optional cleanup, not a bug.

### Interactive patterns

- **In-place re-render**: rebuild one `Container` in `render()` and call
  `interaction.edit_message(view=self)` — `/nexprofile`, `/nexleague`,
  `/nexbattles`, `/nexhelp`, `/nexemoji`, `/nextodo`.
- **Persistent view**: only `cogs/clash/countdowns.py` uses `bot.add_view(...)`
  (in `cog_load`) so its select menu survives restarts.
- **Raw component dispatch**: `/nexboard` registers no view. Buttons carry
  `custom_id="nexboard:{board_id}:{action}:{arg}:{page}"`; a cog-level
  `on_interaction` listener parses it, mutates the store and re-renders. Actions:
  `add`, `toggle`, `del` (select), `clear`, `page`. Paging is read-only and open
  to everyone; mutations need the board's role, its creator, or an admin.
- **Link buttons** (`ButtonStyle.link`) carry no `custom_id`, so **Copy Army**
  buttons never expire and need no persistence.

### File map

```
main.py                     loader, startup banner, command sync
cogs/core/                  general, nexhelp, nexemoji, emotes, remind, todo, todo_boards
cogs/clash/                 player, clan, league, battles, countdowns
cogs/admin/                 roles, stickers, forum_duplicator, clan_embeds
                            + _clan_embed_store.py (library)
utils/                      constants, emojis, todo_helpers,
                            upload_emojis, replace_emojis
docs/coc_api_reference.md   live-surveyed CoC API map (read before assuming)
data/                       runtime JSON state (gitignored, created on demand)
```

`utils/` stays cog-free: it may import other `utils/` modules and stdlib only,
never `cogs/`. Cogs may import from `utils/` and from other cogs' shared helpers
(e.g. `league.py`/`battles.py` import `player.py`'s API helpers).

## Command reference

| File | Commands | Gate |
|---|---|---|
| `cogs/core/general.py` | `/nexping`, `/nexbotinfo`, `/nexserverinfo`, `/nexuserinfo`, `/nexavatar` | everyone |
| `cogs/core/nexhelp.py` | `/nexhelp` — category-paged reference | everyone |
| `cogs/core/nexemoji.py` | `/nexemoji` — browse application emojis | admin |
| `cogs/core/emotes.py` | `!nteal` (reply) — steal every custom emote in a message | user + bot need Manage Emojis |
| `cogs/core/remind.py` | `/nexremind`, `/nexreminders` + NL "remind me in 2h to …" | everyone |
| `cogs/core/todo.py` | `/nextodo [task] [priority] [due]` | everyone |
| `cogs/core/todo_boards.py` | `/nexboard create\|list\|delete\|repost` | Manage Server (or admin) |
| `cogs/clash/player.py` | `/nexlink`, `/nexunlink`, `/nexprofile` | everyone |
| `cogs/clash/clan.py` | `/nexclan`, `/nexaddclan` | `/nexaddclan`: admin |
| `cogs/clash/league.py` | `/nexleague [tag]` | everyone |
| `cogs/clash/battles.py` | `/nexbattles [tag] [type] [side]` | everyone |
| `cogs/clash/countdowns.py` | `/nexcountdowns` | admin or Manage Server |
| `cogs/admin/roles.py` | `/nexcopyperms <channel> <source> <target> [destination]` | admin |
| `cogs/admin/stickers.py` | `!nayteal` (reply) — clone a sticker | everyone (bot needs Manage Expressions) |
| `cogs/admin/forum_duplicator.py` | `/duplicate_forum <source>` | Manage Channels |
| `cogs/admin/clan_embeds.py` | `/nexclanembed edit\|list\|remove`, `/nexrules embed` | admin |

Admin gating is `utils.constants.is_admin()` (two hardcoded IDs). Booleans on
`/nexboard` and `/nexcountdowns` use Discord permissions instead, as noted.

## Persistence (`data/`)

All state is JSON, written by the owning cog, gitignored, and created on demand.
Never commit `data/`; never overwrite it from a local copy on the host.

| File | Owner | Shape |
|---|---|---|
| `linked_accounts.json` | `cogs/clash/player.py` | `{discord_id: ["#TAG", …]}` |
| `clan_tags.json` | `cogs/clash/clan.py` | `[{"tag": "#TAG", "name": "Name"}]` |
| `reminders.json` | `cogs/core/remind.py` | `{next_id, reminders: [{id, user_id, channel_id, text, fire_at, repeat, dm, message_id?}]}` |
| `todos.json` | `cogs/core/todo.py` | `{next_id, todos: [{id, user_id, text, priority, due, done, created}]}` |
| `todo_boards.json` | `cogs/core/todo_boards.py` | `{next_id, boards: [{id, guild_id, channel_id, message_id, title, role_id, created_by, created_at, next_item_id, items: [{id, text, done, done_by, done_at?, priority, due, added_by, created}]}]}` |
| `countdowns.json` | `cogs/clash/countdowns.py` | `{guild_id: {category_id, clans: {tag: {channel_id, name}}}}` |
| `clan_embeds.json` | `cogs/admin/_clan_embed_store.py` | `{clans: {name: {tag, description, requirements, webhook_url, channel_id, thread_id, message_id, last_updated, war_streak}}, index_embed: {channel_id, thread_id, message_id}}` |

Notes:

- `clan_tags.json` has three readers: `/nexclan` autocomplete (`clan.py`),
  `/nexcountdowns` (`countdowns.py`, tolerant parser for older shapes) and
  `clan_embeds.py` (`load_clan_tags()`, accepts list or dict shapes). The canonical
  writer is `/nexaddclan` — keep its list-of-dicts shape.
- Multi-user stores (`todo_boards.json`, `clan_embeds.json`) use an `asyncio.Lock`
  plus atomic write (`tempfile.mkstemp` → `os.replace`). Follow that pattern for
  any new shared store; single-user stores (`todos.json`, `reminders.json`) are
  simpler on purpose.
- Legacy files from the removed pipeline (`war_data.db`, `capture_status.json`,
  `roster_config.json`, `roster_state.json`, `custom_messages.json`) are orphaned
  and safe to delete on the host.

## `utils/`

| Module | Purpose |
|---|---|
| `constants.py` | `NEXUS_RED = 0xE8173A`, `ADMIN_IDS`, `is_admin(user_id)`. **The only admin gate.** |
| `emojis.py` | `EMOJI_IDS` (application emoji name → id) and `emoji(name)` → `<:name:id>`. Raises `KeyError` for unknown names. |
| `todo_helpers.py` | `parse_due`, `due_label`, `progress_bar`, `item_meta`, `parse_priority`, `PRIO_ORDER`, `PRIO_DOT` — shared by `/nextodo` and `/nexboard`. |
| `upload_emojis.py` | One-off CLI: `python -m utils.upload_emojis <folder>`. |
| `replace_emojis.py` | One-off CLI: `python -m utils.replace_emojis <folder> <name…>` (new IDs). |

Application emojis are uploaded once to the bot's application (not per-guild), so
the same IDs render in every server. `ANIMATED` names need the `a:` prefix — that's
handled inside `emoji()`.

## Conventions and gotchas

- **Never redefine `NEXUS_RED`.** Import it from `utils.constants` (all cogs do).
- **Never copy-paste admin IDs.** Use `is_admin()`.
- `emoji(name)` raises on an unknown name; wrap in `try/except KeyError` only where
  the name is dynamic (as `clan_embeds.py` does for TH/league emojis).
- **Interaction timing**: ack within 3 seconds. Defer (`interaction.response.defer`)
  before any multi-request work — `/nexprofile`, `/nexbattles` and `/nexleague`
  each fetch several players/groups.
- **`TextInput.value` is read-only**; set input content with `default=` when
  building the modal. Modal submissions can `edit_message` the message the modal
  was opened from (that's how `/nextodo`'s add/edit flow works).
- **`SelectOption.description` renders emoji mentions as raw text** — strip them
  if you put formatted meta there (see `todo.py`'s `re.sub(r"<a?:\w+:\d+>\s*", ...)`).
- **Parse `custom_id` in exactly one place.** `/nexboard`'s grammar is fixed at
  five colon-separated parts; add actions there rather than new prefixes.
- Cap user-facing collections: `MAX_LINKED = 25` accounts, `MAX_PER_USER = 25`
  reminders / 50 tasks, `MAX_BOARDS_PER_GUILD = 25`, `MAX_ITEMS = 100` per board,
  `PAGE_SIZE` 6–7. Reuse these instead of inventing new limits.
- Errors are user-facing strings with a status emoji (`nex_error`, `nex_warning`,
  `nex_info`, `nex_success`) — follow that pattern.
- Prefix-command errors are handled per-command (`@cmd.error`) or by the generic
  `on_command_error` logger in `main.py`, which only logs.
- `clan_embeds.py` finds/creates its webhook by the literal name **NAYTRO NEXUS**
  but posts messages as **Krewe Clash** (`WEBHOOK_NAME`) with a custom avatar.
  Change both strings together if the bot is rebranded.

## Permissions the bot needs

| Feature | Bot permission |
|---|---|
| `/nexcopyperms` | Manage Roles |
| `/nexclanembed`, `/nexrules` | Manage Webhooks (+ Send Messages in the target) |
| `/nexcountdowns` | Manage Channels, Manage Roles |
| `!nayteal` | Manage Expressions |
| `!nteal` | Manage Emojis |
| `/duplicate_forum` | Manage Channels |
| `/nexboard create` | View Channel, Send Messages in the target channel |

## Visual theme

Black / red / white.

- Accent: `NEXUS_RED` from `utils.constants`.
- Every Components V2 header starts with the logo, one emoji, replacing any
  decorative lead: `f"## {emoji('nn_nexus')} {title}"`.
- Progress bars are built from the `nex_bar_*` application emojis via
  `utils.todo_helpers.progress_bar()` — do **not** use literal `█`/`░` characters.
- No branding footer. The old `-# KREWE NEXUS` line is gone; footers exist only
  for real information (page counts, timestamps, active filters).
- Prefer stacked text rows / inline-code "pill" rows over tables; no current
  command renders a table.
- Three files don't follow this theme yet: `clan_embeds.py` (dark purple embeds),
  `countdowns.py`, and `emotes.py`'s results embed. Leave them or convert them —
  don't half-convert.

## Hosting (Google Cloud free-tier VM)

The bot runs on a Google Compute Engine free-tier VM (Linux). There is **full SSH
access**, so deploy and operate from the shell.

- **Python**: 3.10+ is required (the code uses `X | None` annotations; development
  runs 3.12). Debian 11 ships 3.9 and will fail on import — use Ubuntu 22.04+ /
  Debian 12, or install a newer Python.
- **Deploy**: `git pull` in the checkout, then `pip install -r requirements.txt`
  inside the virtualenv when dependencies change. `rsync` works too — exclude
  `data/`, `.env` and `__pycache__/`. Never overwrite `data/` or `.env` from a
  local copy.
- **Run it under systemd** so it survives crashes and reboots:

  ```ini
  [Unit]
  Description=KreweNexus Discord bot
  After=network-online.target
  Wants=network-online.target

  [Service]
  WorkingDirectory=/path/to/NexusBot
  EnvironmentFile=/path/to/NexusBot/.env
  ExecStart=/path/to/NexusBot/.venv/bin/python main.py
  Restart=on-failure
  RestartSec=5

  [Install]
  WantedBy=multi-user.target
  ```

  `sudo systemctl daemon-reload && sudo systemctl enable --now nexusbot`, then
  `journalctl -u nexusbot -f` for logs. A `tmux` session also works but won't
  survive a reboot.
- **CoC API key and IP whitelisting**: the key is bound to the VM's **external**
  IP. Reserve a static external IP, or re-whitelist the new address after every
  stop/start — otherwise all CoC calls return `403 accessDenied`. Local dev and
  the VM therefore need separate keys.
- **Firewall**: only inbound SSH (22) is needed; the bot is outbound-only
  (Discord gateway/REST, Supercell API).
- **State**: `data/` is the only thing worth backing up
  (`tar czf data-backup.tgz data`). It is gitignored and must never be committed.
- **CLI helpers** (`python -m utils.upload_emojis …`, `utils.replace_emojis`) can
  now be run over SSH. They mutate the live application, so treat them as
  production operations.
- Slash commands re-sync automatically on restart.

## Verifying a change

No tests. Two checks:

1. **Every cog imports** (this catches the silent-`COG FAIL` class of bug):

   ```bash
   python -B -c "import importlib, os; mods=[os.path.join(r,f).replace(os.sep,'.')[:-3] for r,_,fs in os.walk('cogs') for f in fs if f.endswith('.py') and not f.startswith('_')]; [importlib.import_module(m) for m in mods]; print(len(mods), 'cogs OK')"
   ```

2. **Start the bot** and confirm the startup report shows 16 loaded with no
   `COG FAIL` lines, then exercise the command. For interaction changes, test a
   restart (persistent views / raw `custom_id` dispatch must still work).

Current count: **16 public cog modules** (7 core, 5 clash, 4 admin). Update this
line and the file map when cogs are added or removed.
