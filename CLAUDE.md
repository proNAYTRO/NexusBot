# CLAUDE.md

Guidance for agents working in this repo.

## What this is

KreweNexus is a general-purpose Discord bot: Clash of Clans lookups (player linking,
clan/league/battle views, base-pack posting) plus everyday server utilities (reminders,
to-dos, shared role-editable boards, emoji/sticker stealing, forum cloning,
role-permission copying, clan showcase embeds).

**There is no database and no background capture pipeline.** The SQLite war-capture
system, the CWL pipeline, roster allocation, `/nexstats`, and the Nexdle card-trading
feature were all removed. `utils/db.py` no longer exists — do not add imports to it,
to `cogs.cwl`, to ClashKing, or to `utils.roster_*`.

Everything persists as JSON under `data/` (gitignored, created on demand).

## Running

```
pip install -r requirements.txt
python main.py
```

Requires a `.env` with:
- `BOT_TOKEN` — Discord bot token
- `COC_API_KEY` — CoC developer API key (caller IP must be whitelisted)

There is no test suite. Verify a change by starting the bot and watching the cog
load report, then exercising the command in Discord.

## Architecture

### Cog loading

`main.py` walks `cogs/` and loads every `.py` file whose name doesn't start with `_`
as a discord.py extension. There are no `__init__.py` files (namespace packages).
A cog that fails to import is logged as `COG FAIL` and startup continues — **always
read the startup log after a refactor**, because a broken import silently removes a
command instead of crashing the bot.

Adding a command needs no registration: drop the file in `cogs/<group>/`.

### Startup sync

On ready, `main.py` re-syncs the full global slash-command set via
`bulk_upsert_global_commands`, preserving any existing type-4 entry-point command.
Consequence: deleting a command removes it from Discord on the next restart
automatically, and renames propagate without extra steps.

### Command types

- `@app_commands.command` — slash commands (most of the bot).
- `@commands.command` — prefix commands, prefix `!` (`!nteal`, `!nayteal`).

### UI conventions

Most commands use **Components V2** (`discord.ui.LayoutView` + `Container` /
`TextDisplay` / `Section` / `Separator` / `MediaGallery` / `ActionRow`, discord.py
`>= 2.6`). Standard shape:

```python
view = discord.ui.LayoutView(timeout=None)
container = discord.ui.Container(accent_color=NEXUS_RED)
container.add_item(discord.ui.TextDisplay(f"## {emoji('nn_nexus')} Title\nbody"))
view.add_item(container)
```

