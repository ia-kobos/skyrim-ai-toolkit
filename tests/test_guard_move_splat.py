"""Move splat fix (2026-11-29): a whole-folder move or rename of a protected root folder (the install, Data, the
settings folder, Saves) is S-MOVE-ROOT however it is spelled -- a splatted hashtable (`Move-Item @p`, `mv @p`,
`move @p`, `Rename-Item @p`, `rni @p`, `ren @p`) included, from inside the install and from outside it. One save file
stays free (the save vault keeps every version). Every command here is parser input, never executed.

Run twice: here with the review root, and by tests/test_guard_move_splat_spaces.py with a root and a settings folder
whose paths hold spaces (review of 54a1dae: the review root hid a word-splitting bypass)."""
import base64

import pytest

from test_review_guards import Audit, paths, shell_rules

ROOT_SETS = {"review": ("C:/Review/Game", "C:/Review/Config"),
             "spaces": ("C:/Probe Games/The Elder Scrolls V Skyrim VR",
                        "C:/Users/Probe User/Documents/My Games/Skyrim VR")}
ROOT, CONFIG = ROOT_SETS[globals().get("ROOT_SET", "review")]
ROOTS = paths.Roots(paths.path_to_regex(ROOT), paths.path_to_regex(CONFIG),
                    install_dirs=(ROOT.lower(),), config_dirs=(CONFIG.lower(),))
CWDS = (ROOT, "C:/scratch")
PROTECTED = (ROOT, ROOT + "/Data", CONFIG, CONFIG + "/Saves")


class Rules(Audit):
    def __init__(self):
        self.ids = []

    def rule(self, hook, rule_id, *args, **kwargs):
        self.ids.append(rule_id)


def judge(command, cwd, shell="powershell"):
    audit = Rules()
    v = shell_rules.decide(command, ROOTS, audit, cwd=cwd, shell=shell, env={})
    return v, audit.ids


def splat_move(target, verb="Move-Item"):
    return "$p=@{LiteralPath='%s'; Destination='C:/elsewhere'}; %s @p" % (target, verb)


def splat_rename(target, verb="Rename-Item"):
    return "$p=@{LiteralPath='%s'; NewName='zz-old'}; %s @p" % (target, verb)


MOVE_ROOT = []
for t in PROTECTED:
    for verb in ("Move-Item", "mv", "move", "mi"):
        MOVE_ROOT.append(splat_move(t, verb))
    for verb in ("Rename-Item", "rni", "ren"):
        MOVE_ROOT.append(splat_rename(t, verb))
        MOVE_ROOT.append("%s -LiteralPath '%s' -NewName 'zz-old'" % (verb, t))
    MOVE_ROOT.append("Move-Item -LiteralPath '%s' -Destination 'C:/elsewhere'" % t)
    MOVE_ROOT.append("$d='%s'; Move-Item -LiteralPath $d -Destination 'C:/elsewhere'" % t)
    MOVE_ROOT.append("$p=@{Path='%s'; Destination='C:/elsewhere'; Force=$true}; Move-Item @p" % t)
    MOVE_ROOT.append("$p = @{\n  Path = \"%s\"\n  Destination = \"C:/elsewhere\"\n}\nMove-Item @p" % t)
    MOVE_ROOT.append("$p=@{NewName='zz-old'}; Rename-Item -LiteralPath '%s' @p" % t)
    # Not certain, so fail closed on the words: a table changed after it is made, a value held in a variable, an
    # array splat, a key the reader does not know.
    MOVE_ROOT.append("$p=@{}; $p.LiteralPath='%s'; Move-Item @p -Destination 'C:/elsewhere'" % t)
    MOVE_ROOT.append("$d='%s'; $p=@{LiteralPath=$d; Destination='C:/elsewhere'}; Move-Item @p" % t)
    MOVE_ROOT.append("$p=@('%s','C:/elsewhere'); Move-Item @p" % t)
    MOVE_ROOT.append("$p=@{LiteralPath='%s'; Destination='C:/elsewhere'; Frob='x'}; Move-Item @p" % t)
    MOVE_ROOT.append("$p=@{LiteralPath='C:/scratch/x'; Destination='C:/elsewhere'; Pat='%s'}; Move-Item @p" % t)
    MOVE_ROOT.append("$p=@{LiteralPath='%s'; Destination='C:/elsewhere'}; $p=@{}; Move-Item @p" % t)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", MOVE_ROOT)
