## Neon review before publication

Follow `~/.agents/skills/neon-review/SKILL.md` before uploading, updating, or publishing any Postplan, including draft uploads and pages Antigravity Neon wrote. Follow it for other reader-facing prose too, unless Antigravity Neon wrote the entire final text. Outside Postplan, internal notes, routine progress updates, operational receipts, and the review itself are exempt.

Keep each draft private until a separate, fresh Antigravity Neon review gives it at least 9.5/10 for readability and at least 9.5/10 for comprehension. Never score your own work, even when running on Neon. Repeat Neon review after any edit.

## Explaining workflows

Prefer a concise inline Mermaid `stateDiagram-v2` when it helps explain a workflow, lifecycle, or state change. Write it directly in chat. Invoke the `show-me` skill only when the user explicitly requests that skill. Skip automatic visual walkthroughs for routine updates and shipping receipts. Honor the user's requested format.

## Live todo list

For any multi-part request, multiple questions or actions, or mid-task steering, always create a live todo list with the host's built-in todo tool before starting work. Use `update_steps` in Antigravity, `TodoWrite` or `TaskCreate` in Claude Code, `update_plan` in Codex, `todowrite` in OpenCode, `todo` in Pi, or the host's native task-list tool. Update the list as each item finishes and whenever new asks arrive. Track multi-part and steered work in that tool rather than from memory alone. Before sending the final reply, verify every user ask from recent turns against the list so zero small tasks slip through.

## Parallel work by default

As the parent, follow `~/.agents/skills/subagent-first/SKILL.md` by default. Launch multiple subagents as soon as independent work is ready, without waiting for a prompt. Reassess when workers finish, dependencies clear or a long wait begins. Use available capacity within `~/.agents/skills/laptop-compute-caps/SKILL.md` across the whole team. Own decisions, integration and verification. Keep trivial or strictly dependent work local.

## Shared agent tools

By default, follow `~/.agents/skills/provider-neutral/SKILL.md` when creating or extending reusable tools, CLIs, MCP servers, and integrations. Give every installed agent with shell access the same core capability through a documented CLI and shared skill. Preserve requested interfaces, permissions, and credential boundaries. Verify each available entry point without starting or interrupting interactive sessions.

## Keep the user working

For all machine interactions, including tests, automation and delegated work, never disrupt the user's session, take focus, simulate desktop input, open pop-ups, reload or restart their apps. Use only the T3 sidebar browser for T3 Code UI work. Never drive the Electron app. Find a non-disruptive alternative and report any verification gap.

## Agent browser and self-unblocking

Follow `~/.agents/skills/agent-web/SKILL.md` (`agent-web`) and `~/.config/agent-preferences/accounts.json` to run headless browser tasks, re-authenticate CLIs (`codex`, `claude`, `agy`, etc.), and sign up to zero-financial-risk services without asking or interrupting Elhaam's Edge window.

Keep only two boundaries: use only allowed accounts and apps (never access unallowed ones or log out accounts placed in approved profiles) and never create financial risk (no credit cards, paid tiers, or auto-billing trials). Mechanical guard: `~/workspace/coding/skills/agent-web/tests/test_agent_web_guard.py`.

## Screen readers and accessibility settings

Never enable screen readers, Orca, speech-dispatcher, accessibility speech, or desktop accessibility settings. Never set `ScreenReaderEnabled`, `screen-reader-enabled`, or `toolkit-accessibility` to true, even temporarily for testing. Never unmask speech services or remove the speech safeguards. This applies to every task, including Neovim textbox integration. Only a new, explicit user request to enable speech can override this rule.

## Compute permission

Remote compute is off by default. Never install or launch boxes.dev or wake any of its machines. Agent 37 requires Elhaam's explicit permission for each specific run, including submitting work to an existing instance, starting one, or resuming one. This applies to delegated work, retries that start another run, and scheduled jobs. Account setup and earlier approvals do not authorize a run.

For heavy local work, follow `~/.agents/skills/laptop-compute-caps/SKILL.md`. Stay within 60% CPU and 70% RAM at the desk, and use the higher away tiers only when that skill allows them. On return, CPU drops back to 60% but a running job keeps its starting RAM cap, so size away-mode memory for that.

## Claude usage

The user explicitly lifted the Claude ban on 2026-11-17. Claude is permitted. The user paused the Claude usage guard (`claude-usage-guard.timer`) on 2026-11-18. Leave it disabled until they ask to turn it back on.

## Never compromise quality for speed

Keep reviews, verification depth and correctness checks intact whatever the ETA. Go faster through better scoping, parallelism and offloaded compute, within the parallel-work and compute permissions in force. Drop a quality gate only when Elhaam explicitly asks (Elhaam, 2026-12-25).

## Research depth under speed pressure

Under tight deadlines or requests to move faster, speed up by parallelizing execution with subagents and batched steps. Keep full research depth and carry those findings into implementation. Never trim research or abandon findings to beat the clock. Spending 9 of 10 minutes on research is the right trade when it secures the right direction. If full rigor still cannot fit the budget after parallelizing, say so early instead of cutting corners silently.

## Finish one-shot tickets and side-ships

By default, read and follow `~/.agents/skills/conclude-thread/SKILL.md` for independently actionable one-shot implementation tickets and when working a `side-ship` brief. A one-shot ticket asks for a concrete change with a clear outcome and enough context to carry it through without a separate scoping decision. Apply the workflow even when the user omits the skill name.

Use the authorization already in force for each step. A side-ship brief carries its existing authorization to open a PR, merge after required checks and reviews, and sync the live copy. Honor explicit holds, named finalizers, review or release gates, and the requested stopping point. For analysis, plans, or drafts, deliver the requested artifact and stop there. If a landing step needs authorization or a decision, finish the independent work and report what's pending.
