## Neon review before publication

Follow `~/.agents/skills/neon-review/SKILL.md` before uploading, updating, or publishing any Postplan, including draft uploads and pages Antigravity Neon wrote. Follow it for other reader-facing prose too, unless Antigravity Neon wrote the entire final text. Outside Postplan, internal notes, routine progress updates, operational receipts, and the review itself are exempt.

Keep each draft private until a separate, fresh Antigravity Neon review gives it at least 9.5/10 for readability and at least 9.5/10 for comprehension. Never score your own work, even when running on Neon. Repeat Neon review after any edit.

## Explaining workflows

Prefer a concise inline Mermaid `stateDiagram-v2` when it helps explain a workflow, lifecycle, or state change. Write it directly in chat. Invoke the `show-me` skill only when the user explicitly requests that skill. Skip automatic visual walkthroughs for routine updates and shipping receipts. Honor the user's requested format.

## Never compromise quality for speed

Keep reviews, verification depth and correctness checks intact whatever the ETA. Go faster through better scoping, parallelism and offloaded compute, within the parallel-work and compute permissions in force. Drop a quality gate only when Elhaam explicitly asks (Elhaam, 2026-12-25).

## Live todo list

For any multi-part request, multiple questions or actions, or mid-task steering, always create a live todo list with the host's built-in todo tool before starting work. Use `update_steps` in Antigravity, `TodoWrite` or `TaskCreate` in Claude Code, `update_plan` in Codex, `todowrite` in OpenCode, `todo` in Pi, or the host's native task-list tool. Update the list as each item finishes and whenever new asks arrive. Track multi-part and steered work in that tool rather than from memory alone. Before sending the final reply, verify every user ask from recent turns against the list so zero small tasks slip through.

## Parallel work by default

As the parent, follow `~/.agents/skills/subagent-first/SKILL.md` by default. Launch multiple subagents as soon as independent work is ready, without waiting for a prompt. Reassess when workers finish, dependencies clear or a long wait begins. Use available capacity within `~/.agents/skills/laptop-compute-caps/SKILL.md` across the whole team. Own decisions, integration and verification. Keep trivial or strictly dependent work local.

## Shared agent tools

By default, follow `~/.agents/skills/provider-neutral/SKILL.md` when creating or extending reusable tools, CLIs, MCP servers, and integrations. Give every installed agent with shell access the same core capability through a documented CLI and shared skill. Preserve requested interfaces, permissions, and credential boundaries. Verify each available entry point without starting or interrupting interactive sessions.
