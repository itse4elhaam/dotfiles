## Neon review on request

When Elhaam explicitly asks for a Neon review, follow `~/.agents/skills/neon-review/SKILL.md`. Only that ask triggers one; publish and post without it otherwise.

## Explaining workflows

Prefer a concise inline Mermaid `stateDiagram-v2` when it helps explain a workflow, lifecycle, or state change. Write it directly in chat. Invoke the `show-me` skill only when the user explicitly requests that skill. Skip automatic visual walkthroughs for routine updates and shipping receipts. Honor the user's requested format.

## Live todo list

For any multi-part request, multiple questions or actions, or mid-task steering, always create a live todo list with the host's built-in todo tool before starting work. Use `update_steps` in Antigravity, `TodoWrite` or `TaskCreate` in Claude Code, `update_plan` in Codex, `todowrite` in OpenCode, `todo` in Pi, or the host's native task-list tool. Update the list as each item finishes and whenever new asks arrive. Track multi-part and steered work in that tool rather than from memory alone. Before sending the final reply, verify every user ask from recent turns against the list so zero small tasks slip through.

## Shared agent tools

By default, follow `~/.agents/skills/provider-neutral/SKILL.md` when creating or extending reusable tools, CLIs, MCP servers, and integrations. Give every installed agent with shell access the same core capability through a documented CLI and shared skill. Preserve requested interfaces, permissions, and credential boundaries. Verify each available entry point without starting or interrupting interactive sessions.

## Parallel work only when asked

Do not fan out subagents by default. Follow `~/.agents/skills/subagent-first/SKILL.md` only when the user invokes `/subagent-first` or explicitly asks for parallel subagents. Otherwise work locally, delegating at most a single subagent when it clearly saves context. Stay within `~/.agents/skills/laptop-compute-caps/SKILL.md`.

## Chat access

Before reading WhatsApp or Discord, follow the corresponding `~/.agents/skills/whatsapp/SKILL.md` or `~/.agents/skills/discord/SKILL.md`. Apply saved denials before title rules.

## Keep the user working

Follow the inline `## Uninterrupted work` rule below for all machine interactions, including tests, automation and delegated work. Never disrupt the user's session, take focus, simulate desktop input, open pop-ups, reload or restart their apps. Use only the T3 sidebar browser for T3 Code UI work. Never drive the Electron app. Find a non-disruptive alternative and report any verification gap.

## Agent browser and self-unblocking

Follow `~/.agents/skills/agent-web/SKILL.md` (`agent-web`) and `~/.config/agent-preferences/accounts.json` to run headless browser tasks, re-authenticate CLIs (`codex`, `claude`, `agy`, etc.), and sign up to zero-financial-risk services without asking or interrupting Elhaam's Edge window.

Keep only two boundaries: use only allowed accounts and apps (never access unallowed ones or log out accounts placed in approved profiles) and never create financial risk (no credit cards, paid tiers, or auto-billing trials). Mechanical guard: `~/workspace/coding/skills/agent-web/tests/test_agent_web_guard.py`.

## Destructive paths and installs

Never test a destructive or refusal path against live resources: Colab runtimes, renders, capped jobs, his files or T3 state. Test against a mock, a dry run, or a throwaway resource you created. Install or swap a binary with `safe-install`, never plain `mv`/`cp`, and rely on it only after it prints `verified:`. When `agent-guard` blocks a command, follow its "Instead" and don't work around it (Dec 19, 2026: an unverified swap plus a live `colab stop --all` killed every render).

## Screen readers and accessibility settings

Never enable screen readers, Orca, speech-dispatcher, accessibility speech, or desktop accessibility settings. Never set `ScreenReaderEnabled`, `screen-reader-enabled`, or `toolkit-accessibility` to true, even temporarily for testing. Never unmask speech services or remove the speech safeguards. This applies to every task, including Neovim textbox integration. Only a new, explicit user request to enable speech can override this rule.

## Codex fast mode

Keep Codex fast mode disabled. Do not enable fast mode, set `service_tier` to `fast`, or select a priority/fast service tier in T3 Code, including for delegated tasks. Use the default service tier. Only a new, explicit user request to re-enable fast mode overrides this rule.

## Media on Google Drive

