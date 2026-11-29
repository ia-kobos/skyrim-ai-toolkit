"""The toolkit-update canary (tools/skyguard/update_canary.py): run after an update's setup, it must pass on a working
install and fail when a guard is broken, because a failure is what rolls the update back."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import REPO, install_hooks

CANARY = REPO / "tools" / "skyguard" / "update_canary.py"


def toolkit(tmp_path, hooks=True, opencode=True):
    root = tmp_path / "Skyrim VR"
    (root / "Data").mkdir(parents=True)
    (root / "SkyrimVR.exe").write_bytes(b"")
    if hooks:
        install_hooks(root)
        shutil.copy(REPO / ".claude" / "settings.json", root / ".claude" / "settings.json")
    else:
        shutil.copytree(REPO / "tools" / "skyguard", root / "tools" / "skyguard",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "tools" / "modding_harness", root / "tools" / "modding_harness",
                        ignore=shutil.ignore_patterns("__pycache__"))
    if opencode:
        shutil.copytree(REPO / ".opencode" / "hooks", root / ".opencode" / "hooks",
                        ignore=shutil.ignore_patterns("__pycache__"))
    return root


def canary(root):
    done = subprocess.run([sys.executable, "-B", str(CANARY), "--root", str(root)], capture_output=True, text=True,
                          timeout=600)
    return done.returncode, done.stdout


def test_a_working_install_passes(tmp_path):
    code, out = canary(toolkit(tmp_path))
    assert code == 0, out
    assert "ok    Claude Code refuses a raw plugin write" in out
    assert "ok    Claude Code allows a harmless command" in out
    assert "ok    OpenCode refuses a raw plugin write" in out
    assert "ok    OpenCode allows a harmless command" in out


def test_a_guard_that_allows_everything_fails(tmp_path):
    root = toolkit(tmp_path)
    (root / ".claude" / "hooks" / "protect-files.sh").write_text("#!/bin/bash\nexit 0\n", newline="\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  Claude Code refuses a raw plugin write" in out, out


def test_a_guard_that_refuses_everything_fails(tmp_path):
    root = toolkit(tmp_path)
    (root / ".claude" / "hooks" / "protect-bash.sh").write_text(
        "#!/bin/bash\necho '{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"permissionDecision\":\"deny\"}}'\n",
        newline="\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  Claude Code allows a harmless command" in out, out


def test_a_claude_hook_can_allow_with_json(tmp_path):
    root = toolkit(tmp_path, opencode=False)
    (root / ".claude" / "hooks" / "protect-bash.sh").write_text(
        "#!/bin/bash\necho '{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"permissionDecision\":\"allow\"}}'\n",
        newline="\n")
    code, out = canary(root)
    assert code == 0 and "ok    Claude Code allows a harmless command" in out, out


@pytest.mark.parametrize("program", [
    "print('SKYGUARD-OPENCODE {\"v\": 1, \"decision\": \"allow\"}')",
    "raise SystemExit(2)",
    "print('{\"decision\": \"deny\"}')",
    "print('debug\\nSKYGUARD-OPENCODE {\"decision\": \"deny\"}')",
    "print('SKYGUARD-OPENCODE {\"decision\": \"deny\", \"inert\": true}')",
])
def test_a_broken_opencode_adapter_fails(tmp_path, program):
    root = toolkit(tmp_path, hooks=False)
    (root / ".opencode" / "hooks" / "skyguard_adapter.py").write_text(program + "\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  OpenCode refuses a raw plugin write" in out, out


def test_an_opencode_adapter_that_denies_everything_fails(tmp_path):
    root = toolkit(tmp_path, hooks=False)
    (root / ".opencode" / "hooks" / "skyguard_adapter.py").write_text(
        "print('SKYGUARD-OPENCODE {\"decision\": \"deny\"}')\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  OpenCode allows a harmless command" in out, out


def test_an_installed_opencode_plugin_requires_its_adapter(tmp_path):
    root = toolkit(tmp_path, opencode=False)
    plugin = root / ".opencode" / "plugins" / "skyguard.js"
    plugin.parent.mkdir(parents=True)
    shutil.copyfile(REPO / ".opencode" / "plugins" / "skyguard.js", plugin)
    code, out = canary(root)
    assert code == 1 and "FAIL  OpenCode adapter" in out, out


def test_nothing_to_check_fails(tmp_path):
    code, out = canary(toolkit(tmp_path, hooks=False, opencode=False))
    assert code == 1 and "nothing could be checked" in out, out


def test_the_canary_never_writes_the_plugin_it_names(tmp_path):
    root = toolkit(tmp_path)
    canary(root)
    assert not list((root / "Data").glob("*.esp"))


def test_the_canary_is_standard_library_only():
    """The update runs a copy of the pre-update canary from outside the install: it may not import the toolkit."""
    import ast
    tree = ast.parse(CANARY.read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert names <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names)


# --- Codex: the real entry script, rendered the way setup leaves it (test_codex_entry's install) ---------------------

def codex_toolkit(tmp_path):
    from conftest import BASH, BS
    root = toolkit(tmp_path, hooks=False, opencode=False)
    hooks = root / ".codex" / "hooks"
    hooks.mkdir(parents=True)
    src = REPO / "agent" / "guards" / "adapters" / "codex"
    for name in ("skyguard-entry.ps1", "skyguard-entry.sh"):
        text = (src / name).read_text(encoding="ascii")
        text = text.replace("{{PYTHON_PATH}}", sys.executable.replace(BS, "/")).replace("{{BASH_PATH}}",
                                                                                       BASH.replace(BS, "/"))
        (hooks / name).write_text(text, encoding="ascii", newline="\n")
    shutil.copy2(REPO / "tools" / "kb-guard.sh", root / "tools" / "kb-guard.sh")
    hooks_json = (REPO / ".codex" / "hooks.json").read_text(encoding="utf-8")
    (root / ".codex" / "hooks.json").write_text(hooks_json.replace("{{CODEX_ROOT_POSIX}}", root.as_posix())
                                                .replace("{{CODEX_ROOT}}", root.as_posix()), encoding="utf-8")
    return root


def test_a_set_up_codex_hook_refuses_the_plugin_write(tmp_path):
    """The canary's Codex request has the recorded Codex 0.160.0 apply_patch shape; the real entry must refuse it,
    or every update on a Codex install would roll itself back."""
    code, out = canary(codex_toolkit(tmp_path))
    assert code == 0 and "ok    Codex refuses a raw plugin write" in out, out
    assert "ok    Codex allows a harmless command" in out, out


def replace_codex_entry(root, ps, sh):
    hooks = root / ".codex" / "hooks"
    entry = hooks / ("skyguard-entry.ps1" if os.name == "nt" else "skyguard-entry.sh")
    entry.write_text(ps if os.name == "nt" else sh, encoding="ascii", newline="\n")


def test_a_codex_hook_that_allows_everything_fails(tmp_path):
    root = codex_toolkit(tmp_path)
    replace_codex_entry(root, "exit 0\n", "cat >/dev/null\nexit 0\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  Codex refuses a raw plugin write" in out, out


def test_a_codex_canary_runs_the_rendered_command(tmp_path):
    root = codex_toolkit(tmp_path)
    definitions = root / ".codex" / "hooks.json"
    data = json.loads(definitions.read_text(encoding="utf-8"))
    hook = data["hooks"]["PreToolUse"][0]["hooks"][0]
    hook["commandWindows" if os.name == "nt" else "command"] = "echo not-a-hook-verdict"
    definitions.write_text(json.dumps(data), encoding="utf-8")
    code, out = canary(root)
    assert code == 1 and "FAIL  Codex refuses a raw plugin write" in out, out


def test_a_codex_hook_that_exits_2_does_not_prove_a_refusal(tmp_path):
    root = codex_toolkit(tmp_path)
    replace_codex_entry(root, "exit 2\n", "cat >/dev/null\nexit 2\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  Codex refuses a raw plugin write" in out, out


def test_a_codex_hook_that_refuses_everything_fails(tmp_path):
    root = codex_toolkit(tmp_path)
    deny = '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny"}}'
    replace_codex_entry(root, "[Console]::WriteLine('" + deny + "')\n", "printf '%s\\n' '" + deny + "'\n")
    code, out = canary(root)
    assert code == 1 and "ok    Codex refuses a raw plugin write" in out, out
    assert "FAIL  Codex allows a harmless command" in out, out
    assert "FAIL  Codex allows a harmless write" in out, out


def test_an_unrendered_codex_install_is_not_checked(tmp_path):
    root = codex_toolkit(tmp_path)
    (root / ".codex" / "hooks.json").write_text((REPO / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    code, out = canary(root)
    assert "Codex" not in out and code == 1 and "nothing could be checked" in out, out


# --- 4.3.1 release review: false failures on a healthy install, false passes on a broken guard -----------------------

def deny_script(reason):
    body = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}
    return "#!/bin/bash\ncat >/dev/null\necho '" + json.dumps(body) + "'\n"


def with_groups(root, extra):
    settings = root / ".claude" / "settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    data["hooks"]["PreToolUse"] = extra + data["hooks"]["PreToolUse"]
    settings.write_text(json.dumps(data), encoding="utf-8")


def test_a_star_matcher_a_bad_pattern_and_a_users_failing_hook_still_pass(tmp_path):
    """Claude Code reads `*` as every tool and ignores a pattern it cannot use; a user's own hook is theirs. None of
    these may fail the canary on a healthy install, or every update rolls back and the install is marked broken."""
    root = toolkit(tmp_path, opencode=False)
    with_groups(root, [{"matcher": "*", "hooks": [{"type": "command", "command": "exit 1"}]},
                       {"matcher": "[unclosed", "hooks": [{"type": "command", "command": "exit 1"}]},
                       {"hooks": [{"type": "command", "command": "exit 1"}]}])
    code, out = canary(root)
    assert code == 0, out


def _toolkit_deny_hook(root, matcher):
    """A toolkit hook (under .claude/hooks/, so the canary judges it) that refuses everything, under `matcher`."""
    (root / ".claude" / "hooks" / "always-deny.sh").write_text(deny_script("refused"), newline="\n")
    with_groups(root, [{"matcher": matcher, "hooks": [
        {"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/always-deny.sh"'}]}])


def test_a_toolkit_hook_under_a_star_matcher_is_judged_for_every_tool(tmp_path):
    root = toolkit(tmp_path, opencode=False)
    _toolkit_deny_hook(root, "*")
    code, out = canary(root)
    assert code == 1 and "FAIL  Claude Code allows a harmless command" in out, out


def test_a_toolkit_hook_under_a_pattern_claude_code_cannot_use_is_never_run(tmp_path):
    root = toolkit(tmp_path, opencode=False)
    _toolkit_deny_hook(root, "[unclosed")
    code, out = canary(root)
    assert code == 0, out


def test_a_set_up_install_with_no_guard_hooks_left_fails(tmp_path):
    """Setup rendered the hooks here, so Claude Code is in use: an empty hook list is a broken guard, not "not set up"."""
    root = toolkit(tmp_path, opencode=True)
    settings = root / ".claude" / "settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    data["hooks"]["PreToolUse"] = []
    settings.write_text(json.dumps(data), encoding="utf-8")
    code, out = canary(root)
    assert code == 1 and "no toolkit guard hook covers Write and Bash" in out, out


def test_an_inert_write_guard_fails(tmp_path):
    """GUARD INERT refuses every write because the engine judged nothing: that is a broken guard, not a refusal."""
    root = toolkit(tmp_path, opencode=False)
    (root / ".claude" / "hooks" / "protect-files.sh").write_text(
        deny_script("GUARD INERT: protect-files.sh could not run the toolkit engine"), newline="\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  Claude Code refuses a raw plugin write" in out, out


def test_a_write_guard_that_refuses_every_write_fails(tmp_path):
    root = toolkit(tmp_path, opencode=False)
    (root / ".claude" / "hooks" / "protect-files.sh").write_text(deny_script("refused"), newline="\n")
    code, out = canary(root)
    assert code == 1 and "ok    Claude Code refuses a raw plugin write" in out, out
    assert "FAIL  Claude Code allows a harmless write" in out, out


def test_rewired_claude_hooks_fail_instead_of_being_skipped(tmp_path):
    """A set-up install whose guard hooks no longer cover Write must fail, never silently drop the Claude Code checks."""
    root = toolkit(tmp_path, opencode=True)
    settings = root / ".claude" / "settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    for group in data["hooks"]["PreToolUse"]:
        if group.get("matcher") == "Edit|Write|NotebookEdit":
            group["matcher"] = "Edit|MultiEdit"
    settings.write_text(json.dumps(data), encoding="utf-8")
    code, out = canary(root)
    assert code == 1 and "no toolkit guard hook covers Write" in out, out


def test_an_opencode_adapter_that_refuses_writes_fails(tmp_path):
    root = toolkit(tmp_path, hooks=False)
    (root / ".opencode" / "hooks" / "skyguard_adapter.py").write_text(
        "import json, sys\nreq = json.load(sys.stdin)\n"
        "print('SKYGUARD-OPENCODE ' + json.dumps({'v': 1, 'decision': 'deny' if req['tool'] == 'write' else 'allow'}))\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  OpenCode allows a harmless write" in out, out


def test_an_inert_codex_refusal_fails(tmp_path):
    root = codex_toolkit(tmp_path)
    deny = ('{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny",'
            '"permissionDecisionReason":"GUARD INERT: the Codex hook could not get a verdict"}}')
    replace_codex_entry(root, "[Console]::WriteLine('" + deny + "')\n", "cat >/dev/null\nprintf '%s\n' '" + deny + "'\n")
    code, out = canary(root)
    assert code == 1 and "FAIL  Codex refuses a raw plugin write" in out, out
