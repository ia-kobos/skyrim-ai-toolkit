"""Move splat fix (2026-11-29): a whole-folder move or rename of a protected root folder (the install, Data, the
settings folder, Saves) is S-MOVE-ROOT however it is spelled -- a splatted hashtable (`Move-Item @p`, `mv @p`,
`move @p`, `Rename-Item @p`, `rni @p`, `ren @p`) included, from inside the install and from outside it. One save file
stays free (the save vault keeps every version). Every command here is parser input, never executed."""
import pytest

from test_review_guards import ROOT, Audit, paths, shell_rules

CONFIG = "C:/Review/Config"
ROOTS = paths.Roots(paths.path_to_regex(ROOT), paths.path_to_regex(CONFIG),
                    install_dirs=(ROOT.lower(),), config_dirs=(CONFIG.lower(),))
CWDS = (ROOT, "C:/scratch")
PROTECTED = (ROOT, ROOT + "/Data", CONFIG, CONFIG + "/Saves")


class Rules(Audit):
    def __init__(self):
        self.ids = []

    def rule(self, hook, rule_id, *args, **kwargs):
        self.ids.append(rule_id)


def judge(command, cwd):
    audit = Rules()
    v = shell_rules.decide(command, ROOTS, audit, cwd=cwd, shell="powershell", env={})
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
