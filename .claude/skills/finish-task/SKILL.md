---
name: finish-task
description: "Use when the implementation is done: run tests, commit locally, and complete the agent-bus task with evidence."
---

<!-- verify the skill folder format and frontmatter fields against the current Claude Code docs -->
Follow `docs/agent-playbooks/finish-task.md` exactly. Rules in `AGENTS.md` always apply.

Key commands:

```bash
git diff <base>...HEAD --stat
git commit -m "<type>: <summary> (task <ID>)" -m "<what and why; tests>" --trailer "Task: <task>" --trailer "Task-Id: <ID>" [--trailer "Phase: <name>"]
git rev-parse HEAD
agent-bus complete --id <ID> --summary "Criteria: C1 verified - <evidence>; C2 partial - ...; then summary" --evidence "commit: <SHA>; branch: <branch>; tests: ..."
# never git push
```