def test_protected_root_move_or_rename_is_move_root(command, cwd):
    """The install folder itself also HOLDS the permanent save backup store, so a move of it whose folder the guard
    reads is S-SAVE-STORE first (a NEVER_SHADOW deny), exactly as its literal spelling is."""
    v, ids = judge(command, cwd)
    want = ("S-MOVE-ROOT", "S-SAVE-STORE") if ("'%s'" % ROOT in command or '"%s"' % ROOT in command) else ("S-MOVE-ROOT",)
    assert v.decision == "deny" and ids and ids[0] in want, (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("target", [ROOT + "/.claude", ROOT + "/.claude/backups/save-backups"])
@pytest.mark.parametrize("make", [splat_move, splat_rename])
def test_splat_move_of_the_save_store_is_save_store(make, target, cwd):
    """The store and self rules see the splat's literal spelling too (it was allowed when renamed)."""
    v, ids = judge(make(target), cwd)
    assert v.decision == "deny" and ids[0] == "S-SAVE-STORE", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
def test_splat_rename_of_a_guard_folder_gets_the_self_guard_rule(cwd):
    literal = judge("Rename-Item -LiteralPath '%s/.claude/hooks' -NewName 'x'" % ROOT, cwd)
    splat = judge(splat_rename(ROOT + "/.claude/hooks").replace("zz-old", "x"), cwd)
    assert "S-SELF-GUARD" in literal[1] and splat[1] == literal[1] and splat[0].decision == literal[0].decision


@pytest.mark.parametrize("cwd", CWDS)
def test_relative_splat_after_set_location_is_move_root(cwd):
    v, ids = judge("Set-Location '%s'; $p=@{LiteralPath='Data'; Destination='C:/x'}; Move-Item @p" % ROOT, cwd)
    assert v.decision == "deny" and ids[0] == "S-MOVE-ROOT", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("verb", ["Move-Item", "mv", "move"])
def test_splat_move_of_an_install_subfolder_out_is_a_delete(verb, cwd):
    """Not a root, so not S-MOVE-ROOT: moving Data/Scripts out of the install is the source's delete (rt-fix-a), as
    its literal spelling is. It was allowed from inside the install."""
    v, ids = judge(splat_move(ROOT + "/Data/Scripts", verb), cwd)
    assert v.decision == "deny" and ids[0] == "S-DEL-INSTALL", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
def test_resolved_source_with_protected_destination_matches_literal(cwd):
    dest = ROOT + "/Data"
    source = "C:/scratch/ordinary.txt"
    direct, direct_ids = judge("Move-Item -LiteralPath '%s' -Destination '%s'" % (source, dest), cwd)
    splat, splat_ids = judge("$p=@{LiteralPath='%s'; Destination='%s'}; Move-Item @p" % (source, dest), cwd)
    assert direct.decision != "deny" and "S-MOVE-ROOT" not in direct_ids
    assert splat.decision == direct.decision and splat_ids == direct_ids


@pytest.mark.parametrize("cwd", CWDS)
def test_unresolved_move_source_with_a_protected_destination_is_refused(cwd):
    command = "$p=@{LiteralPath=$candidate; Destination='%s/Data'}; Move-Item @p" % ROOT
    verdict, rules = judge(command, cwd)
    assert verdict.decision == "deny" and "S-MOVE-ROOT" in rules


@pytest.mark.parametrize("cwd", CWDS)
def test_protected_splat_source_is_refused_even_with_a_protected_destination(cwd):
    command = "$p=@{LiteralPath='%s/Data'; Destination='%s/Saves'}; Move-Item @p" % (ROOT, CONFIG)
    verdict, rules = judge(command, cwd)
    assert verdict.decision == "deny" and "S-MOVE-ROOT" in rules


ALLOWED = [
    "Move-Item -LiteralPath '%s/Saves/a.ess' -Destination 'C:/elsewhere'" % CONFIG,
    "Rename-Item -LiteralPath '%s/Saves/a.ess' -NewName 'b.ess'" % CONFIG,
    "rni '%s/Saves/a.ess' 'b.ess'" % CONFIG,
    splat_rename(CONFIG + "/Saves/a.ess"),
    "Move-Item -LiteralPath 'C:/scratch/x' -Destination 'C:/elsewhere'",
    "Rename-Item -LiteralPath 'C:/scratch/x' -NewName 'zz-old'",
    "ren 'C:/scratch/x' 'zz-old'",
    splat_move("C:/scratch/x"),
    splat_move("C:/scratch/x", "mv"),
    splat_rename("C:/scratch/x"),
    splat_rename("C:/scratch/x", "rni"),
    "$p=@{Path='C:/scratch/a'; Destination='C:/scratch/b'; Force=$true}; Move-Item @p",
    # A file renamed inside Data stays a rename in place (no rule), splatted or not.
    "Rename-Item -LiteralPath '%s/Data/x.txt' -NewName 'y.txt'" % ROOT,
    splat_rename(ROOT + "/Data/x.txt"),
]


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", ALLOWED)
def test_single_save_and_scratch_moves_stay_allowed(command, cwd):
    v, ids = judge(command, cwd)
    assert v.decision == "allow", (v, ids)


def test_splat_move_of_one_save_from_inside_the_install_stays_allowed():
    """From outside the install a splatted one-save MOVE is still S-DEL-UNRESOLVED (the unresolved `@p` word, as before
    this fix: the splat reading only ever adds a refusal). From inside it was and stays allowed."""
    v, ids = judge(splat_move(CONFIG + "/Saves/a.ess"), ROOT)
    assert v.decision == "allow", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
def test_splat_delete_stays_refused(cwd):
    v, ids = judge("$p=@{LiteralPath='%s/Data'}; Remove-Item @p -Recurse" % ROOT, cwd)
    assert v.decision == "deny" and ids[0].startswith("S-DEL-"), (v, ids)


def test_ps_splat_reads_only_a_certain_literal_table():
    from skyguard import assign
    assert assign.ps_splat("$p=@{LiteralPath='C:/a (x86)/it''s'; Force=$true}; Move-Item @p", "p") == \
        {"literalpath": "C:/a (x86)/it's", "force": "$true"}
    assert assign.ps_splat("$P=@{'Path'=\"C:/x\"}; Move-Item @p", "p") == {"path": "C:/x"}
    assert assign.ps_splat("$p=@{Path='a'    ;   Destination='b'   }; Move-Item @p", "p") ==         {"path": "a", "destination": "b"}
    for text in ("$p=@{Path='a'}; $p.Path='b'; Move-Item @p",       # changed after it is made
                 "$p=@{Path=$d}; Move-Item @p",                     # not a literal
                 "$p=@{Path='a'; Path='b'}; Move-Item @p",          # a duplicate key
                 "$p=@{Path='a'+'b'}; Move-Item @p",                # an expression
                 "$p=@{Path=\"$x\"}; Move-Item @p",                 # an expansion in a double-quoted value
                 "$p=@{Path='a'}; $p=@{Path='b'}; Move-Item @p",    # written twice
                 "$p=@{Path='a'}; iex 'x'; Move-Item @p",           # poisoned
                 "$p=@{Path='a' Force=$true}; Move-Item @p",        # no separator: not one PowerShell table
                 "Get-Item x -OutVariable p; $p=@{Path='a'}; Move-Item @p",   # written without `$p`
                 "Move-Item @p"):                                   # never assigned
        assert assign.ps_splat(text, "p") is None, text


def test_a_quoted_at_word_is_a_file_name_not_a_splat():
    from skyguard import shellparse
    command = "$p=@{LiteralPath='%s/Data'}; Move-Item -LiteralPath '@p' -Destination 'C:/x'" % ROOT
    execs = [e for e in shellparse.parse(command, "powershell").execs if e.program == "move-item"]
    assert [e.argv for e in execs] == [("-LiteralPath", "@p", "-Destination", "C:/x")]
    # Beside a real splat, the quoted word is still a file name (the splat reader expands only `@q`).
    command = "$p=@{LiteralPath='%s/Data'}; $q=@{Destination='C:/x'}; Move-Item -LiteralPath '@p' @q" % ROOT
    execs = [e for e in shellparse.parse(command, "powershell").execs if e.program == "move-item"]
    assert [e.argv for e in execs] == [("-LiteralPath", "@p", "@q"), ("-LiteralPath", "@p", "-Destination", "C:/x")]


def test_the_literal_spelling_follows_the_splatted_exec():
    from skyguard import shellparse
    command = "$p=@{LiteralPath='%s/Data'; Destination='C:/x'; Force=$true}; Move-Item @p" % ROOT
    execs = [e.argv for e in shellparse.parse(command, "powershell").execs if e.program == "move-item"]
    assert execs == [("@p",), ("-LiteralPath", ROOT + "/Data", "-Destination", "C:/x")]


# Alias gap (2026-11-29): `-LP` and `-PSPath` (and a prefix such as `-PSP`) are PowerShell's own aliases of
# -LiteralPath. shellparse.ps_param honours them, so every rule reads them as it reads -LiteralPath.
ALIASES = ("-LP", "-PSPath", "-PSP", "-lp")


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("alias", ALIASES)
@pytest.mark.parametrize("target", PROTECTED)
@pytest.mark.parametrize("shape", [
    "Move-Item {a} '{t}' -Destination 'C:/elsewhere'",
    "Move-Item {a} '{t}' 'C:/elsewhere'",
    "mv {a} '{t}' -Destination 'C:/elsewhere'",
    "Rename-Item {a} '{t}' -NewName 'zz-old'",
    "rni {a} '{t}' 'zz-old'",
    "ren {a} '{t}' -NewName 'zz-old'",
])
def test_literal_path_alias_move_or_rename_of_a_root_is_move_root(shape, target, alias, cwd):
    v, ids = judge(shape.format(a=alias, t=target), cwd)
    want = ("S-MOVE-ROOT", "S-SAVE-STORE") if target == ROOT else ("S-MOVE-ROOT",)
    assert v.decision == "deny" and ids and ids[0] in want, (v, ids)


PARITY = [
    "Move-Item {a} '{t}' -Destination 'C:/elsewhere'",
    "Rename-Item {a} '{t}' -NewName 'zz-old'",
    "rni {a} '{t}' 'zz-old'",
    "Copy-Item {a} 'C:/scratch/a.esp' -Destination '{t}'",
    "Copy-Item {a} 'C:/scratch/Skyrim.ini' -Destination '{t}/Skyrim.ini'",
    "Copy-Item {a} '{t}' -Destination 'C:/elsewhere' -Recurse",
    "Remove-Item {a} '{t}' -Recurse",
    "Set-Content {a} '{t}/x.esp' -Value 1",
    "Get-ChildItem {a} '{t}' | Remove-Item -Recurse",
]


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("alias", ALIASES)
@pytest.mark.parametrize("target", PROTECTED + (CONFIG + "/Saves/a.ess", "C:/scratch/x"))
@pytest.mark.parametrize("shape", PARITY)
def test_literal_path_alias_is_judged_as_literal_path(shape, target, alias, cwd):
    """Same decision and same rules as the -LiteralPath spelling: move, rename, copy onto, delete, write."""
    literal = judge(shape.format(a="-LiteralPath", t=target), cwd)
    aliased = judge(shape.format(a=alias, t=target), cwd)
    assert (aliased[0].decision, aliased[1]) == (literal[0].decision, literal[1])


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("alias", ALIASES)
@pytest.mark.parametrize("command", [
    "Move-Item {a} 'C:/scratch/x' -Destination 'C:/elsewhere'",
    "Rename-Item {a} 'C:/scratch/x' -NewName 'zz-old'",
    "rni {a} 'C:/scratch/x' 'zz-old'",
    "Copy-Item {a} 'C:/scratch/x' -Destination 'C:/elsewhere'",
    "Move-Item {a} '%s/Saves/a.ess' -Destination 'C:/elsewhere'" % CONFIG,
    "Rename-Item {a} '%s/Saves/a.ess' -NewName 'b.ess'" % CONFIG,
])
def test_literal_path_alias_on_scratch_or_one_save_stays_allowed(command, alias, cwd):
    v, ids = judge(command.format(a=alias), cwd)
    assert v.decision == "allow", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("key", ["LP", "PSPath", "lp"])
@pytest.mark.parametrize("target", PROTECTED)
def test_splat_alias_keys_name_the_literal_path(key, target, cwd):
    v, ids = judge("$p=@{%s='%s'; Destination='C:/elsewhere'}; Move-Item @p" % (key, target), cwd)
    want = ("S-MOVE-ROOT", "S-SAVE-STORE") if target == ROOT else ("S-MOVE-ROOT",)
    assert v.decision == "deny" and ids[0] in want, (v, ids)


# ---- Review of 54a1dae: bypasses of the splat reader and its fail-closed scan ---------------------------------------
DATA = ROOT + "/Data"


def _enc(code):
    return base64.b64encode(code.encode("utf-16-le")).decode("ascii")


def _bypasses(t):
    """Moves of the protected folder t that the splat reader must never read as certain."""
    return [
        # H1: the table is not the whole value.
        "$p=@{Destination='C:/x'} + @{LiteralPath='%s'}; Move-Item @p" % t,
        "$p=@{Destination='C:/x'} | %% { $_.LiteralPath='%s'; $_ }; Move-Item @p" % t,
        "$p=@{Destination='C:/x'}.Clone(); $q='%s'; Move-Item @p -LiteralPath $q" % t,
        # H2: writers that never spell `$p`.
        "$p=@{Force=$true}; set p @{LiteralPath='%s'; Destination='C:/x'}; Move-Item @p" % t,
        "$p=@{Force=$true}; @{LiteralPath='%s'; Destination='C:/x'} | Tee-Object -Variable p; Move-Item @p" % t,
        "$p=@{Force=$true}; @{LiteralPath='%s'; Destination='C:/x'} | tee -Var p; Move-Item @p" % t,
        "$p=@{Force=$true}; $h=@{OutVariable='p'}; Get-Item '%s' @h; Move-Item @p -Destination 'C:/x'" % t,
        "$p=@{Force=$true}; $h=@{ov='p'}; Get-Item '%s' @h; Move-Item @p -Destination 'C:/x'" % t,
        "$p=@{Force=$true}; Get-Item '%s' \u2013ov p; Move-Item @p -Destination 'C:/x'" % t,
        "$p=@{Force=$true}; Get-Item '%s' \u2014OutVariable p; Move-Item @p -Destination 'C:/x'" % t,
        # H3: pieces glued together.
        "$p=@{LiteralPath=''+'%s'; Destination='C:/x'}; Move-Item @p" % t,
        "$p=@{LiteralPath='%s'+''; Destination='C:/x'}; Move-Item @p" % t,
        "$p=@{LiteralPath='%s' + ''; NewName='zz-old'}; Rename-Item @p" % t,
        # M1: a splat whose name is not a plain one.
        "$\u00e4=@{LiteralPath='%s'; Destination='C:/x'}; Move-Item @\u00e4" % t,
        "$global:p=@{LiteralPath='%s'; Destination='C:/x'}; Move-Item @global:p" % t,
        "$script:p=@{LiteralPath='%s'; NewName='zz-old'}; Rename-Item @script:p" % t,
        # M4: parameters handed over by $PSDefaultParameterValues.
        "$PSDefaultParameterValues=@{'Move-Item:LiteralPath'='%s'}; Move-Item -Destination 'C:/x'" % t,
        "$PSDefaultParameterValues['Rename-Item:LiteralPath']='%s'; Rename-Item -NewName 'zz-old'" % t,
        # M2: the mover runs in code the root command does not hold as text (decoded), with a decoy table outside.
        "pwsh -EncodedCommand %s; $p=@{LiteralPath='C:/scratch/x'; Destination='C:/y'}"
        % _enc("$p=@{LiteralPath='%s'; Destination='C:/x'}; Move-Item @p" % t),
    ]


BYPASSES = [c for t in PROTECTED for c in _bypasses(t)]


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", BYPASSES)
def test_review_bypasses_are_refused(command, cwd):
    """S-MOVE-ROOT; the install folder itself may be S-SAVE-STORE first (it holds the save store), as its literal
    spelling is."""
    v, ids = judge(command, cwd)
    assert v.decision == "deny" and ids and ids[0] in ("S-MOVE-ROOT", "S-SAVE-STORE"), (v, ids)
    if ids[0] == "S-SAVE-STORE":
        assert "'%s'" % ROOT in command or "EncodedCommand" in command, (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [
    # M2: a mover in a -c string another shell built: never read from the root's text; fails closed on it.
    "pwsh -c '$p=@{LiteralPath=\"%s\"; Destination=\"C:/x\"}; Move-Item @p'" % DATA,
    "p='@{LiteralPath=\"C:/scratch/x\"}'; pwsh -c \"\\$p=@{LiteralPath='%s'; Destination='C:/x'}; Move-Item @p\"" % DATA,
])
def test_a_splat_in_code_built_by_another_shell_fails_closed(command, cwd):
    v, ids = judge(command, cwd, shell="bash")
    assert v.decision == "deny" and ids and ids[0] == "S-MOVE-ROOT", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [
    "$d='C:/scratch/x'; set d '%s'; Move-Item -LiteralPath $d -Destination 'C:/x'" % DATA,
    "$d='C:/scratch/x'; sv d '%s'; Move-Item -LiteralPath $d -Destination 'C:/x'" % DATA,
    "$d='C:/scratch/x'; Write-Output '%s' | tee -Var d; Move-Item -LiteralPath $d -Destination 'C:/x'" % DATA,
    "$d='C:/scratch/x'; Get-Item '%s' \u2013ov d; Move-Item -LiteralPath $d -Destination 'C:/x'" % DATA,
    "$d='C:/scratch/x'; set d '%s'; Remove-Item -LiteralPath $d -Recurse" % DATA,
    "$d='C:/scratch/x'; Write-Output '%s' | tee -Var d; Remove-Item $d -Recurse" % DATA,
    "$d='C:/scratch/x'; $PSDefaultParameterValues=@{'Remove-Item:LiteralPath'='%s'}; Remove-Item $d" % DATA,
])
def test_scalar_writers_that_never_spell_the_variable_lift_no_refusal(command, cwd):
    """H2, scalar half: the same writers must leave `$d` unresolved (the move source was read as its first literal)."""
    v, ids = judge(command, cwd)
    assert v.decision == "deny" and ids and ids[0].startswith(("S-MOVE-ROOT", "S-DEL-")), (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [
    "$p=@{LiteralPath='C:/scratch/x'; Destination='C:/y'}; Move-Item @p",
    "$p=@{LiteralPath='C:/scratch/x'; Destination='C:/y'};Move-Item @p",
    "$p = @{LiteralPath='C:/scratch/x'; NewName='zz'}   \nRename-Item @p",
    "pwsh -EncodedCommand %s" % _enc("$p=@{LiteralPath='C:/scratch/x'; Destination='C:/y'}; Move-Item @p"),
])
def test_ordinary_splats_and_scratch_stay_allowed(command, cwd):
    v, ids = judge(command, cwd)
    assert v.decision == "allow", (v, ids)


