# User unit drop-ins

Drop-ins for user units whose main unit file is generated or owned elsewhere. `./install` links each `<unit>.d/*.conf` into `~/.config/systemd/user/<unit>.d/` and runs `systemctl --user daemon-reload`.

- `io-cap.conf` caps a heavy background unit's disk writes at 40 MB/s on every layer under `/`. Lag on this laptop comes from disk writes, and only cgroup `io.max` throttles them. See `~/.agents/skills/laptop-compute-caps/SKILL.md` ("Cap a background unit").
  - `untangle-archive`: main unit written by `untangle/scripts/setup-archive.sh`.
  - `content-git-sync`: main unit installed by hand.
  - `content-dashboard`: main unit rendered from `content/docs/video-dashboard/systemd/`.
  - `papa-nov21-youtube-delivery`: render-and-upload job, main unit installed by its build. Disabled as of 18 Dec 2026; the cap applies if it is started again.

`t3-archive` carries the same cap in its own unit file in the t3-archive repo.

Dictation priority (`apps/dictation-priority/install` runs `./install`):

- `desktop-dictation.service.d/priority.conf` moves dictation into `dictation.slice` (CPUWeight 1000) on its next start.
- `app-t3code-agents.slice.d/low-priority.conf` drops T3 Code agents to CPUWeight 30.
