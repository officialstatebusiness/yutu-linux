# AI coding on Yutu

Yutu is set up to work well with an AI coding assistant. The one it connects to is **Claude Code**,
Anthropic's coding assistant for the terminal (this integration is the only place
Yutu names it).

## How to use it

1. Press **SUPER + A** (or open **AI Code** from the app launcher).
   The first time, a terminal opens with `yutu-ai setup`. It explains what will happen and waits.
   Type `yes` to install. Nothing is downloaded or sent before that.
2. The first start opens your browser to sign in (a paid Claude plan or an Anthropic Console account).
3. After that, SUPER + A opens the assistant in `~/Projects`. Just ask in plain words, for example:
   - "make my desktop neon"
   - "set up a small project that renames my photos by date"
   - "why is my laptop loud?"

The assistant reads Yutu's own manual first, so it uses Yutu's safe tools: Moon Mirror for the look
(and saves your current look before changing it), a snapshot before any system change, no `sudo`
without asking, and it never turns security off.

| Command | What it does |
|---|---|
| `yutu-ai setup` | Explain, then (only after you type yes) install from Anthropic's site |
| `yutu-ai status` | Is it installed? Which version? Is the Yutu manual linked? |
| `yutu-ai here [FOLDER]` | Start the assistant in this folder (or a new window with `--window`) |
| `yutu-ai new NAME [--kind python\|web\|shell\|empty]` | New project in `~/Projects/NAME` with git and a starter file |
| `yutu-ai doctor` | Check the coding tools; prints the install command for missing ones (does not run it) |
| `yutu-ai link` / `unlink` | Turn the Yutu manual on / off for the assistant |
| `yutu-ai manual [--json]` | Show the manual the assistant reads |

## Why this is better than a plain system

- **A manual of safe commands.** `~/.config/yutu/ai/AGENTS.md` (plain) and `commands.json`
  (machine-readable) list Yutu's own commands, what each changes, whether it needs root, and how to
  undo it. `yutu-ai link` imports the manual into the assistant's user instructions
  (`~/.claude/CLAUDE.md`), so every session starts with it. Other assistants that read `AGENTS.md`
  files can be pointed at the same file.
- **Everything has an undo.** Looks: `moonmirror save` / `use`. Tuning: `gongfu --revert --apply`.
  System: Pu-erh (snapper) snapshots, also taken by `tieguanyin` around every update.
  Projects: git from the first minute.
- **Projects ready for AI.** `yutu-ai new` adds an `AGENTS.md` with the project's rules and a
  `CLAUDE.md` that imports it.
- **No background cost.** `yutu-ai` is a one-shot program. Nothing runs unless you start it.

## Legal and privacy

- Yutu does **not** include or redistribute the assistant. `yutu-ai setup` runs Anthropic's official
  installer, unchanged, from Anthropic's site, as your own user, after you type yes.
  - Install command documented by Anthropic (checked 15 Dec 2026):
    `curl -fsSL https://claude.ai/install.sh | bash`
    Source: https://code.claude.com/docs/en/setup
  - Yutu downloads the same script to a temporary file and then runs it with bash (so a broken
    download never runs half a script). It installs to `~/.local/bin/claude` and
    `~/.local/share/claude/versions/` and updates itself.
- Your Anthropic account, terms and plan are between you and Anthropic.
- What you type into the assistant and the files it reads are sent to Anthropic to be answered.
  Yutu sends nothing itself.
- User instructions file and import syntax: https://code.claude.com/docs/en/memory
- Remove: `rm -f ~/.local/bin/claude; rm -rf ~/.local/share/claude; yutu-ai unlink`
  (and `rm -rf ~/.claude ~/.claude.json` to delete its settings and history).

## For the integrator

Files (all new):

| Source | Goes to | Staged by |
|---|---|---|
| `tea/bin/yutu-ai` | `/usr/local/bin/yutu-ai` | existing `stage tea/bin` |
| `desktop/full-moon/skel/.config/yutu/ai/AGENTS.md`, `commands.json` | `/etc/skel/.config/yutu/ai/` | existing `stage skel` |
| `desktop/moon-mirror/share/applications/org.yutu.AiCode.desktop` | `/usr/local/share/applications/` | existing `stage $MM/share/applications` |
| `tea/tests/test_yutu_ai.py` | not shipped | - |

`yutu-ai` copies the manual from `/etc/skel/.config/yutu/ai` into the user's config when it is missing
(users made before the skel had it), so no extra staging is needed.

Keybind for the desktop's config file `desktop/full-moon/skel/.config/hypr/hyprland.lua` (SUPER + A is free):

```lua
hl.bind(mainMod .. " + A", hl.dsp.exec_cmd("yutu-ai here --window"))
```

Packages for a coding OS (all official repositories; checked in the official package lists 15 Dec 2026):

| Package | Repo | Why |
|---|---|---|
| `git` | extra | Version control; the assistant shows and undoes changes with it; `yutu-ai new` uses it |
| `base-devel` | core | gcc, make, pkgconf and friends to build programs and community-built packages |
| `python` | core | Already shipped (Moon Mirror); venv is built in |
| `curl` | core | Already in the base system; the official installer needs it |
| `ripgrep` | extra | Fast code search; the assistant and editors use it |
| `fd` | extra | Fast file finder |
| `jq` | extra | Read and edit JSON from the command line |
| `github-cli` | extra | `gh`: clone, pull requests, sign in to a code-hosting site |
| `code` | extra | Open-source build of a popular graphical code editor |
| `uv` (optional) | extra | Fast environments and packages for `python` projects |
| `nodejs` | extra | **Not needed**: the assistant is a native program. Add only for web projects that need it |

Nothing needs to run at first boot: `yutu-ai setup` links the manual when the user installs the
assistant. No new Moon Mirror look keys and nothing for `look.DROPPABLE` (no visual effect, no
background process).

## What was checked and what was not

- Unit tests: `python3 tea/tests/test_yutu_ai.py` (fake HOME; the real installer is never run).
- Not checked: nothing has run on a real Yutu computer or in the Yutu VM yet; the real installer, the sign-in, the
  terminal window from SUPER + A, and `foot`/`alacritty` fallbacks are untested there.