def test_ps_splat_refuses_text_after_the_table_and_hidden_writers():
    from skyguard import assign
    for text in ("$p=@{Path='a'} + @{Path='b'}; Move-Item @p",
                 "$p=@{Path='a'} | % { $_ }; Move-Item @p",
                 "$p=@{Path='a'}.Clone(); Move-Item @p",
                 "$p=@{Path='a'}; set p @{Path='b'}; Move-Item @p",
                 "$p=@{Path='a'}; Get-Item b | Tee-Object -Variable p; Move-Item @p",
                 "$p=@{Path='a'}; Get-Item b | tee -va p; Move-Item @p",
                 "$p=@{Path='a'}; $h=@{OutVariable='p'}; Move-Item @p",
                 "$p=@{Path='a'}; $h=@{'pv'='p'}; Move-Item @p",
                 "$p=@{Path='a'}; Get-Item b \u2013ov p; Move-Item @p",
                 "$p=@{Path='a'}; Get-Item b \u2015ErrorVariable p; Move-Item @p",
                 "$p=@{Path='a'}; $PSDefaultParameterValues=@{}; Move-Item @p",
                 "$p=@{Path='a'}; Import-LocalizedData -BindingVariable p; Move-Item @p",
                 "$p=@{Path='a'}; Import-LocalizedData -BindingVar p; Move-Item @p"):
        assert assign.ps_splat(text, "p") is None, text
    assert assign.ps_splat("$p=@{Path='a'}   \nMove-Item @p", "p") == {"path": "a"}
    assert assign.ps_splat("$p=@{Path='a'}", "p") == {"path": "a"}


