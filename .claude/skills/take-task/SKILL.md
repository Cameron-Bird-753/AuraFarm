---
name: take-task
description: "Use when starting work: checking the agent-bus queue, claiming and reading a task, and setting up your branch."
---

<!-- verify the skill folder format and frontmatter fields against the current Claude Code docs -->
Follow `docs/agent-playbooks/take-task.md` exactly. Rules in `AGENTS.md` always apply.

Key commands:

```bash
agent-bus list --to <you> --status inbox
agent-bus show --id <ID>
agent-bus claim --id <ID>
git rev-parse --show-toplevel && git status --short
agent-flow start <task> --repo <repo>          # fetch from the canonical repo; branch agent/<you>/<task>
git branch --show-current
repo-map --repo <repo> --path <area>/          # orientation at origin/main (if installed)
repo-map --repo <repo> --symbol <Name>         # definition, callers, tests
```
