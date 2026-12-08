#!/usr/bin/env python3
"""Skyrim's offline generic Action v1 entry; host adapters own blocking transport."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
from modding_harness import contracts, generic, guarded_update, installation, release, telemetry
from skyguard import portable, save_store

# The files of a 3.x personal save policy (one reviewed install's; kept by user ruling 2026-10-20). An upgrade keeps
# them as local files; nothing reads or registers them since 4.1.
LEGACY_POLICY_FILES = (".claude/hooks/protect-save-access.py", ".claude/hooks/save-access-entry.ps1",
                       ".claude/scripts/guarded-runtime-load.py", ".claude/hooks/restore-save-backup.py",
                       ".claude/hooks/test_protect_save_access.py")
#: Files an upgrade keeps as this install's own: the legacy policy above and the paths file setup writes.
SKYRIM_LOCAL = (*LEGACY_POLICY_FILES, "skyrim-paths.env", ".claude/skyrim-paths.env")


#: Names a Windows Python must not pass on to a Git Bash it starts. Git Bash exports its working folder as PWD, and
#: MSYS rewrites it to the drive form (C:/...) when it starts Python; a bash started from here trusts an inherited PWD
#: that names its folder, so its `pwd` (and setup.sh's) said C:/... instead of /c/... and the update refused
#: ("the POSIX root is not absolute") for every agent running it from Git Bash (4.4.3).
INHERITED_SHELL_DIRS = ("PWD", "OLDPWD")


def main(argv=None):
    if os.name == "nt":
        for name in INHERITED_SHELL_DIRS:
            os.environ.pop(name, None)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check")
    check.add_argument("--transcript", default="")
    check.add_argument("--preview", action="store_true", help="read-only policy/scope report; never execution authority")
    coverage = sub.add_parser("coverage")
    coverage.add_argument("--session-id", required=True)
    sub.add_parser("capabilities")
    sub.add_parser("preferences")
    installation.add_arguments(sub)
    release.add_arguments(sub)
    guarded_update.add_arguments(sub)
    sub.add_parser("save-list")
    restore = sub.add_parser("save-restore")
    restore.add_argument("transaction")
    destination = restore.add_mutually_exclusive_group()
    destination.add_argument("--to", type=Path)
    destination.add_argument("--in-place", action="store_true")
    restore.add_argument("--path", action="append", default=[])
    restore.add_argument("--host", default="generic")
    restore.add_argument("--session-id", default="")
    restore.add_argument("--transcript", default="")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent.parent
    exit_status = 0
    try:
        if args.command == "coverage":
            result = telemetry.Telemetry(root).report(args.session_id)
        elif args.command == "preferences":
            from modding_harness import preferences
            result = {"context": preferences.render(root),
                      "scope": "explicit My preferences section only; unclassified notes remain notes"}
        elif args.command in installation.COMMANDS:
            from skyguard import upgrade_render
            # A 3.x personal save policy's files are kept as local files and never registered: no save policy is
            # consulted since 4.1 (the save vault), so --integrate-local-policy has nothing to build.
            result = installation.handle(args, root, local_files=SKYRIM_LOCAL,
                candidate_preparer=upgrade_render.prepare,
                candidate_validator=upgrade_render.validate, review_builder=None)
        elif args.command in release.COMMANDS:
            from skyguard import update_check
            if args.command == "update-check" and update_check.off(os.environ):
                result = {"installed": update_check.installed_version(args.installed_root or root), "status": "off",
                          "update_available": False, "latest": None, "checked_at": None, "error": None}
            else:
                result = release.handle(args, root, update_check.PROFILE)
            if args.command == "update-fetch":
                # This install's paths for upgrade-stage --render-config: the applied hooks must work at once.
                result["render_config"] = update_check.write_render_config(
                    args.installed_root or root, Path(result["candidate"]).parent)
        elif args.command in guarded_update.COMMANDS:
            # The guarded update (asks first, keeps the user's files, setup + canary, rolls back on failure). The
            # policy is this INSTALLED toolkit's code; for apply the pre-update canary is kept outside the install.
            from skyguard import update_check, upgrade_render
            target = Path(args.installed_root or root)
            policy, new_policy = update_check.update_policy(target), None
            if args.command == "update-apply":
                new_policy = policy
                policy = update_check.update_policy(target, canary=update_check.keep_installed_canary(target, args.bundle))
            result = guarded_update.handle(args, root, update_check.PROFILE, policy, notes_files=SKYRIM_LOCAL,
                                           candidate_preparer=upgrade_render.prepare,
                                           candidate_validator=upgrade_render.validate, new_policy=new_policy)
            exit_status = guarded_update.exit_code(result)
        elif args.command == "save-list":
            from modding_harness import workspace
            target = save_store.store(root)
            rows, unreadable = workspace.summaries(target)
            result = {"transactions": rows, "unreadable": unreadable, "destination": str(target.root),
                      "blob_verification": "runs for selected saves on restore",
                      "legacy_recovery": "tools/skyguard.sh snapshot list --kind save"}
        elif args.command == "save-restore":
            result = save_store.restore_result(root, args.transaction, args.path, args.to, args.in_place,
                                               host=args.host, session_id=args.session_id, transcript=args.transcript,
                                               command=json.dumps(sys.argv[1:] if argv is None else argv))
            if (result.get("result") or {}).get("decision") == "deny":
                exit_status = 1              # a restore that did not happen is not a success, unlike a `check` decision
        elif args.command == "capabilities":
            result = {"api_version": 1, "profile": "skyrim", "unknown_policy": "warn and allow",
                      "host_enforcement": "unmeasured; qualify the actual host transport and review hooks",
                      "surfaces": {"files": "Python rules", "shell": "Bash/PowerShell rules", "mcp": "DevBench only"},
                      "local_policy_upgrade": "none since 4.1: no save policy is consulted; a 3.x personal policy's files are kept unregistered",
                      "save_recovery": "save-list/save-restore; guarded in-place; both legacy formats remain readable via snapshot"}
        else:
            action = generic.parse(sys.stdin.buffer.read(1024 * 1024 + 1))
            outcome, count = portable.check(action, root, transcript=args.transcript, deadline=time.monotonic() + 20,
                                             preview=args.preview)
            result = portable.reply(outcome, count)
            if args.preview:
                result.update(preview=True, execution_authorized=False, runtime_writes=False)
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        if args.command in guarded_update.COMMANDS:
            # A refusal before anything changed (exit 2); the review or report says why.
            result, exit_status = {"ok": False, "error": str(exc), "installed_changed": False}, guarded_update.exit_code(exc)
        elif args.command in release.COMMANDS:
            # A refused or failed update fetch says why, and fails; nothing installed has changed.
            result, exit_status = {"ok": False, "error": str(exc), "installed_changed": False}, 2
        elif args.command in installation.COMMANDS:
            result, exit_status = installation.failure(args.command, exc, "Skyrim adapter failed")
        else:
            # A restore that failed partway must say which files it published and where the journal is, and fail.
            detail = ": " + str(exc) if args.command == "save-restore" else ""
            result = {"api_version": 1, "result": contracts.Result("deny", "failed", reason=
                      "Skyrim adapter failed: " + type(exc).__name__ + detail).as_dict(), "transactions": []}
            if args.command == "save-restore":
                exit_status = 1
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=True) + "\n").encode("ascii"))
    return exit_status


if __name__ == "__main__":
    raise SystemExit(main())
