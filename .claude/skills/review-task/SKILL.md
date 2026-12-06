---
name: review-task
description: "Use when asked to review another agent's commit: read-only review in a fresh session, tests in a detached checkout, verdict via agent-bus."
---

<!-- verify the skill folder format and frontmatter fields against the current Claude Code docs -->
Follow `docs/agent-playbooks/review-task.md` exactly. Rules in `AGENTS.md` always apply.

Key commands:

```bash
git show <SHA> --stat && git diff origin/main...<SHA>
git worktree add --detach /opt/dev/workspaces/<you>/review-<shortSHA> <SHA>
git worktree remove /opt/dev/workspaces/<you>/review-<shortSHA>
agent-bus complete --id <ID> --summary "APPROVE|CHANGES REQUESTED, then Criteria: C1 met|not met|not verified - evidence, then numbered findings" --evidence "..."
```

Never commit, edit the author's worktree, or push.
