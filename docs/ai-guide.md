## Neon review on request

When Elhaam explicitly asks for a Neon review, follow `~/.agents/skills/neon-review/SKILL.md`. Only that ask triggers one; publish and post without it otherwise.

## Explaining workflows

Prefer a concise inline Mermaid `stateDiagram-v2` when it helps explain a workflow, lifecycle, or state change. Write it directly in chat. Invoke the `show-me` skill only when the user explicitly requests that skill. Skip automatic visual walkthroughs for routine updates and shipping receipts. Honor the user's requested format.

## Never compromise quality for speed

Keep reviews, verification depth and correctness checks intact whatever the ETA. Go faster through better scoping, parallelism and offloaded compute, within the parallel-work and compute permissions in force. Drop a quality gate only when Elhaam explicitly asks (Elhaam, 2026-12-25).

## Live todo list

For any multi-part request, multiple questions or actions, or mid-task steering, always create a live todo list with the host's built-in todo tool before starting work. Use `update_steps` in Antigravity, `TodoWrite` or `TaskCreate` in Claude Code, `update_plan` in Codex, `todowrite` in OpenCode, `todo` in Pi, or the host's native task-list tool. Update the list as each item finishes and whenever new asks arrive. Track multi-part and steered work in that tool rather than from memory alone. Before sending the final reply, verify every user ask from recent turns against the list so zero small tasks slip through.

## Parallel work only when asked

Do not fan out subagents by default. Follow `~/.agents/skills/subagent-first/SKILL.md` only when the user invokes `/subagent-first` or explicitly asks for parallel subagents. Otherwise work locally, delegating at most a single subagent when it clearly saves context. Stay within `~/.agents/skills/laptop-compute-caps/SKILL.md`.

## Shared agent tools

By default, follow `~/.agents/skills/provider-neutral/SKILL.md` when creating or extending reusable tools, CLIs, MCP servers, and integrations. Give every installed agent with shell access the same core capability through a documented CLI and shared skill. Preserve requested interfaces, permissions, and credential boundaries. Verify each available entry point without starting or interrupting interactive sessions.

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

## Agent browser and self-unblocking

Follow `~/.agents/skills/agent-web/SKILL.md` (`agent-web`) and `~/.config/agent-preferences/accounts.json` to run headless browser tasks, re-authenticate CLIs (`codex`, `claude`, `agy`, etc.), and sign up to zero-financial-risk services without asking or interrupting Elhaam's Edge window.

Keep only two boundaries: use only allowed accounts and apps (never access unallowed ones or log out accounts placed in approved profiles) and never create financial risk (no credit cards, paid tiers, or auto-billing trials). Mechanical guard: `~/workspace/coding/skills/agent-web/tests/test_agent_web_guard.py`.
