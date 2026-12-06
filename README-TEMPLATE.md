# Repo template

Normally `sudo new-project <url>` copies this template for you (see `../05-NEW-REPO-TEMPLATE.md`). Manual route: copy the contents of this folder into the root of a new repository.

**Use `../repo-template.zip`.** It holds the complete template, including the `.claude/` and `.github/` folders. Those folders could not be written to this Windows folder directly, so they are only in the zip. Unzip into the repo root, for example on CT 200:

```bash
unzip /opt/dev/shared/repo-template.zip -d /opt/dev/projects/<repo>
```

Contents of the hidden folders:
- `.claude/skills/{take-task,create-handoff,finish-task,review-task,when-blocked}/SKILL.md`: Claude Code skills
- `.github/copilot-instructions.md`, `.github/prompts/*.prompt.md` (incl. `review-task`): Copilot adapters
- `docs/agent-playbooks/review-task.md`: reviewer playbook (cross-review)
- `.github/pull_request_template.md`: PR template
- `.agent-flow.json`: optional config for `agent-flow publish` (`base`, `test` argv for `--local-tests`, `test_timeout`, `review_default`). Edit `test` for your stack. It is read only from the merged base branch (`origin/<base>`), never from an agent's commit. CI itself is not in the template: see `../ci-examples/`.
