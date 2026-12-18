## Keep the user working

Follow `~/.agents/skills/uninterrupted-work/SKILL.md` for all machine interactions, including tests, automation and delegated work. Never disrupt the user's session, take focus, simulate desktop input, open pop-ups, reload or restart their apps. Use only the T3 sidebar browser for T3 Code UI work. Never drive the Electron app. Find a non-disruptive alternative and report any verification gap.

# PROJECT KNOWLEDGE BASE

**Generated:** 2026-01-07
**Context:** Dotfiles & Dev Environment

## OVERVIEW
Personal configuration management using `stow` for symlinks. Includes dev setup scripts (`dev-setup/`), shell configs, and extensive OpenCode customizations (`.config/opencode/`).

## STRUCTURE
```
./
├── dev-setup/     # Setup scripts & runner (idempotent)
├── scripts/       # Standalone utility scripts
├── docs/          # Documentation (AI guide, etc)
├── .config/       # Application configurations
│   └── opencode/  # AI Agents, Commands, Context
└── .stow-local-ignore
```

## WHERE TO LOOK
| Task | Location | Notes |
|------|----------|-------|
| **System Setup** | `dev-setup/run.sh` | Main entry point |
| **Setup Scripts** | `dev-setup/runs/` | Individual setup units |
| **AI Agents** | `.config/opencode/agent/` | Custom agent defs |
| **AI Commands** | `.config/opencode/command/` | Slash commands |
| **Shell Config** | `.bashrc`, `.zshrc` | Root level dotfiles |

## CODE MAP
| Symbol | Type | Location | Role |
|--------|------|----------|------|
| `run.sh` | Script | `dev-setup/run.sh` | Orchestrates setup scripts |
| `execute` | Func | `dev-setup/run.sh` | Wrapper for dry-run support |
| `opencode.json` | Config | `.config/opencode/` | Main AI config |

## CONVENTIONS
- **Shell**: `#!/bin/bash`, `set -euo pipefail`, `snake_case` vars.
- **Git**: Conventional Commits (`feat`, `fix`, `chore`).
- **Safety**: Always quote variables `"$var"`. Use `[[ ]]` tests.
- **Idempotency**: Setup scripts must be safe to re-run.

## COMMANDS
```bash
# Run all setup scripts
./dev-setup/run.sh

# Run specific setup (grep filter)
./dev-setup/run.sh basic

# Lint scripts
shellcheck **/*.sh

# Commit with AI review
/commit
```

## NOTES
- **Stow**: Root files are symlinked to `$HOME`.
- **OpenCode**: Custom agents stored in `.config/opencode` override defaults.

## Screen readers and accessibility settings

Never enable screen readers, Orca, speech-dispatcher, accessibility speech, or desktop accessibility settings. Never set `ScreenReaderEnabled`, `screen-reader-enabled`, or `toolkit-accessibility` to true, even temporarily for testing. Never unmask speech services or remove the speech safeguards. This applies to every task, including Neovim textbox integration. Only a new, explicit user request to enable speech can override this rule.

## T3 Code UI changes

For T3 Code UI bugs and styling changes, open the running app in T3 Code's
browser and reproduce the reported behavior before editing. Exercise the
interaction yourself and verify the fix there afterward. Match the reported
viewport, zoom, panel mode, and window-controls overlay state when relevant;
a wide browser view can miss a desktop bug in the narrower sheet layout.
Keep the durable theme CSS and helpers in this dotfiles checkout.

## Desktop notifications

Do Not Disturb must win over every notification. Call bare `notify-send`: `scripts/notify-send` is linked as `~/.local/bin/notify-send` (by `dev-setup/runs/notify-dnd.sh`) and downgrades critical urgency and drops sounds while DND is on. Don't call libnotify or the `org.freedesktop.Notifications` D-Bus API with critical urgency directly, since that bypasses the shim and GNOME shows critical banners even in DND.
