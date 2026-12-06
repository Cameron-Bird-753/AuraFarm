---
name: create-handoff
description: "Use when you need to hand part of the work to another agent (claude or dsh) with agent-bus."
---

<!-- verify the skill folder format and frontmatter fields against the current Claude Code docs -->
Follow `docs/agent-playbooks/create-handoff.md` exactly. Rules in `AGENTS.md` always apply.

Key commands:

```bash
agent-bus submit --to <agent> --repo <repo> --title ... --body ... --acceptance ... --branch agent/<agent>/<task> --base origin/main --context ...
# no secrets in the envelope; one bounded task per envelope
```
