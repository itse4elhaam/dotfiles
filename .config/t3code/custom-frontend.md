# Patched T3 frontend

T3's desktop app can load its web UI from a build folder (**View → Use Custom
Frontend…**, tap Alt to show the menu). The folder used here is:

```text
~/.local/share/t3code-frontend/current
```

It is built from the `patches` branch of
[itse4elhaam/t3code](https://github.com/itse4elhaam/t3code/tree/patches), rebased
onto the release tag of the installed AppImage. It carries two changes:

- **Italics:** the rich text composer keeps formatted text formatted while the
  caret is in it, so Ctrl+I and Ctrl+B never show `*` markers.
- **Vim mode** in the composer, off until you turn it on in **Settings → Chat →
  Vim mode**. It starts each draft in insert mode, so typing and Enter-to-send
  work as before. Defaults from `~/.config/nvim` are built in (Space leader, j/k by screen
  line, insert Ctrl+E/H/L, `clipboard=unnamedplus`), and **Vim mappings** below
  the switch takes extra vimrc lines. Ctrl+R stays View → Reload, so redo is `U`.
  The setting is kept in the window's local storage, not `client-settings.json`.

The desktop side, servers and agents stay on the installed release.

## Set up once

1. `~/dotfiles/scripts/install-t3-frontend-sync` links `t3-frontend-sync` into
   `~/.local/bin` and enables a daily user timer.
2. In T3: **View → Use Custom Frontend…**, paste the path above, choose
   **Trust and Use**. The window reloads once.

**View → Restore Bundled Frontend** switches back at any time, even if the
custom page is blank. The load error page and crash screen also offer **Use
bundled frontend**.

## How it stays in sync

```text
daily timer ──> installed AppImage version changed?
                 └─ no: try a pending swap, stop
                 └─ yes: rebase patches onto v<version>
                          ├─ conflict ─────────────┐
                          └─ tests + build in RAM  │
                               ├─ fail ────────────┤──> keep last good build,
                               └─ pass: staged     │    notify once per version
                                    └─ swap into current when T3 is closed
```

- The version comes from the AppImage's embedded `t3code.desktop`, read with
  `unsquashfs`. T3 is never run.
- Builds run in `/dev/shm` through laptop-compute-caps' `capped.sh`, including
  the package store and the test browser. Only the finished `dist` (about
  290 MB, mostly lazy-loaded language and viewer assets) is written to disk,
  plus one `previous/` copy for rollback.
- T3 reloads its window whenever the folder it uses changes. So a new build waits
  in `staged/` and replaces `current/` only while T3 is closed or not using it.
  The `t3` launcher does that swap just before it opens T3.
- If T3 updates and restarts itself while a matching build waits in `staged/`,
  one notification asks for a quit and reopen.
- The previous build stays in `previous/`. To roll back by hand, close T3 and
  swap the two folders.

`t3-frontend-sync status` shows the installed, running, current and staged
versions. Build logs are in `~/.local/share/t3code-frontend/logs/`.

## Changing the patch

Work in `~/.local/share/t3code-frontend/src` on `patches`, commit, then run
`t3-frontend-sync run --force`. The script pushes the branch to the fork after a
good build. Keep patches small: `composer-markdown-source.ts` changes often
upstream, and each conflict stops the daily rebuild until it is resolved.
