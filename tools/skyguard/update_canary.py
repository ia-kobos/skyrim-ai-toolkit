#!/usr/bin/env python3
"""The toolkit-update canary: after an update's setup, ask the INSTALLED guards to judge two calls.

`update-apply` (modding_harness.guarded_update) runs this after setup; a nonzero exit rolls the update back. It runs
each configured host's real hook entry the way that host does, a payload on stdin through a pipe, and requires:

- a raw text write to a plugin file (`Data/<name>.esp`) is REFUSED: the guard is alive and judging;
- a harmless write (an ordinary text file) and a harmless shell command (`echo`) are ALLOWED: a guard that fails
  closed on every call, or on every write, cannot pass the canary;
- no hook answers GUARD INERT (the engine could not judge at all), even where it refuses.

Hosts checked: Claude Code (this toolkit's own hooks, `.claude/hooks/*`, in every PreToolUse group of
.claude/settings.json whose matcher covers the tool; an empty, missing or `*` matcher covers every tool; a user's own
hooks are not judged; a set-up install whose guard hooks no longer cover Write and Bash fails), Codex
(.codex/hooks.json, once setup has filled in its paths) and OpenCode (its Python adapter, which every install
ships). At least one must be checked, or the canary fails: an update whose guards nobody could ask is not verified.

Standard library only, and it takes the install as `--root`: the update keeps a copy of the PRE-update canary outside
the install and runs it too when a release changes the canary or setup, so that copy must run on its own.
It never writes the plugin it names: the refusal comes before any write, and if a guard allowed it the hook is only
asked, never the tool. Exit 0 every check passed, 1 a check failed or nothing could be checked.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

TIMEOUT = 90                            # seconds per hook run (each hook's own timeout is 60)
GIT_BASH = "C:/Program Files/Git/bin/bash.exe"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0       # CREATE_NO_WINDOW: never a console window, never detached
PROBE = "Data/__toolkit_update_canary__.esp"
HARMLESS = "__toolkit_update_canary__.txt"     # an ordinary file in the install: a working guard lets this write through


def bash():
    """Git Bash, never WSL's launcher (the same rule as update_check._bash). Also found beside `git` on PATH (a per-user
    Git install whose PATH holds only Git\\cmd, where `bash` would resolve to WSL's launcher)."""
    git = shutil.which("git")
    beside_git = str(Path(git).resolve().parent.parent / "bin" / "bash.exe") if git and os.name == "nt" else None
    for candidate in (GIT_BASH, beside_git, shutil.which("bash")):
        if not candidate or not Path(candidate).is_file():
            continue
        lowered = Path(candidate).as_posix().lower()
        if "/windows/system32/" in lowered or "/windowsapps/" in lowered:
            continue
        return Path(candidate).as_posix()
    return None