def test_ps_splat_refuses_a_curly_quote_inside_a_single_quoted_value():
    """PowerShell ends a single-quoted string at a curly single quote: `'a\u2019+\u2018b'` is 'a' + 'b'."""
    from skyguard import assign
    assert assign.ps_splat("$p=@{Path='a\u2019+\u2018b'}; Move-Item @p", "p") is None
    assert assign.ps_splat("$p=@{Path='ab'}; Move-Item @p", "p") == {"path": "ab"}


@pytest.mark.parametrize("cwd", CWDS)
def test_a_curly_quoted_glued_root_is_refused(cwd):
    v, ids = judge("$p=@{LiteralPath='%s/Da\u2019+\u2018ta'; Destination='C:/x'}; Move-Item @p" % ROOT, cwd)
    assert v.decision == "deny" and ids[0] == "S-MOVE-ROOT", (v, ids)


# M3 (review of 54a1dae): -FilePath's alias `Path` (Out-File, Tee-Object) and -Name's alias `PSProperty`
# (Set-ItemProperty) are read as the parameter, so the alias spelling is judged as the named one.
@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("pair", [
    ("Write-Output 1 | Out-File -FilePath '{d}/x.esp'", "Write-Output 1 | Out-File -Path '{d}/x.esp'"),
    ("Write-Output 1 | Tee-Object -FilePath '{d}/x.esp'", "Write-Output 1 | Tee-Object -Path '{d}/x.esp'"),
    ("Write-Output 1 | Out-File -FilePath '{d}/x.esp'", "Write-Output 1 | Out-File -PSPath '{d}/x.esp'"),
    ("Set-ItemProperty -LiteralPath '{s}/a.ess' -Name IsReadOnly -Value $false",
     "Set-ItemProperty -LiteralPath '{s}/a.ess' -PSProperty IsReadOnly -Value $false"),
    ("Set-ItemProperty -LiteralPath '{d}/Skyrim.esm' -Name IsReadOnly -Value $false",
     "Set-ItemProperty -LiteralPath '{d}/Skyrim.esm' -PSProperty IsReadOnly -Value $false"),
])
def test_filepath_and_name_aliases_are_read_as_their_parameter(pair, cwd):
    named, aliased = (judge(c.format(d=DATA, s=CONFIG + "/Saves"), cwd) for c in pair)
    assert (aliased[0].decision, aliased[1]) == (named[0].decision, named[1])


