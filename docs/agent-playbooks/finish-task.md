# Playbook: finish a task

1. Run the tests named in the envelope and the project's standard checks. Record exact commands and results. If the task has steps, finish and check one step at a time and make one commit per step (the normal message, with `step n/N` in the commit body).
2. Review your own diff: `git diff <base>...HEAD --stat` and `git diff`. Remove debug output and unrelated changes. Confirm no secrets and no files outside scope.
3. Record design knowledge. If you changed a design, or made a choice that is hard to reverse, affects more than one component, or that a later agent would otherwise re-debate: update the matching page in `docs/architecture/` and add `docs/decisions/<slug>.md` (copy `0000-adr-template.md`; name it by slug, never by number) on the same branch. Otherwise write `no design change` in the summary. If you added, moved or removed a module, update the module map in `docs/architecture/overview.md` (or the matching area page). If you added an ADR, refresh the index in `docs/decisions/README.md`: run `repo-map --repo <repo> --adr-index --ref <your branch>` and replace the table between the index markers. Do not edit phase files in `docs/work-items/`: the developer owns them; report status in your summary. If the envelope does not list the docs paths as in scope, put the proposed note in the summary instead of editing.
4. Commit locally (never push):
   ```bash
   git add <paths>
   git commit -m "<type>: <short summary> (task <ID>)" -m "<what and why; tests run>" \
     --trailer "Task: <task>" --trailer "Task-Id: <ID>" --trailer "Phase: <name>"
   git rev-parse HEAD                 # the SHA to report
   ```
   `<task>` is the part of the branch after `agent/<your-agent-name>/`. Add the `Phase` trailer only when the envelope body has a `Phase: <name>` line; copy the name exactly. Every commit of the task (each step) gets the same trailers. In a fix round (a new task ID on the same branch) use the new ID in the subject and `Task-Id`, and copy `Phase` from the branch's earlier commits: `git log -1 --format='%(trailers:key=Phase,valueonly)'`. Check after committing: `git log -1 --format='%(trailers)'` shows the trailers.
5. Complete the task (the bus is writable in your normal sandbox; do not ask for wider access):
   ```bash
   agent-bus complete --id <ID> \
     --summary "Criteria: C1 verified - <evidence>; C2 partial - <what is missing>; ... Then: what was done; assumptions; limitations; design notes written or: no design change; suggested follow-up tasks" \
     --evidence "commit: <SHA>; branch: <branch>; tests: <command> -> <result>"
   ```
   **Criteria:** report every acceptance criterion by its ID (`C1`, `C2`, ...; if the envelope has no IDs, number its criteria in the order given) with one status:
   - `verified`: you checked it; name the evidence: test name and result, command and its output, or `file:line`;
   - `partial`: some of it is done; say what is missing;
   - `blocked`: not done; say why (and reject instead if nothing useful is done, `when-blocked.md`).
   Never mark a criterion `verified` without evidence. In a fix round, report the fix task's criteria.
6. Stop. The orchestrator verifies the SHA in a clean checkout, pushes it and opens the PR. Do not push, open a PR or merge.

A completion report is a claim, not a verified result: state partial completion and limitations accurately.
