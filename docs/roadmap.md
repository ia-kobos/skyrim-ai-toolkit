# Skyrim toolkit roadmap

## 4.3.2 closeout

The [4.3.2 GitHub release](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit/releases/tag/v4.3.2) published from `5b2f86b`. The local Nexus pack passed the GitHub digest and source-commit checks. [#32](https://github.com/WingedGuardian/skyrim-ai-assistant-toolkit/issues/32) closed against the shipped test correction. The daily update check and opt-out shipped in 4.3.0. The previously named 4.4 branch shipped in 4.3.1. The review found no 4.3.3 milestone.

## 4.4 release work

| Work | Acceptance |
| --- | --- |
| ZIP provenance | GitHub attests the verified installer ZIP to the release workflow, tag and source commit. The updater reports what it verified and refuses a failed attestation when required. |
| Pre-push work | Not in 4.4.0; carried to the next release. Keep the small gate for branch pushes. Reuse complete GitHub qualification for a single new release tag on its exact public commit. Measure RAM in Skyrim, the shared core, and X4. Preserve machine reserve and X4 identifier scans. |
| Housekeep | Preflight archive restore outputs, probe reads on the actual local volume, reconcile share and retirement-marker behavior, and carry an overall deadline and explicit outcome through recycling. Check the older deadline branch against current code. Verify shared helper hashes with X4 at pinned refs. |
| Guard and package | Use the same path rules for explicit moves and readable PowerShell splats. Keep the protected-root refusal when an unreadable splat leaves the source uncertain. Exercise clean and upgraded packages, local settings, rendered agent hosts, ledger checks, Windows reparse points where applicable, and visibility of required skips. |
| Skyrim VR recovery | Rehearse offline, then verify the existing run and restoration workflow in one separately approved Skyrim VR run. Record readiness, logs, crash and process outcomes, and save, configuration and SkyrimNet database verification. |

Skyrim 4.4 uses its existing recovery path. A shared snapshot API stays on the [core roadmap](https://github.com/WingedGuardian/modding-agent-harness) and the runtime migration follows its qualification.

## Follow-on backlog

| Owner | Work to carry forward |
| --- | --- |
| Skyrim tooling | Manager-aware Git deployment and packaging design for 4.5. Preview a selected commit, verify the package and destination, preserve edits, and prove rollback. Keep mod-manager and load-order authority. |
| Skyrim runtime | Review `feat/launch-queue` and `feat/shared-claims` against the approved existing lifecycle. Reconcile native observation and context branches and the DevBench, SkyLink, quest-doctor and live inspection work before expanding the supported companion setup. |
| Skyrim install and agent support | Reconcile companion discovery, setup, repair, and Codex, OpenCode and Antigravity work against the shipping adapters. Preserve the unmerged capability and qualification evidence with each decision. |
| Skyrim maintenance | Compare historical guard corpus, private-runtime qualification, Housekeep, release-review and mod-update branches to the shipped equivalent by behavior. Keep unique evidence and give each still-needed change a work item. Retain the install Housekeep dry run as an operator-directed check. |
| Shared core | Track launcher and candidate-filter compatibility, recycler deadlines and filesystem measurements, typed grant policy, and shared snapshot recovery in the owning repo. |
| Upstream and X4 | Track SkyrimNet in its upstream issue. Use the X4 roadmap for its engine tools, game-specific ledger findings, Nexus schedule, and later UI Lua work. Carry shared Housekeep and validation findings back to Skyrim when reproduced. [X4 4.4 milestone](https://github.com/WingedGuardian/x4-ai-toolkit/milestone/2) |

Record an owner, milestone and evidence for every issue, PR and branch carryover. Close shipped work by commit or release link and record the reason for any deferred or superseded item.