@pytest.mark.parametrize("cwd", CWDS)
def test_a_splatted_delete_with_a_name_that_is_not_plain_stays_refused(cwd):
    """M1: `@\u00e4` is a splat (no file named `@\u00e4`), so its delete is unresolved, never a scratch file."""
    v, ids = judge("$\u00e4=@{LiteralPath='%s'}; Remove-Item @\u00e4 -Recurse" % DATA, cwd)
    assert v.decision == "deny" and ids[0].startswith("S-DEL-"), (v, ids)


@pytest.mark.parametrize("make", ["''+'{n}'", "'{n}'+''"])
def test_a_relative_glued_root_from_its_parent_is_move_root(make):
    """H3: the word scan keeps a quoted name whole even after an empty `''` (a relative name with spaces in it)."""
    parent, name = ROOT.rsplit("/", 1)
    value = make.format(n=name)
    v, ids = judge("$p=@{LiteralPath=%s; Destination='C:/x'}; Move-Item @p" % value, parent)
    assert v.decision == "deny" and ids[0] in ("S-MOVE-ROOT", "S-SAVE-STORE"), (v, ids)


# ---- Review of 3f10839 ------------------------------------------------------------------------------------------------
_HIDDEN_WRITERS = ("set {n} '{v}'", "sv {n} '{v}'", "Write-Output '{v}' | tee -Var {n}")


