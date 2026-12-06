---
name: when-blocked
description: "Use when blocked, unsure, or when something is not covered by the instructions: stop, save safe work, and reject with a precise question."
---

<!-- verify the skill folder format and frontmatter fields against the current Claude Code docs -->
Follow `docs/agent-playbooks/when-blocked.md` exactly. Rules in `AGENTS.md` always apply.

Key commands:

```bash
git status --short
agent-bus reject --id <ID> --reason "<what is missing; question; SHA of safe work>"
# no guessing on security, credentials, history rewrites, deletions, packages
```