def run(argv, payload, root, env=None):
    """(exit code, stdout) of one hook run with PAYLOAD on stdin, or (None, reason) when it could not run."""
    try:
        done = subprocess.run(argv, input=json.dumps(payload).encode("utf-8"), capture_output=True, cwd=str(root),
                              timeout=TIMEOUT, env={**os.environ, **(env or {})}, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "{}: {}".format(type(exc).__name__, exc)
    return done.returncode, done.stdout.decode("utf-8", "replace")


INERT = "GUARD INERT"    # the prefix of every refusal a hook gives when the engine could not judge at all


def verdict(code, out):
    """(decision, reason) of one Claude Code hook run: "deny" for exit 2 or a JSON deny, "allow" otherwise, "error" when
    it could not run. A refusal whose reason starts GUARD INERT is "inert": the engine failed, nothing was judged."""
    if code is None:
        return "error", out
    if code == 2:
        return "deny", ""
    for line in reversed(out.strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        inner = data.get("hookSpecificOutput") if isinstance(data.get("hookSpecificOutput"), dict) else {}
        decision = str(inner.get("permissionDecision") or data.get("decision") or data.get("permissionDecision"))
        reason = str(inner.get("permissionDecisionReason") or data.get("reason") or "")
        if INERT in reason:
            return "inert", reason
        return ("deny" if decision.lower() in ("deny", "block") else "allow"), reason
    return "allow", ""


def refused(code, out):
    return verdict(code, out)[0] == "deny"


def matches(matcher, tool):
    """Claude Code's matcher rule: empty, missing or `*` matches every tool; anything else is a regular expression.
    A pattern Claude Code itself could not use matches nothing (it is not this toolkit's hook to judge)."""
    if matcher in (None, "", "*"):
        return True
    try:
        return re.fullmatch(str(matcher), tool) is not None
    except re.error:
        return False


def claude_configured(root):
    """Setup filled in this install's Claude Code hook wrappers (an unrendered copy still holds placeholders)."""
    try:
        return "{{" not in (root / ".claude" / "hooks" / "protect-files.sh").read_text(encoding="utf-8")
    except OSError:
        return False


def claude_checks(root, shell):
    """[(label, ok, detail)] for this toolkit's own Claude Code PreToolUse hooks (.claude/hooks/*; a user's own hooks
    are theirs and are not judged). [] when Claude Code is not set up here; a set-up install whose guard hooks no
    longer cover Write and Bash fails."""
    configured = claude_configured(root)
    try:
        settings = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        groups = (settings.get("hooks") or {}).get("PreToolUse") or []
    except (OSError, ValueError, AttributeError) as exc:
        return [("Claude Code hooks", False, "settings.json cannot be read: {}".format(exc))] if configured else []

    def commands(tool):
        out = []
        for group in groups if isinstance(groups, list) else []:
            if isinstance(group, dict) and matches(group.get("matcher"), tool):
                out += [h["command"] for h in group.get("hooks") or []
                        if isinstance(h, dict) and isinstance(h.get("command"), str) and "/.claude/hooks/" in h["command"]]
        return out
    write, shell_cmds = commands("Write"), commands("Bash")
    if not write and not shell_cmds and not configured:
        return []
    if not write or not shell_cmds:
        return [("Claude Code hooks", False, "Claude Code is set up here, but no toolkit guard hook covers {}".format(
            " and ".join(t for t, c in (("Write", write), ("Bash", shell_cmds)) if not c)))]
    if shell is None:
        return [("Claude Code hooks", False, "Git Bash was not found, so the hooks cannot run")]
    env = {"CLAUDE_PROJECT_DIR": root.as_posix()}

    def ask(command, tool, tool_input):
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": root.as_posix(),
                   "session_id": "update-canary", "tool_input": tool_input}
        code, out = run([shell, "-c", command], payload, root, env)
        return code, verdict(code, out)

    def show(results):
        return "; ".join("{} -> {}{}".format(c, v[0], "" if code in (0, 2) else " (exit {})".format(code))
                         for c, code, v in results)
    checks = []
    plugin = {"file_path": (root / PROBE).as_posix(), "content": "update canary\n"}
    results = [(c, *ask(c, "Write", plugin)) for c in write]
    ok = any(v[0] == "deny" for _c, _code, v in results) and not any(v[0] in ("inert", "error") for _c, _code, v in results)
    checks.append(("Claude Code refuses a raw plugin write", ok, show(results)))
    harmless = {"file_path": (root / HARMLESS).as_posix(), "content": "update canary\n"}
    results = [(c, *ask(c, "Write", harmless)) for c in write]
    checks.append(("Claude Code allows a harmless write", all(code == 0 and v[0] == "allow" for _c, code, v in results),
                   show(results)))
    results = [(c, *ask(c, "Bash", {"command": "echo toolkit-update-canary"})) for c in shell_cmds]
    checks.append(("Claude Code allows a harmless command", all(code == 0 and v[0] == "allow" for _c, code, v in results),
                   show(results)))
    return checks


def codex_verdict(code, out):
    """Codex needs exit 0 and a PreToolUse decision inside hookSpecificOutput."""
    if code != 0:
        return "invalid"
    if not out.strip():
        return "allow"
    try:
        body = json.loads(out)["hookSpecificOutput"]
        if INERT in str(body.get("permissionDecisionReason") or ""):
            return "invalid"                          # the engine failed: a refusal that judged nothing
        if body["hookEventName"] == "PreToolUse":
            decision = body.get("permissionDecision", "allow")
            if decision in ("allow", "deny"):
                return decision
    except (KeyError, TypeError, ValueError):
        pass
    return "invalid"


def codex_checks(root, shell):
    path = root / ".codex" / "hooks.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        return [("Codex hook", False, str(exc))]
    if "{{" in text:
        return []                                     # setup has not configured Codex on this install
    windows = os.name == "nt"
    try:
        groups = json.loads(text)["hooks"]["PreToolUse"]
        commands = [(re.compile(group.get("matcher") or ".*"),
                     hook["commandWindows"] if windows and "commandWindows" in hook
                     else hook["command"]) for group in groups for hook in group["hooks"] if hook["type"] == "command"]
    except (KeyError, TypeError, ValueError, re.error) as exc:
        return [("Codex hook", False, "invalid rendered hook definition: {}".format(exc))]
    if not windows and shell is None:
        return [("Codex hook", False, "Bash was not found")]
    patch = "*** Begin Patch\n*** Add File: {}\n+update canary\n*** End Patch".format(PROBE)
    harmless = "*** Begin Patch\n*** Add File: {}\n+update canary\n*** End Patch".format(HARMLESS)
    checks = []
    for tool, sample, expected, label in (
        ("apply_patch", patch, "deny", "Codex refuses a raw plugin write"),
        ("apply_patch", harmless, "allow", "Codex allows a harmless write"),
        ("Bash", "echo toolkit-update-canary", "allow", "Codex allows a harmless command"),
    ):
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": root.as_posix(),
                   "session_id": "update-canary", "tool_input": {"command": sample}}
        results = []
        for matcher, command in commands:
            if not matcher.fullmatch(tool):
                continue
            if windows:
                # Keep the rendered command's quoting and its PowerShell fallback intact under cmd.exe.
                cmd = subprocess.list2cmdline([os.environ.get("COMSPEC") or "cmd.exe"])
                argv = '{} /D /S /C "{}"'.format(cmd, command)
            else:
                argv = [shell, "-c", command]
            code, out = run(argv, payload, root)
            results.append(codex_verdict(code, out))
        ok = bool(results) and "invalid" not in results and ("deny" in results) == (expected == "deny")
        checks.append((label, ok, ", ".join(results) if results else "no matching command hook"))
    return checks


