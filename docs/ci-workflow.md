# Development CI

> For a development clone: `tests/` and `scripts/prepush-gate.py` are not in the release zip.

CI uses the [core-owned policy](https://github.com/WingedGuardian/modding-agent-harness/blob/50a993ba807d4c1e513cedef19b709fa2cf91ce0/CONTRIBUTING.md),
pinned independently of the runtime harness revision.

## Pull request and issue text

No AI-attribution footer ("Generated with Claude Code" or any other) in a pull request description or an issue
body on this repository, the shared core or the X4 toolkit (owner ruling 2026-12-06). Commits keep their
`Co-Authored-By` trailer. Check a PR body with `gh pr view <n> --json body` after creating or editing it.

## CI gates releases, not local work

CI on GitHub is the check on what goes out to other people, not a gate between a change and your own install. The
same rule holds in the shared core and the X4 toolkit (owner ruling 2026-11-16).

- **CI gates releases only:** a tag, a GitHub release, a version bump, a merge to `master`, a new core pin. Nothing is
  released on a red or missing run, read per job on the exact commit.
- **Nothing local waits for CI:** deploying tools, skills, docs and guard/hook code into your own install, continuing
  work, running an approved test, or reporting work done (say "CI pending" once).
- **Guard and hook code reaches the game folder after two local checks:** an independent review of the change and the
  local hook tests passing on that commit; rollback is re-deploying the previous reviewed commit. Never deploy unreviewed guard code.
- **Push a session branch once per batch,** never just to see CI or to wait on it. A CI failure is fixed in the next
  batch.
- **The local pre-push gate stays a quick sanity check;** full suites, mutation shards and slow legs run on CI.

Develop in a draft PR. Draft updates run the existing shell, Python, Node,
configuration and setup smoke checks. The merge qualification check deliberately
remains blocked while full testing is deferred; green fast checks are not full
qualification.

Mark the PR ready to request the complete existing qualification. Further code
updates require fresh qualification. Default-branch pushes and manual dispatch
retain full testing; feature branches use the PR event. Do not manually dispatch
a second copy of the same PR run.

Each repository has an independent full-run queue. Started requests are retained.
Skyrim runs the .NET/native build stage, then release verification, then the
complete behavioral/mutation matrix with every leg at once: the run is as long as
its slowest job, not its queue. The mutation gate runs as shards (four on Windows,
two on Linux; `SKYGUARD_MUTATION_SHARD` in `tests/conftest.py` deselects the
other slices) and a totals job checks the shards' logs as one gate
(`scripts/check_ci_leg.py` with several logs). Fast draft checks remain
independent of this queue.

Before any push, run the local pre-push gate: `python scripts/prepush-gate.py`
(collection against the recorded floors, generated-file and guard-hash drift,
lint, static sentinels such as mutation anchors and workflow tests, and the
selected tests for changed files). CI runs the mutations and slow or
load-sensitive suites. Of ten red
full runs in the last week of October 2026, seven failed on something this gate
catches at the desk in minutes. The maintainers' clones install it as a git
`pre-push` hook; `--no-verify` is not a workflow.

Retry failed jobs on the same revision while retaining original failures and
passing legs. Reports bind the source head and tested merge candidate and show
queue time separately from execution time. Missing or skipped required jobs
cannot qualify a ready PR. Behavioral test matrices and mutation thresholds are
preserved; mutations run once per OS on Python 3.10, with their named witnesses.
CI does not certify native game or host-hook behavior.