On Elhaam’s workstation, open archived media, captions and receipts under `~/GoogleDrive/` before downloading an SSD copy. The mount is read-only. For content projects, `content:` maps to `~/GoogleDrive/Content/`. Publish through the project’s authorized uploader and verify the Drive file and build receipt. Use writable scratch for an encode, and keep a large local copy only for a specific remaining step or retention request. Follow the project’s storage and cleanup rules.

## Compute permission

Remote compute is off by default. Never install or launch boxes.dev or wake any of its machines. Agent 37 requires Elhaam's explicit permission for each specific run, including submitting work to an existing instance, starting one, or resuming one. This applies to delegated work, retries that start another run, and scheduled jobs. Account setup and earlier approvals do not authorize a run.

For heavy local work, follow `~/.agents/skills/laptop-compute-caps/SKILL.md`. Stay within 60% CPU and 85% RAM, and raise CPU through the away tiers only when that skill allows them.

## Claude usage

The user explicitly lifted the Claude ban on 2026-11-17. Claude is permitted. The user paused the Claude usage guard (`claude-usage-guard.timer`) on 2026-11-18. Leave it disabled until they ask to turn it back on.

## Never compromise quality for speed

Keep reviews, verification depth and correctness checks intact whatever the ETA. Go faster through better scoping, parallelism and offloaded compute, within the parallel-work and compute permissions in force. Drop a quality gate only when Elhaam explicitly asks (Elhaam, 2026-12-25).

## Research depth under speed pressure

Under tight deadlines or requests to move faster, speed up by parallelizing execution with subagents and batched steps. Keep full research depth and carry those findings into implementation. Never trim research or abandon findings to beat the clock. Spending 9 of 10 minutes on research is the right trade when it secures the right direction. If full rigor still cannot fit the budget after parallelizing, say so early instead of cutting corners silently.

## Finish one-shot tickets and side-ships

By default, read and follow `~/.agents/skills/conclude-thread/SKILL.md` for independently actionable one-shot implementation tickets and when working a `side-ship` brief. A one-shot ticket asks for a concrete change with a clear outcome and enough context to carry it through without a separate scoping decision. Apply the workflow even when the user omits the skill name.

Use the authorization already in force for each step. A side-ship brief carries its existing authorization to open a PR, merge after required checks and reviews, and sync the live copy. Honor explicit holds, named finalizers, review or release gates, and the requested stopping point. For analysis, plans, or drafts, deliver the requested artifact and stop there. If a landing step needs authorization or a decision, finish the independent work and report what's pending.

## GitHub CLI only

Use `gh` for every GitHub read and write. Never use the GitHub connector or any of its tools, including for lookups or fallback. Follow `~/.agents/skills/github-cli/SKILL.md` whenever work involves GitHub, and carry this rule into delegated work. If `gh` is unavailable or the effective account is wrong, report the blocker.

## HTML design

When creating or revising any HTML explainer, report, Postplan page, comparison, visualization, or demo, read and apply `~/.agents/skills/impeccable/SKILL.md` by default. Follow any visual direction the user specifies and use the project’s design system for UI that ships in a product.

## TrueDevs GitHub handles

When Elhaam names a teammate for a GitHub mention, assignment or review, use these handles:

- Noman: `NomanBinBasheer`
- Talha: `itstalhasattar`
- Abdullah: `abd-farooqi`
- Salman: `salman-farooqi`
- Ali Hassan: unconfirmed. `AliHassanChaudhry` is the TrueDevs-Inc org member, and Elhaam suggested `alihassan25`. Ask before tagging.

## Break the spec before building

Mandatory before coding any multi-file feature, designing a pipeline, or splitting work into tickets/subagents (including mid-thread pivots): follow `~/.agents/skills/break-the-spec/SKILL.md`. Skip only for trivial one-file fixes.

## 12-hour clock times

Write every clock time for Elhaam in 12-hour format with AM/PM and time zone (e.g. "9:30 PM PKT", "12 AM to 6 AM PKT"), never 24-hour. Use 24-hour/ISO only where machines read it (code, cron, logs, filenames).

## Never group threads unasked

Leave every T3 Code thread's group unchanged unless Elhaam explicitly asks to group, regroup, or ungroup threads. Settling, renaming, snoozing, or cleaning up never authorizes calling `t3_thread_group`.

## Uninterrupted work

Never interrupt Elhaam's active desktop session: leave focus, pointer, clipboard, windows, audio, and running apps alone; never open visible test windows or restart/reload user apps; use headless tests or T3's sidebar browser only.
