# Playbook: when blocked or when something is not covered

Choose the smallest reversible action inside your own worktree.

1. Stop editing. Do not guess on security, credentials, Git history rewrites, deleting files outside scope, or installing packages (platform tooling: stdlib only; the app: only dependencies the task names).
2. Save what is safely done: `git status --short`; commit coherent finished parts locally, or leave the tree clean (`git stash` is allowed in your own worktree).
3. Write down: what you tried, what is missing, the precise question, and any assumption you would make.
4. Report:
   ```bash
   agent-bus reject --id <ID> --reason "<precise reason; missing information; question; what is already committed (SHA)>"
   ```
   Single-harness mode (no `agent-bus`): stop and ask the human the same question.
5. Propose follow-up tasks instead of expanding scope.

Typical blockers: the base branch or a referenced path does not exist; the scope would require a dependency, workflow or hook change the task did not allow; the instructions in the task conflict with `AGENTS.md`; you are not in your own worktree.