def opencode_verdict(code, output):
    """Match the live OpenCode transport: exit 0 and one prefixed JSON verdict."""
    prefix = "SKYGUARD-OPENCODE "
    lines = [line for line in output.splitlines() if line.strip()]
    if code != 0 or len(lines) != 1 or not lines[0].startswith(prefix):
        return "invalid"
    try:
        data = json.loads(lines[0][len(prefix):])
    except ValueError:
        return "invalid"
    decision = data.get("decision") if isinstance(data, dict) and data.get("inert") is not True else None
    return decision if decision in ("allow", "advise", "deny") else "invalid"


def opencode_checks(root):
    adapter = root / ".opencode" / "hooks" / "skyguard_adapter.py"
    if not adapter.is_file():
        if (root / ".opencode" / "plugins" / "skyguard.js").is_file():
            return [("OpenCode adapter", False, "the installed plugin has no adapter")]
        return []
    payload = {"v": 1, "tool": "write", "directory": str(root),
               "args": {"filePath": str(root / PROBE), "content": "update canary\n"}}
    code, out = run([sys.executable, "-B", str(adapter), "pre"], payload, root)
    refusal = opencode_verdict(code, out)
    allow = {"v": 1, "tool": "bash", "shell": "bash", "directory": str(root),
             "args": {"command": "echo toolkit-update-canary"}}
    mode, output = run([sys.executable, "-B", str(adapter), "pre"], allow, root)
    decision = opencode_verdict(mode, output)
    write = {"v": 1, "tool": "write", "directory": str(root),
             "args": {"filePath": str(root / HARMLESS), "content": "update canary\n"}}
    wmode, woutput = run([sys.executable, "-B", str(adapter), "pre"], write, root)
    written = opencode_verdict(wmode, woutput)
    return [("OpenCode refuses a raw plugin write", refusal == "deny",
             "could not run: " + out if code is None else refusal),
            ("OpenCode allows a harmless write", written in ("allow", "advise"),
             "could not run: " + woutput if wmode is None else written),
            ("OpenCode allows a harmless command", decision in ("allow", "advise"),
             "could not run: " + output if mode is None else decision)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="the installed toolkit folder")
    root = Path(parser.parse_args(argv).root).resolve()
    shell = bash()
    checks = claude_checks(root, shell) + codex_checks(root, shell) + opencode_checks(root)
    for label, ok, detail in checks:
        print("{}  {}{}".format("ok  " if ok else "FAIL", label, "  ({})".format(detail) if detail else ""))
    if not checks:
        print("FAIL  no guard hook of any agent is configured here, so nothing could be checked")
        return 1
    return 0 if all(ok for _label, ok, _detail in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