A message sent with a `LayoutView` gets the permanent `IS_COMPONENTS_V2` flag, so
every later edit to that message must also pass a `LayoutView` — never
`content=`/`embed=`. That's why paginated flows define separate view classes
(e.g. `cogs/clash/bases.py`'s review → posted → summary layouts).

Two files still use classic `Embed`+`View` and are the known style outliers:
`cogs/admin/clan_embeds.py` (dark-purple embeds) and `cogs/clash/countdowns.py`.
Converting them to Components V2 is an open, optional cleanup.

### Interactive view patterns

- **In-place re-render**: one `Container` is rebuilt by `render()` and the view is
  re-sent with `interaction.edit_message(view=self)` — used by `/nexprofile`
  (account switcher), `/nexleague`, `/nexbattles`, `/nexhelp`.
- **Persistent views**: only `cogs/clash/countdowns.py` needs one. It registers its
  select menu with `bot.add_view(...)` in `cog_load` so old panels keep working
  after a restart.
- **Raw component dispatch**: `/nexboard` registers no view at all. Buttons carry
  `custom_id="nexboard:{board_id}:{action}:{arg}:{page}"` and a cog-level
  `on_interaction` listener parses them, mutates the JSON store and re-renders the
  message. That's what lets a public board survive restarts and scale to any number
  of boards without `add_view`. Paging is read-only and open to everyone; mutations
  require the board's role, its creator, or an admin.
- **Link buttons** (`ButtonStyle.link`) carry no `custom_id`, so posted **Copy
  Layout** / **Copy Army** buttons never expire.

## Commands

| File | Commands |
|---|---|
| `cogs/core/general.py` | `/nexping`, `/nexbotinfo`, `/nexserverinfo`, `/nexuserinfo`, `/nexavatar` |
| `cogs/core/nexhelp.py` | `/nexhelp` — category-paged command reference |
| `cogs/core/nexemoji.py` | `/nexemoji` *(admin)* — browse application emojis |
| `cogs/core/emotes.py` | `!nteal` (reply) — steal every custom emote in a message (needs Manage Emojis) |
| `cogs/core/remind.py` | `/nexremind`, `/nexreminders` + a natural-language `on_message` listener ("remind me in 2h to …") |
| `cogs/core/todo.py` | `/nextodo` — interactive checklist, quick-add, share snapshot |
| `cogs/core/todo_boards.py` | `/nexboard create\|list\|delete\|repost` (Manage Server) — shared board a role can edit |
| `cogs/clash/player.py` | `/nexlink`, `/nexunlink`, `/nexprofile` — account linking + profile card |
| `cogs/clash/clan.py` | `/nexclan`, `/nexaddclan` *(admin)* — clan lookup, saved-clan list |
| `cogs/clash/league.py` | `/nexleague` — weekly Ranked group standing |
| `cogs/clash/battles.py` | `/nexbattles` — last 50 battles, Copy Army per entry |
| `cogs/clash/bases.py` | `/nexbasepost` *(admin)* — seller PDF → base posts with Copy Layout |
| `cogs/clash/countdowns.py` | `/nexcountdowns` *(admin or Manage Server)* — war-timer voice channels |
| `cogs/admin/roles.py` | `/nexcopyperms` *(admin)* — clone a role's channel overwrite |
| `cogs/admin/stickers.py` | `!nayteal` (reply) — clone a sticker (needs Manage Expressions) |
| `cogs/admin/forum_duplicator.py` | `/duplicate_forum` (needs Manage Channels) |
| `cogs/admin/clan_embeds.py` | `/nexclanembed edit\|list\|remove`, `/nexrules embed` *(admin)* — webhook clan showcases + index embed |

## Persistence (`data/`)

| File | Owner | Shape |
|---|---|---|
| `linked_accounts.json` | `cogs/clash/player.py` | `{discord_id: [tag, …]}` (max 25/user) |
| `clan_tags.json` | `cogs/clash/clan.py` | `[{"tag": "#…", "name": "…"}]` |
| `reminders.json` | `cogs/core/remind.py` | `{next_id, reminders: […]}` |
| `todos.json` | `cogs/core/todo.py` | `{next_id, todos: […]}` |
| `todo_boards.json` | `cogs/core/todo_boards.py` | `{next_id, boards: [{id, guild_id, channel_id, message_id, title, role_id, created_by, next_item_id, items: […]}]}` — atomic writes |
| `countdowns.json` | `cogs/clash/countdowns.py` | `{guild_id: {category_id, clans: {tag: {channel_id, name}}}}` |
| `clan_embeds.json` | `cogs/admin/_clan_embed_store.py` | `{clans: {name: {…}}, index_embed: {…}}` — atomic writes |

`clan_tags.json` is read by three cogs: `/nexclan` autocomplete (`clan.py`),
`/nexcountdowns` (`countdowns.py`, tolerant parser for older shapes), and
`clan_embeds.py` (`load_clan_tags()`, accepts list or dict shapes). Keep
`/nexaddclan`'s written list shape as the canonical one.

Legacy files from the removed pipeline (`war_data.db`, `capture_status.json`,
`roster_config.json`, `roster_state.json`, `custom_messages.json`) are orphaned and
safe to delete on the host.

## `utils/` (cog-free, importable by cogs, never imports from `cogs/`)

- `constants.py` — `NEXUS_RED`, `ADMIN_IDS`, `is_admin(id)`. **The one place to
  change admin gating.** Every admin command uses `is_admin`.
- `emojis.py` — application-emoji IDs (`EMOJI_IDS`) and `emoji(name)` →
  `<:name:id>`. Uploaded once as *application* emojis (usable in any server);
  `ANIMATED` names need the `a:` prefix.
- `todo_helpers.py` — shared due-date/priority parsing, progress bar and row
  rendering for `/nextodo` + `/nexboard`, so both lists behave identically.
- `base_pdf.py` — PyMuPDF extraction of base screenshots + `OpenLayout` links +
  captions from seller PDFs. Offline probe:
  `python -m utils.base_pdf <file.pdf> [--dump=DIR]`.
- `upload_emojis.py` — one-off CLI: `python -m utils.upload_emojis <folder>`.
- `replace_emojis.py` — one-off CLI: delete + re-upload named emojis (new IDs).

## Key constraints

- **Admin gating**: `utils.constants.is_admin()` (two hardcoded user IDs). Exceptions:
  `/duplicate_forum` gates on **Manage Channels**, `!nteal` on **Manage Emojis**,
  `/nexcountdowns` also allows **Manage Server**, and `!nayteal` is open to everyone
  (the *bot* needs **Manage Expressions**).
- All API calls are async (`aiohttp`); keep any new data-fetching code async.
- The CoC API key is IP-whitelisted — local dev and the host need separate keys.
- CoC tags must be URL-encoded (`#` → `%23`) and are always normalised to
  `#UPPERCASE`.
- `docs/coc_api_reference.md` is the live-surveyed map of every CoC endpoint
  (including undocumented fields and hard limits). Check it before assuming the API
  can or can't provide something.
- Bot permissions needed: Manage Roles (copyperms), Manage Webhooks (clan embeds),
  Manage Channels + Manage Roles (countdowns), Manage Expressions (stickers),
  Manage Emojis (!nteal), Manage Channels (forum cloning).

## Visual theme

Black / red / white:
- Accent colour: `NEXUS_RED = 0xE8173A` (from `utils.constants`).
- Every Components V2 header starts with the logo:
  `f"## {emoji('nn_nexus')} {title}"` — one emoji, replacing any decorative lead.
- Progress bars: `█` filled, `░` empty, in a code block.
- No branding footer line — don't add `-# KREWE NEXUS`; footers only carry real
  information (page counts, timestamps).
- Prefer Discord embed fields / stacked text rows over tables.

## Hosting (Wispbyte / Pterodactyl)

- Sync code via SFTP; **exclude** `data/`, `.env`, `__pycache__/`.
- `pip install -r requirements.txt` on the host after dependency changes
  (`PyMuPDF` is a prebuilt wheel — `/nexbasepost` won't import without it).
- The host has **no shell access** — only SFTP. Anything meant to run against live
  data must be an in-Discord command, not a CLI script.
- `data/` is host-owned state; never overwrite it from a local copy.