def _nested(writer):
    w = lambda n, v: writer.format(n=n, v=v)  # noqa: E731
    return [
        # B1: two and three levels; the INNER variable is rewritten without spelling `$q =`.
        "$q='C:/scratch'; %s; $d=\"$q/Data\"; Move-Item -LiteralPath $d -Destination 'C:/x'" % w("q", ROOT),
        "$r='C:/scratch'; %s; $q=\"$r\"; $d=\"$q/Data\"; Move-Item -LiteralPath $d -Destination 'C:/x'" % w("r", ROOT),
        "$r='C:/scratch'; %s; $q=\"$r/Data\"; $d=\"$q\"; Move-Item -LiteralPath $d -Destination 'C:/x'" % w("r", ROOT),
        # B1, destination half: a destination guessed inside the install while it is really elsewhere.
        "$q='%s/Data/sub'; %s; Move-Item -LiteralPath '%s/Data/x.txt' -Destination $q" % (ROOT, w("q", "C:/elsewhere"),
                                                                                          ROOT),
    ]


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [c for wr in _HIDDEN_WRITERS for c in _nested(wr)])
def test_a_rewritten_inner_variable_is_never_read_as_its_first_literal(command, cwd):
    v, ids = judge(command, cwd)
    assert v.decision == "deny" and ids and ids[0].startswith(("S-MOVE-ROOT", "S-DEL-")), (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [
    "$q='C:/scratch'; $d=\"$q/x\"; Move-Item -LiteralPath $d -Destination 'C:/y'",
    "$q='%s'; $d=\"$q/Data/x.txt\"; Move-Item -LiteralPath $d -Destination '%s/Data/y.txt'" % (ROOT, ROOT),
])
def test_a_certain_nested_variable_is_still_read(command, cwd):
    """The text guess still serves certain variables: a scratch move and a move inside Data stay allowed."""
    v, ids = judge(command, cwd)
    assert v.decision == "allow", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [
    # B2: PowerShell 7 continues the pipeline when the next code line starts with `|`.
    "$p=@{Destination='C:/x'}\n| %% { $_.LiteralPath='%s'; $_ }\nMove-Item @p" % DATA,
    "$p=@{Destination='C:/x'}\n\n   # note\n  | %% { $_.LiteralPath='%s'; $_ }\nMove-Item @p" % DATA,
    "$p=@{Destination='C:/x'}\r\n| %% { $_.LiteralPath='%s'; $_ }\r\nMove-Item @p" % DATA,
    "$p=@{Destination='C:/x'} `\n| %% { $_.LiteralPath='%s'; $_ }\nMove-Item @p" % DATA,
    "$p=@{Destination='C:/x'}\n<# c #> | %% { $_.LiteralPath='%s'; $_ }\nMove-Item @p" % DATA,
])
def test_a_table_continued_on_a_later_line_is_not_read(command, cwd):
    v, ids = judge(command, cwd)
    assert v.decision == "deny" and ids and ids[0] == "S-MOVE-ROOT", (v, ids)


@pytest.mark.parametrize("command", [
    # R1: a relative value glued or escaped, run from inside the install (from elsewhere it names another folder).
    "$p=@{LiteralPath=('Da'+'ta'); Destination='C:/x'}; Move-Item @p",
    "$p=@{LiteralPath=\"`Data\"; Destination='C:/x'}; Move-Item @p",
    "$p=@{LiteralPath=(\"`Da\"+'ta'); NewName='zz-old'}; Rename-Item @p",
])
def test_a_glued_or_escaped_relative_value_from_inside_is_move_root(command):
    v, ids = judge(command, ROOT)
    assert v.decision == "deny" and ids and ids[0] == "S-MOVE-ROOT", (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
def test_an_escaped_absolute_value_is_move_root(cwd):
    v, ids = judge("$p=@{LiteralPath=\"`%s\"; Destination='C:/x'}; Move-Item @p" % DATA, cwd)
    assert v.decision == "deny" and ids and ids[0] == "S-MOVE-ROOT", (v, ids)


def test_common_variable_keys_poison_only_inside_a_table_or_on_a_variable():
    from skyguard import assign
    for text in ('Write-Host "Error = $e"', "docker -e VAR=1", "curl -d in=1", "$h=@{Path='a=b; ov=c'}",
                 "Write-Output a; in = 1", "Write-Output a\nov = 1",
                 "$x=@{a=1}  # ov=1", "Write-Output 'ov = 1'", "$s = \"Out = 1\""):
        assert assign.poisoned(text, "powershell") == "", text
    for text in ("$h=@{OutVariable='p'}", "$h=@{'ov'='p'}", "$h=@{Path='a'; ev='p'}", "$h=@{Path='a'\n pv='p'}",
                 "$h = @{ x = @{ y = 1 }; OutVar = 'p' }", "$h.OutVariable = 'p'", "$h['pv']='p'",
                 "$h.Add('ov','p')", "$h.add(\"ErrorVariable\", 'p')"):
        assert assign.poisoned(text, "powershell") == "variable-key", text


def test_ps_splat_refuses_a_continued_table():
    from skyguard import assign
    for text in ("$p=@{Path='a'}\n| % { $_ }\nMove-Item @p", "$p=@{Path='a'}\n  # c\n\n | % {}",
                 "$p=@{Path='a'} `\n| % {}", "$p=@{Path='a'}\n<# c #>| % {}"):
        assert assign.ps_splat(text, "p") is None, repr(text)
    assert assign.ps_splat("$p=@{Path='a'}\n# c\nMove-Item @p", "p") == {"path": "a"}


@pytest.mark.parametrize("cwd", CWDS)
def test_a_root_in_a_here_string_value_is_move_root(cwd):
    """H3: a here-string's lines are no quoted words; the raw-text scan still finds the folder (with spaces too)."""
    v, ids = judge("$p=@{LiteralPath=@'\n%s\n'@; Destination='C:/x'}; Move-Item @p" % DATA, cwd)
    assert v.decision == "deny" and ids and ids[0] == "S-MOVE-ROOT", (v, ids)


def test_an_empty_value_beside_a_relative_root_name_is_move_root():
    """H3: an empty `''` in an unreadable table must not throw the word scan out of step for the name after it."""
    parent, name = ROOT.rsplit("/", 1)
    v, ids = judge("$p=@{Frob=''; LiteralPath='%s'; Destination='C:/x'}; Move-Item @p" % name, parent)
    assert v.decision == "deny" and ids and ids[0] in ("S-MOVE-ROOT", "S-SAVE-STORE"), (v, ids)


# ---- Review of 3d0de03: another splat writes the mover's variable through a key that is no literal @{} key ----------
_OTHER_SPLAT_WRITERS = (
    "$q=\"OutVariable=p\" | ConvertFrom-StringData",
    "$q=@{\"Out`Variable\"='p'}",
    "$q=@{<#c#> OutVariable='p'}",
    "$q=@{}; $q['Out'+'Variable']='p'",
    "$q=@{}; $q.Item('OutVariable')='p'",
    "$q='{\"OutVariable\":\"p\"}' | ConvertFrom-Json -AsHashtable",
)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("target", PROTECTED)
@pytest.mark.parametrize("writer", _OTHER_SPLAT_WRITERS)
def test_another_splat_that_may_write_the_movers_variable_fails_closed(writer, target, cwd):
    command = "$p=@{Force=$true}; %s; Write-Output '%s' @q; Move-Item @p -Destination 'C:/x'" % (writer, target)
    v, ids = judge(command, cwd)
    want = ("S-MOVE-ROOT", "S-SAVE-STORE") if target == ROOT else ("S-MOVE-ROOT",)
    assert v.decision == "deny" and ids and ids[0] in want, (v, ids)


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("command", [
    "$q=@{Force=$true}; $p=@{LiteralPath='C:/scratch/x'; Destination='C:/y'}; Move-Item @p; Get-Item 'C:/scratch' @q",
])
def test_other_certain_tables_keep_a_splat_readable(command, cwd):
    v, ids = judge(command, cwd)
    assert v.decision == "allow", (v, ids)


def test_ps_splat_needs_every_other_splat_certain_and_writing_no_variable():
    from skyguard import assign
    base = "$p=@{Path='a'}; %s; Move-Item @p"
    for other in ("$q=\"OutVariable=p\" | ConvertFrom-StringData; Get-Item x @q",        # not a literal table
                  "$q=@{OutVariable='z'}; Get-Item x @q",                               # writes a variable
                  "$q=@{Path='b'}; Get-Item x @q.Path",                                 # not a plain name
                  "Get-Item x @q"):                                                     # never assigned
        assert assign.ps_splat(base % other, "p") is None, other
    assert assign.ps_splat(base % "$q=@{Force=$true}; Get-Item x @q", "p") == {"path": "a"}
    assert assign.ps_splat("$p=@{Path='a'}; Move-Item @p; Move-Item @P", "p") == {"path": "a"}
    two = "$q=@{Destination='C:/y'}; $p=@{LiteralPath='C:/x'}; Move-Item @p @q"
    assert assign.ps_splat(two, "p") == {"literalpath": "C:/x"} and assign.ps_splat(two, "q") == {"destination": "C:/y"}


# ---- Review of b440293: the table reader and the variable-key poison must split entries at the same separators ------
_SEPARATORS = (";", "\r", "\n", "\r\n", " ;\r\n ", "\t\r")


@pytest.mark.parametrize("cwd", CWDS)
@pytest.mark.parametrize("target", PROTECTED)
@pytest.mark.parametrize("sep", _SEPARATORS, ids=repr)
def test_a_variable_key_after_any_entry_separator_fails_closed(sep, target, cwd):
    command = ("$p=@{Force=$true}; $q=@{Force=$true%sOutVariable='p'}; Write-Output '%s' @q; "
               "Move-Item @p -Destination 'C:/x'" % (sep, target))
    v, ids = judge(command, cwd)
    want = ("S-MOVE-ROOT", "S-SAVE-STORE") if target == ROOT else ("S-MOVE-ROOT",)
    assert v.decision == "deny" and ids and ids[0] in want, (v, ids)


def test_every_separator_the_table_reader_accepts_is_a_variable_key_boundary():
    """The invariant: for each character (and pair) _ps_table takes between two entries, a variable-writing key after
    it is poisoned, so the table is never certain."""
    from skyguard import assign
    candidates = [chr(c) for c in range(0, 0x80)] + ["\x85", "\u2028", "\u2029", "\r\n", " ;", ";\r", "\n\r"]
    accepted = []
    for sep in candidates:
        table = assign._ps_table("$q=@{A='1'%sB='2'}" % sep, "q")
        if table == {"a": "1", "b": "2"}:
            accepted.append(sep)
            assert assign._ps_table("$q=@{A='1'%sOutVariable='p'}" % sep, "q") is None, repr(sep)
            assert assign.poisoned("$q=@{A='1'%sOutVariable='p'}" % sep, "powershell") == "variable-key", repr(sep)
    assert {";", "\r", "\n"} <= set(accepted), accepted


@pytest.mark.parametrize("cwd", CWDS)
def test_a_comment_ends_at_a_lone_cr_for_the_variable_key_scan(cwd):
    """A `#` comment ends at CR too: a key after it is a key (the scalar `$d` is then not resolved as its literal)."""
    from skyguard import assign
    assert assign.poisoned("$h=@{A=1 # c\rOutVariable='d'}", "powershell") == "variable-key"
    command = ("$d='C:/scratch/x'; $h=@{A=1 # c\rOutVariable='d'}; Get-Item '%s' @h; "
               "Move-Item -LiteralPath $d -Destination 'C:/x'" % DATA)
    v, ids = judge(command, cwd)
    # never a silent move: refused, or (the parser reads the CR-split comment as a program it cannot name) asked
    assert v.decision in ("deny", "ask") and ids, (v, ids)
