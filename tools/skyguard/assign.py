r"""assign: same-command LITERAL assignments, for operands written as a variable (Plan 5 Task 7b).

    write_counts(text)                 -> {name (lower case): how many places in `text` may WRITE it}
    bash_value(raw)                    -> the literal value of a bash assignment's right-hand side, or None
    ps_assignment(segment)             -> (name, value) for `$name = 'literal'`, or None
    expand_word(raw, dialect, lookup)  -> the word with each $NAME / ${NAME} replaced, or None
    ps_splat(text, name)               -> {key (lower case): literal} of `$name = @{...}` for `@name`, or None
    normalize(text)                    -> text with backslash-newline joined and every quote/backslash removed
    poisoned(text, dialect)            -> the poison class that turns ALL resolution in the command off, or ""

Pure, stdlib only, Python 3.8. Linear: every regex is a bounded run or a single character class.

WHY. `D=/tmp/x; rm -rf "$D"` in a command that also names the install was denied as an unresolved delete: ~100
of ~190 such denies in the history were scratch paths. A variable is resolved only when the answer is CERTAIN;
anything less stays unresolved (the deny it was before). The FLOW half (which assignment reaches which use) is in
shellparse, which knows the statement structure; this module holds the TEXT half.

POLICY (Task 7b fix round 1, controller ruling): BROAD, CONSERVATIVE POISONING over precise modelling. Resolution is
a convenience -- it lifts false positives; a wrong resolution is a fail-open. So when in doubt the WHOLE command's
resolution is off (every variable operand unresolved, the deny it was). poisoned() reads the command after
normalize() -- backslash-newline continuations joined, then every quote and backslash removed from every word,
regardless of quoting (`"source"`, `so''urce`, `\source`, `rea\<newline>d` all read as the word) -- and poisons
when any statement contains:
  - bash: a function definition (`name()`, `function name`); at command position (after separators, `then`/`do`/
    `else`/`!`/`time`/`if`/`while`/`until`, leading assignments, and `builtin`/`command`/`exec` with or without
    options) `trap`, `eval`, `source`, `.`, `read`, `readarray`, `mapfile`, `getopts`, `declare`, `typeset`,
    `local`, `readonly`, `unset`, `let`, or `export` with a `$`-word; `printf` with a `-v` option (also `-vNAME`);
    `wait` with `-p`; `(( ... = ... ))` / `$(( ... = ... ))`; `${NAME:=...}` / `${NAME=...}`; an array assignment
    (`N[i]=`, `N=(...)`); a name written through `$` (`$N=`);
  - PowerShell: any `*-Variable` cmdlet or alias (`sv`, `nv`, `gv`, `clv`, `rv`, `set-variable`, ...); the
    `variable:` drive anywhere (so Set-Item/New-Item/Set-Content/Add-Content/Clear-Item on it); any parameter that is
    a prefix (2+ letters) of -OutVariable/-ErrorVariable/-WarningVariable/-InformationVariable/-PipelineVariable or
    one of -ov/-ev/-wv/-iv/-pv; `.Value =`; `[ref]`; `PSVariable`, `SessionState`, `InvokeScript`; `iex` /
    `Invoke-Expression`; `&` or `.` followed by a variable, a quoted command or a scriptblock; a scriptblock
    assigned (`= {`); a scope prefix `$script:` / `$global:` / `$private:` / `$using:` / `$local:`;
  - cmd: never resolves at all (it expands %K% when the line is read, before `set` runs), which covers delayed
    expansion (`!VAR!`), `for /f ... set` and `call` a fortiori.
shellparse also turns a scanner's resolution off when a closing keyword (`fi`/`done`/`}`) has no opener.

WHAT COUNTS AS ONE LITERAL ASSIGNMENT. shellparse records `NAME=literal` (bash) or `$name = 'literal'`
(PowerShell) only when ALL of these hold, else the name stays unresolved:
  - write_counts(<the whole command>) says the name is written exactly ONCE (case-insensitively) -- any second
    write anywhere (a reassignment before or after the use, a `for`/`read`/`foreach` variable, `export`, `local`,
    `declare`, `unset`, `N+=x`, `N++`, `exec {N}>`, PowerShell `$n =`, Set-Variable, -OutVariable, a function
    parameter, a write inside a string or heredoc body) makes it unresolved: over-counting is safe (the forms
    POLICY lists poison the whole command anyway);
  - the value is a plain literal: no `$`, backtick, command substitution, unquoted `~` or backslash; PowerShell:
    a single- or double-quoted string with no `$` and no backtick;
  - it is a statement of its own in the ROOT command (not inside `bash -c`, eval, a backtick or a heredoc), in
    the top-level statement list (not inside `( )`, `$( )`, `{ }`, if/while/until/for/select/case or a
    function body), not in a pipeline, not backgrounded with `&`, and not after a `||`;
  - poisoned() finds nothing in the whole command (POLICY above), and no closing keyword lacks its opener.
A use resolves when it comes after the assignment: in a later statement (the assignment was FIRST in its own
`&&` list, so it always ran), or later in the same pure `&&` chain. cmd.exe never resolves: `set K=v & rd %K%`
expands %K% when the LINE is read, before `set` runs.
"""
from __future__ import annotations

import functools
import re
from typing import Callable, Dict, Optional, Tuple

# ------------------------------------------------------------------------------------------------- write counting
_IDENT = r"[A-Za-z_][A-Za-z0-9_]{0,63}"
# bash/cmd/python-ish `N=`, `N+=`, `N[i]=`, `N = ` (arithmetic, python, PowerShell without `$`): over-counting is safe
_W_PLAIN = re.compile(r"(?<![\w$])(" + _IDENT + r")(?:\[[^\]\n]{0,200}\])?[ \t]{0,64}(?:[-+*/%&|^]|<<|>>|\?\?)?=")
# PowerShell `$n =`, `$script:n +=`, `${n} =`
_W_DOLLAR = re.compile(r"\$\{?(?:[A-Za-z]{1,32}:)?(" + _IDENT + r")\}?[ \t]{0,64}(?:[-+*/%]|\?\?)?=")
_W_FD = re.compile(r"\{(" + _IDENT + r")\}[<>]")                            # exec {N}>f allocates an fd into N
_W_INC = re.compile(r"(?<![\w])(" + _IDENT + r")(?:\+\+|--)|(?:\+\+|--)\$?(" + _IDENT + r")")
_PIECE = re.compile(r"[^;&|\n]+")
# A statement that names one of these may write ANY name it mentions.
_KW_BASH = re.compile(r"(?<![\w$-])(?:read|readarray|mapfile|getopts|unset|declare|typeset|local|export|readonly|"
                      r"let|for|select|coproc)(?![\w-])")
_KW_PS = re.compile(r"(?<![\w$-])(?:set-variable|new-variable|clear-variable|remove-variable|sv|nv|clv|rv|"
                    r"foreach|param|function|filter|variable:|\[ref\]|psvariable|set|tee-object|-variable|-bindingvariable|"
                    r"-outvariable|-ov|-errorvariable|-ev|"
                    r"-warningvariable|-wv|-informationvariable|-iv|-pipelinevariable|-pv)(?![\w-])", re.IGNORECASE)
_ANY_IDENT = re.compile(_IDENT)
_BARE_IDENT = re.compile(r"(?<![\w$])(?<!\$\{)(" + _IDENT + r")")


# Names the shell sets itself, or refuses to assign: `PWD=/tmp; cd Data; rm "$PWD/x"` deletes Data/x (cd rewrote
# PWD), and PowerShell's `$HOME = 'x'` fails (read-only), leaving the real home. Never resolved, either dialect.
SPECIAL = frozenset((
    "pwd", "oldpwd", "home", "ifs", "path", "cdpath", "random", "srandom", "seconds", "lineno", "bashpid",
    "epochseconds", "epochrealtime", "uid", "euid", "ppid", "groups", "funcname", "bash_source", "bash_lineno",
    "bash_argv", "bash_argc", "bash_command", "dirstack", "pipestatus", "histcmd", "shlvl", "reply", "optind",
    "optarg", "opterr", "_", "bash_rematch",
    "args", "consolefilename", "error", "event", "eventargs", "eventsubscriber", "executioncontext", "false",
    "foreach", "host", "input", "iscoreclr", "islinux", "ismacos", "iswindows", "lastexitcode", "matches",
    "myinvocation", "nestedpromptlevel", "null", "pid", "profile", "psboundparameters", "pscmdlet",
    "pscommandpath", "psculture", "psdebugcontext", "psedition", "pshome", "psitem", "psscriptroot",
    "pssenderinfo", "psuiculture", "psversiontable", "sender", "shellid", "stacktrace", "switch", "this", "true",
    "userprofile", "homedrive", "homepath"))


def write_counts(text: str) -> Dict[str, int]:
    """name (lower case) -> number of places in `text` that may write it. An OVER-count: anything that might be a
    write counts, because a name written more than once is never resolved."""
    out: Dict[str, int] = {}

    def add(name: str) -> None:
        k = name.lower()
        out[k] = out.get(k, 0) + 1
    for rx in (_W_PLAIN, _W_DOLLAR, _W_FD):
        for m in rx.finditer(text):
            add(m.group(1))
    for m in _W_INC.finditer(text):
        add(m.group(1) or m.group(2))
    for p in _PIECE.finditer(text):
        piece = p.group()
        if _KW_PS.search(piece):
            for m in _ANY_IDENT.finditer(piece):                  # PowerShell: `foreach ($x in ...)` writes $x
                add(m.group())
        elif _KW_BASH.search(piece):
            for m in _BARE_IDENT.finditer(piece):                 # bash: `for x in "$SP"/*` writes x, reads SP
                add(m.group(1))
    return out


# ------------------------------------------------------------------------------------------------- poisoning
_CONT = re.compile(r"[\\`]\r?\n")                       # bash / PowerShell line continuation
_DEQUOTE = str.maketrans("", "", "'\"\\`\u2018\u2019\u201a\u201b\u201c\u201d\u201e")


def normalize(text: str) -> str:
    """Continuations joined, then every quote, backtick and backslash removed (regardless of quoting): `"source"`,
    `so''urce`, `\\source` and `rea\\<newline>d` all read as the plain word."""
    return _CONT.sub("", text).translate(_DEQUOTE)


_STMT = re.compile(r"[^;&|\n(){}]+")
_FUNC_DEF = re.compile(r"[\w.:+-]\s{0,64}\(\s{0,64}\)|(?:^|[\s;&|(){}])function\s")
_DEFAULT_SET = re.compile(r"\$\{" + _IDENT + r":?=")
_ARRAY_SET = re.compile(r"(?<![\w$])" + _IDENT + r"(?:\[[^\]\n]{0,200}\]\+?=|\+?=\()")
_DOLLAR_NAME_SET = re.compile(r"\$\{?" + _IDENT + r"\}?\+?=(?!=)")
_ASSIGN_WORD = re.compile(_IDENT + r"(?:\[[^\]]{0,200}\])?\+?=")
_PREFIX_WORDS = frozenset(("then", "do", "else", "elif", "if", "while", "until", "!", "time", "coproc", "builtin",
                           "command", "exec", "nohup", "sudo"))
_OPTION_TAKERS = frozenset(("builtin", "command", "exec", "time"))
_POISON_COMMANDS = frozenset(("trap", "eval", "source", ".", "read", "readarray", "mapfile", "getopts", "declare",
                              "typeset", "local", "readonly", "unset", "let"))
_PRINTF_V = re.compile(r"-[A-Za-z]{0,8}v")
_WAIT_P = re.compile(r"-[A-Za-z]{0,8}p")
_PS_VAR_CMDLET = re.compile(r"(?<![\w-])(?:set|new|get|clear|remove)-variable(?![\w-])|(?<![\w$-])(?:sv|nv|gv|clv|rv)"
                            r"(?![\w-])", re.IGNORECASE)
# Review of 54a1dae (H2): writers of a variable that never spell `$name`. Tee-Object / tee writes one with -Variable
# (any prefix from -va); a splat or hashtable key may be a common variable parameter (`@{OutVariable='p'}`, `ov=`);
# PowerShell takes the en/em dashes and the horizontal bar as `-`; Import-LocalizedData -BindingVariable writes one.
# (`set p ...`, Set-Variable's alias, is counted as a write of p by write_counts, which every resolution checks.)
_PS_DASH = "-\u2013\u2014\u2015"
_PS_TEE_VAR = re.compile(r"[" + _PS_DASH + r"]va[a-z]{0,6}(?![\w-])", re.IGNORECASE)
# Review of 3f10839 (narrowing): such a key counts only inside a `@{...}` table (read with its quotes, so `"Error = $e"`,
# `docker -e VAR=1` and `curl -d in=1` are not keys) or set on a variable (`$h.OutVariable =`, `$h['ov'] =`,
# `$h.Add('ov', ...)`), which a splat (`Get-Item x @h`) then hands over.
_SQ = "'\u2018\u2019\u201a\u201b"
_DQ = '"\u201c\u201d\u201e'
_TABLE_KEY = re.compile("[ \t\r\n;]*[" + _SQ + _DQ + "]?([A-Za-z]{2,32})[" + _SQ + _DQ + "]?[ \t]{0,64}=(?!=)")
_MEMBER_KEY = re.compile("\\$[A-Za-z_][A-Za-z0-9_]{0,63}(?:\\.([A-Za-z]{2,32})[ \t]{0,64}=(?!=)"
                         "|\\[[ \t]{0,64}[" + _SQ + _DQ + "]?([A-Za-z]{2,32})[" + _SQ + _DQ + "]?[ \t]{0,64}\\][ \t]{0,64}=(?!=)"
                         "|\\.add\\([ \t]{0,64}[" + _SQ + _DQ + "]?([A-Za-z]{2,32}))", re.IGNORECASE)


def _variable_word(word: str) -> bool:
    """A common variable parameter, by name or alias or a prefix of one (`OutVariable`, `ov`, `outvar`, `Variable`)."""
    w = word.lower()
    return w in _PS_VAR_ALIASES or any(v.startswith(w) for v in _PS_VAR_PARAMS + ("variable",))


def _variable_key(text: str) -> bool:
    """A common variable parameter as a key of a `@{...}` table, or set on a hashtable variable (see above). Linear: one
    pass that tracks quotes, comments and nested braces."""
    if any(_variable_word(next(g for g in m.groups() if g)) for m in _MEMBER_KEY.finditer(text)):
        return True
    stack, i, n = [], 0, len(text)

    def key_at(j: int) -> bool:
        m = _TABLE_KEY.match(text, j)
        return bool(m) and _variable_word(m.group(1))
    while i < n:
        c = text[i]
        if c in _SQ:
            i += 1
            while i < n and not (text[i] in _SQ and not text.startswith("''", i)):
                i += 2 if text.startswith("''", i) else 1
        elif c in _DQ:
            i += 1
            while i < n and text[i] not in _DQ:
                i += 2 if text[i] == "`" else 1
        elif c == "`":
            i += 1
        elif c == "#" and (i == 0 or text[i - 1].isspace()):
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        elif c == "@" and text.startswith("{", i + 1):
            stack.append("table")
            if key_at(i + 2):
                return True
            i += 1
        elif c == "{":
            stack.append("block")
        elif c == "}":
            if stack:
                stack.pop()
        # Review of b440293: a key boundary is every entry separator _ps_table accepts (_PS_HASH_SEP, _PS_HASH_KEY):
        # `;`, CR and LF. A lone CR was a separator there and none here, so `@{Force=$true<CR>OutVariable='p'}` read
        # as a certain table that writes no variable.
        elif c in ";\r\n" and stack and stack[-1] == "table" and key_at(i + 1):
            return True
        i += 1
    return False
_PS_PSDEFAULT = re.compile(r"psdefaultparametervalues", re.IGNORECASE)
_PS_WORDS = re.compile(r"variable:|\[ref\]|psvariable|sessionstate|invokescript|\.value\s{0,64}=(?!=)"
                       r"|(?<![\w-])(?:iex|invoke-expression)(?![\w-])|\$\{?(?:script|global|private|using|local):"
                       r"|=\s{0,64}\{|(?:^|[\s;|(){}=])[&.]\s{0,64}[${]", re.IGNORECASE)
_PS_QUOTED_CALL = re.compile("(?:^|[\\s;|(){}=])[&.]\\s{0,64}['\"\u2018\u2019\u201a\u201b\u201c\u201d\u201e]")
_PS_PARAM = re.compile(r"(?<![\w\-\u2013\u2014\u2015])[\-\u2013\u2014\u2015]([A-Za-z]{2,32})(?![\w-])")
_PS_VAR_PARAMS = ("outvariable", "errorvariable", "warningvariable", "informationvariable", "pipelinevariable",
                  "bindingvariable")
_PS_VAR_ALIASES = frozenset(("ov", "ev", "wv", "iv", "pv"))


def _command_word(tokens):
    """(the command word, the words after it) of one statement: leading keywords, prefix words, their options and
    assignment words skipped."""
    k, after_taker = 0, False
    while k < len(tokens):
        t = tokens[k]
        if t in _PREFIX_WORDS:
            after_taker = t in _OPTION_TAKERS
        elif after_taker and t.startswith("-"):
            pass
        elif _ASSIGN_WORD.match(t):
            after_taker = False
        else:
            break
        k += 1
    return (tokens[k], tokens[k + 1:]) if k < len(tokens) else ("", [])


# guard3 (v4.0.0 review LOW-5, user-approved precision): an eval of ONE variable (`eval "$c"`, `iex $c`,
# `Invoke-Expression -Command $c`, `$c | iex`) runs the text that variable holds. When that text is a same-command
# literal, every write it makes is spelled in the command (write_counts counts it), so it is no poison. poisoned()
# with `evals` (a list) DEFERS these statements, appending one name per statement; shellparse then proves each one is
# a certain literal holding no poison itself, or turns resolution off ("eval") exactly as before.
_EVAL_VAR = re.compile(r"\$\{?(" + _IDENT + r")\}?")
_PS_IEX_VAR = re.compile(r"(?:^|(?<=[\s;|(){}]))(?:iex|invoke-expression)[ \t]{1,64}(?:-c[a-z]{0,6}[ \t]{1,64})?"
                         r"\$\{?(" + _IDENT + r")\}?(?=[ \t]{0,64}(?:$|[;\n)}]))", re.IGNORECASE | re.MULTILINE)
_PS_PIPE_IEX = re.compile(r"(?:^|(?<=[\s;(){}]))\$\{?(" + _IDENT + r")\}?[ \t]{0,64}\|[ \t]{0,64}"
                          r"(?:iex|invoke-expression)(?=[ \t]{0,64}(?:$|[;\n)}]))", re.IGNORECASE | re.MULTILINE)


def poisoned(text: str, dialect: str, evals=None) -> str:
    """The first poison class found in the command (see POLICY), or "" when resolution may run. cmd: always.
    evals: a list to defer eval-of-one-variable statements into (see _EVAL_VAR above); None poisons them."""
    if dialect not in ("bash", "powershell"):
        return "cmd"
    t = normalize(text)
    if dialect == "powershell" and evals is not None:
        for rx in (_PS_IEX_VAR, _PS_PIPE_IEX):
            evals += [m.group(1).lower() for m in rx.finditer(t)]
            t = rx.sub(" ", t)
    if dialect == "bash":
        if _FUNC_DEF.search(t):
            return "function"
        for rx, why in ((_DEFAULT_SET, "default-assign"), (_ARRAY_SET, "array"), (_DOLLAR_NAME_SET, "indirect")):
            if rx.search(t):
                return why
    else:
        if _PS_VAR_CMDLET.search(t):
            return "variable-cmdlet"
        if _PS_WORDS.search(t):
            return "powershell-scope"
        if _PS_QUOTED_CALL.search(_CONT.sub("", text)):
            return "quoted-call"
        for m in _PS_PARAM.finditer(t):
            p = m.group(1).lower()
            if p in _PS_VAR_ALIASES or any(v.startswith(p) for v in _PS_VAR_PARAMS):
                return "variable-parameter"
        if _variable_key(_CONT.sub("", text)):
            return "variable-key"
        if _PS_PSDEFAULT.search(t):
            return "psdefaultparametervalues"
    if dialect == "bash":
        for p in _PIECE.finditer(t):
            piece = p.group()
            i = piece.find("((")
            if i >= 0 and "=" in piece[i:]:
                return "arithmetic"                         # (( D = 1 )), $(( D = 1 )), let-like
    for s in _STMT.finditer(t):
        word, rest = _command_word(s.group().split())
        w = word.lower() if dialect == "powershell" else word
        if w == ".":
            return "dot-source"
        if dialect != "bash":
            if w in ("tee", "tee-object") and any(_PS_TEE_VAR.match(r) for r in rest):
                return "tee-variable"
            continue
        if w == "eval" and evals is not None and len(rest) == 1 and _EVAL_VAR.fullmatch(rest[0]):
            evals.append(_EVAL_VAR.fullmatch(rest[0]).group(1))
            continue
        if w in _POISON_COMMANDS:
            return w
        if w == "export" and any("$" in r for r in rest):
            return "export"
        if w == "printf" and any(_PRINTF_V.match(r) for r in rest):
            return "printf-v"
        if w == "wait" and any(_WAIT_P.match(r) for r in rest):
            return "wait-p"
    return ""


# 4.3.2 (item 5): writers a bash destination GUESS cannot follow. Narrower than poisoned() on purpose: the move rule's
# destination guess reads the command's own `N=value` text (deletes._landing), and turning it off for a whole command
# (a function or a dot-source anywhere) newly refused 6 ordinary moves in 47,332 real commands. Here only the NAMES
# these forms may write lose the guess.
_HIDDEN_KW = frozenset(("read", "readarray", "mapfile", "getopts", "declare", "typeset", "local", "readonly", "export",
                        "unset", "let", "for", "select", "coproc"))
_PLAIN_KW = frozenset(("export", "local", "declare", "readonly"))      # `export N=v` is the plain assignment it spells
_PLAIN_WORD = re.compile(_IDENT + r"=")
_HIDDEN_FORMS = re.compile(r"\$\{(" + _IDENT + r"):?="                  # ${N:=v} / ${N=v}
                           r"|(?<![\w$])(" + _IDENT + r")\[[^\]\n]{0,200}\]\+?="  # N[i]=
                           r"|(?<![\w$])(" + _IDENT + r")\+="                     # N+=x, N+=(..)
                           r"|(?<![\w$])(" + _IDENT + r")=\("                     # N=(..)
                           r"|\{(" + _IDENT + r")\}[<>]")                         # exec {N}>f
ANY_NAME = "*"                                                       # a writer whose target name is itself a variable


_IDENT_RX = re.compile(_IDENT)


def _write_targets(word, rest):
    """The words of a hidden-writer statement that NAME what it writes (review F5: a `$` elsewhere, as in
    `for f in "$@"` or `read -r x <<< "$y"`, names nothing): the word after `for`/`select`, the operand of
    `printf -v` / `wait -p`, every other non-option word before a redirection."""
    if word in ("for", "select"):
        return rest[:1]
    if word in ("printf", "wait"):
        flag = "v" if word == "printf" else "p"
        out = []
        for i, r in enumerate(rest):
            if r.startswith("-") and flag in r[1:]:
                tail = r[r.index(flag, 1) + 1:]
                out.append(tail if tail else (rest[i + 1] if i + 1 < len(rest) else ""))
        return out
    out, skip = [], ""
    for r in rest:
        if skip:                                   # the file or word a bare redirection operator takes
            if "$" in r and skip.lstrip("0123456789") in ("<", ">", ">>"):
                out.append(r)                      # fail closed: quotes are gone here, so `read -p "> " "$n"`
            skip = ""                              # reads `>` as an operator (review of d4d614a, F1); a `<<<`
            continue                               # here-string's word is always data
        if _REDIRECT.fullmatch(r):
            skip = r
            continue
        if _REDIRECT.match(r):                     # a redirection glued to its file (`<f`, `<<<$y`, `2>/dev/null`)
            continue
        if not r.startswith("-"):
            out.append(r)
    return out


# A redirection operator, alone or glued to its target (review of 4b19003: `read <f "$n"` stopped the scan at `<f`).
_REDIRECT = re.compile(r"[0-9]{0,2}(?:<<<|<<-?|<>|<&|>&|>>|>\||&>>|&>|<|>)")
_AMP_REDIRECT = re.compile(r"([0-9]{0,2}[<>])&|&(>>?)|(>)\|")


def _unamp(m):
    return (m.group(1) or m.group(2) or m.group(3)) + " "


def _statement_writes(t: str) -> set:
    """The hidden writes bash_hidden_writes finds statement by statement in normalised text `t`."""
    out, plain = set(), set()
    for s in _STMT.finditer(t):
        tokens = s.group().split()
        k = 0
        while k < len(tokens) and tokens[k] in _PREFIX_WORDS:            # then, do, !, time, coproc, ...
            if tokens[k] == "coproc" and k + 1 < len(tokens) and _IDENT_RX.fullmatch(tokens[k + 1]):
                out.add(tokens[k + 1].lower())                           # `coproc D { ...; }` writes D (review F4)
            k += 1
        # A second plain `N=` (review of d42c0eb, F5): counted only where it IS an assignment -- the words before the
        # command word, or after a plain export/local/declare/readonly -- so `echo "B=$B"` writes nothing.
        word, rest = _command_word(tokens)
        assigns = [w for w in tokens[k:len(tokens) - len(rest) - (1 if word else 0)] if _ASSIGN_WORD.match(w)]
        if word in _PLAIN_KW:
            assigns += [w for w in rest if _PLAIN_WORD.match(w)]
        for w in assigns:
            name = _IDENT_RX.match(w).group().lower()
            out.add(name) if name in plain else plain.add(name)
        # `export D="a b"` reads as `export D=a b` here (quotes are gone), so a plain statement is one whose first word
        # is `N=` and that has no option: a bare name in it (`export D=a B`) keeps its value.
        if word in _PLAIN_KW and rest and _PLAIN_WORD.match(rest[0]) and not any(r.startswith("-") for r in rest):
            continue
        if word in ("eval", "trap"):
            # A literal `eval D=/tmp` or `trap 'D=/tmp' DEBUG` assigns where the text guess cannot see it (review of
            # 4b19003): every assignment word in its text is a hidden write.
            for r in rest:
                m = _ASSIGN_WORD.match(r)
                if m:
                    out.add(_IDENT_RX.match(r).group().lower())
        if (word in _HIDDEN_KW or (word == "printf" and any(_PRINTF_V.match(r) for r in rest))
                or (word == "wait" and any(_WAIT_P.match(r) for r in rest))):
            if any("$" in r for r in _write_targets(word, rest)):
                out.add(ANY_NAME)                                        # `printf -v "$n"`: any name may be written
            out.update(m.group(1).lower() for m in _BARE_IDENT.finditer(" ".join(rest)))
    return out


def bash_hidden_writes(text: str) -> frozenset:
    """Lower-cased names a bash command may write other than by a plain `N=value` (or `export|local|declare|readonly
    N=value` with no option): read/mapfile/getopts/declare -n/for/select/let/unset/export N/..., printf -v, wait -p,
    `${N:=}`, `N+=`, arrays, `exec {N}>`, and any name inside `(( ))`. An over-count only loses a guess."""
    t = normalize(text)
    out = set()
    for m in _HIDDEN_FORMS.finditer(t):
        out.add(next(g for g in m.groups() if g).lower())
    for p in _PIECE.finditer(t):
        piece = p.group()
        i = piece.find("((")
        if i >= 0:
            out.update(m.group(1).lower() for m in _BARE_IDENT.finditer(piece[i:]))
    # `2>&1`, `<&3`, `&>f`, `&>>f` and `>|f` split a statement at their `&`/`|` (review of d4d614a, F2), but
    # spelling them as plain operators also joins a background `&` after a quoted `>` (`echo ">"& read D`): both
    # readings, unioned, so this can only add names (review of 3695a58).
    out |= _statement_writes(t) | _statement_writes(_AMP_REDIRECT.sub(_unamp, t))
    return frozenset(out | SPECIAL | _BASH_IMPLICIT)                     # REPLY, OPTARG, OLDPWD, MAPFILE, ...


# Names bash itself sets that SPECIAL does not hold (review: in SPECIAL they would also stop a PowerShell `$mapfile`
# resolving): `mapfile`/`readarray` with no name write MAPFILE, an unnamed coproc writes COPROC.
_BASH_IMPLICIT = frozenset(("mapfile", "coproc"))


# 4.3.2 (item 9): a path built in pieces. `$t='C:\x'; $t+='\Skyrim VR'; Remove-Item $t -Recurse` (also bash `t+=`,
# `t="$t/x"`, PowerShell `$t = $t + 'x'`) writes t more than once, so t never resolves, and the unresolved-delete
# fallback looks for a protected path SPELLED in the text, which a split name never is. append_readings() gives the
# command text with t replaced by each value it may hold, for that fallback only: it can add a refusal, never lift one.
# Every value is its own reading (review lesson from X4: a set of values read once more later must show every value).
_APPENDED = re.compile(r"(?<![\w$])\$?\{?(" + _IDENT + r")\}?[ \t]{0,64}\+=(?!\()")
_SELF_CONCAT = re.compile(r"(?<![\w$])\$?(" + _IDENT + r")[ \t]{0,64}=[ \t]{0,64}[\"(]?[ \t]{0,64}\$(?:\{(" + _IDENT
                          + r")\}|(" + _IDENT + r")(?![\w]))", re.IGNORECASE)
_LIT = r"(?:'([^'\n]{0,512})'|\"([^\"$`\n]{0,512})\"|([^\s;&|\"'`()$+]{1,512}))"
MAX_APPENDED_NAMES = 16
MAX_VALUES = 16
MAX_TEXT = 20000                               # characters: the readings are full-text copies (bounded memory/time)
MAX_READINGS = 64                              # full-text readings per command, fully built values first
if MAX_READINGS < 2 * MAX_APPENDED_NAMES:      # every name's fully built value (2 readings each) must always fit
    raise ValueError("MAX_READINGS must cover two readings per appended name")


def _writes_in_order(t: str, name: str):
    """(kind, literal) for each write of `name` in text order: ("set", v) for `N=v` / `$N = 'v'`, ("add", v) for
    `N+=v` / `$N += 'v'` / `N="$N"v` / `$N = $N + 'v'`, ("set", None) for any other write (value unknown)."""
    n = re.escape(name)
    rx = re.compile(r"(?<![\w$])\$?\{?" + n + r"\}?[ \t]{0,64}(\+?)=(?![=(~])[ \t]{0,64}(?=(.{0,600}))", re.IGNORECASE)
    out = []
    for m in rx.finditer(t):
        rhs = m.group(2)
        if m.group(1):
            lit = re.match(_LIT, rhs)
            out.append(("add", next((g for g in lit.groups() if g is not None), "") if lit else None))
            continue
        self_ref = re.match(r"[\"(]?[ \t]{0,64}\$(?:\{" + n + r"\}|" + n + r"(?![\w]))[ \t]{0,64}(?:\+[ \t]{0,64})?", rhs,
                            re.IGNORECASE)
        if self_ref:
            rest = rhs[self_ref.end():]
            lit = re.match(r"([^\"$`\n]{1,512})\"" if rhs.startswith('"') else _LIT, rest)
            out.append(("add", next((g for g in lit.groups() if g is not None), "") if lit else None))
            continue
        lit = re.match(_LIT, rhs)
        out.append(("set", next((g for g in lit.groups() if g is not None), "") if lit else None))
    return out


def append_readings(text: str):
    """The command text with each variable built in pieces (see above) replaced by each value it may hold: every base
    value, with each later append applied or not, in order. Bounded: MAX_APPENDED_NAMES names, MAX_VALUES values each.
    Both dialects' spellings are read in any command (an extra reading only adds a refusal)."""
    if len(text) > MAX_TEXT:
        return                                 # bounded cost: a huge command keeps only the plain fallback
    names = []
    for m in _APPENDED.finditer(text):
        names.append(m.group(1))
    for m in _SELF_CONCAT.finditer(text):
        if m.group(1).lower() == (m.group(2) or m.group(3)).lower():
            names.append(m.group(1))
    per_name = []
    for name in list(dict.fromkeys(n.lower() for n in names))[:MAX_APPENDED_NAMES]:
        values, full = [""], ""                # a value set elsewhere (`read t`) is unknown: appends alone still count
        for kind, lit in _writes_in_order(text, name):
            if kind == "set":
                if lit is not None:
                    values = values + [lit]    # a write that may not run (`if`) keeps the earlier values too
                    full = lit
            elif lit:
                values = values + [v + lit for v in values]
                full += lit
            # Bounded, but the value with every write applied in order always stays (release review: the 16 kept
            # were the EARLIEST combinations, so a fifth append lost the whole path).
            values = list(dict.fromkeys([full] + values))[:MAX_VALUES]
        ref = re.compile(r"\$(?:\{" + re.escape(name) + r"\}|" + re.escape(name) + r"(?![\w]))", re.IGNORECASE)
        per_name.append((ref, [v for v in values if v]))
    # Every name's fully built value first, then the partial ones, round by round, at most MAX_READINGS in all (review
    # F8: 16 names x 15 values x 2 readings of a 20 KB text took 0.56 s on a loaded machine; an allowed command pays all).
    left = MAX_READINGS
    for i in range(MAX_VALUES):
        for ref, values in per_name:
            if i < len(values) and left > 0:
                v = values[i]
                left -= 2                      # bare for `"$t/Data"`, quoted for `$t + 'rim VR'` (joined later)
                yield ref.sub(lambda _m, v=v: v, text)
                yield ref.sub(lambda _m, v=v: "'" + v + "'", text)


# ------------------------------------------------------------------------------------------------- values
_DQ_ESC = '$`"\\'


def bash_value(raw: str) -> Optional[str]:
    """The literal a bash assignment stores for the right-hand side `raw`; None when it is not a plain literal
    (an expansion, a substitution, an unquoted `~` (tilde expansion) or backslash, a `$'..'` string)."""
    out, i, n = [], 0, len(raw)
    while i < n:
        c = raw[i]
        if c == "'":
            j = raw.find("'", i + 1)
            if j < 0:
                return None
            out.append(raw[i + 1:j])
            i = j + 1
        elif c == '"':
            j = i + 1
            while True:
                if j >= n:
                    return None
                d = raw[j]
                if d == '"':
                    break
                if d in "$`":
                    return None
                if d == "\\" and j + 1 < n and (raw[j + 1] in _DQ_ESC or raw[j + 1] == "\n"):
                    if raw[j + 1] != "\n":
                        out.append(raw[j + 1])
                    j += 2
                    continue
                out.append(d)
                j += 1
            i = j + 1
        elif c in "$`\\~(){}" or c.isspace():
            return None
        else:
            out.append(c)
            i += 1
    return "".join(out)


_PS_ASSIGN = re.compile(r"""[ \t]*\$(""" + _IDENT + r""")[ \t]*=[ \t]*(?:'((?:[^'‘’‚‛]|'')*)'"""
                        r"""|"([^"`$“”„]*)")[ \t\r]*""")


def ps_assignment(segment: str) -> Optional[Tuple[str, str]]:
    """(name, value) when the statement is exactly `$name = 'literal'` / `$name = "literal"`; else None."""
    m = _PS_ASSIGN.fullmatch(segment)
    if not m:
        return None
    if m.group(2) is not None:
        return m.group(1), m.group(2).replace("''", "'")
    return m.group(1), m.group(3)


# ------------------------------------------------------------------------------------------------- uses
_NAME_AT = re.compile(_IDENT)
_UNSAFE_UNQUOTED = re.compile(r"[\s*?\[\]{}]")          # word splitting / globbing would change an unquoted use


def _var_at(raw: str, i: int) -> Tuple[Optional[str], int]:
    """`raw[i] == "$"`: the plain name of `$NAME` or `${NAME}` and the index after it; (None, _) otherwise."""
    if raw.startswith("{", i + 1):
        m = _NAME_AT.match(raw, i + 2)
        if m and raw.startswith("}", m.end()):
            return m.group(), m.end() + 1
        return None, i
    m = _NAME_AT.match(raw, i + 1)
    if m:
        return m.group(), m.end()
    return None, i


def _bash_word(raw: str, lookup: Callable[[str], Optional[str]], split_safe: bool) -> Optional[str]:
    out, i, n = [], 0, len(raw)
    while i < n:
        c = raw[i]
        if c == "'":
            j = raw.find("'", i + 1)
            if j < 0:
                return None
            out.append(raw[i + 1:j])
            i = j + 1
        elif c == '"':
            j = i + 1
            while True:
                if j >= n:
                    return None
                d = raw[j]
                if d == '"':
                    break
                if d == "`":
                    return None
                if d == "$":
                    name, k = _var_at(raw, j)
                    v = lookup(name) if name else None
                    if v is None:
                        return None
                    out.append(v)
                    j = k
                    continue
                if d == "\\" and j + 1 < n and (raw[j + 1] in _DQ_ESC or raw[j + 1] == "\n"):
                    if raw[j + 1] != "\n":
                        out.append(raw[j + 1])
                    j += 2
                    continue
                out.append(d)
                j += 1
            i = j + 1
        elif c == "$":
            name, k = _var_at(raw, i)
            v = lookup(name) if name else None
            if v is None or v == "" or _UNSAFE_UNQUOTED.search(v) or not split_safe:
                return None                                     # split or globbed: not the one path it reads as
            out.append(v)
            i = k
        elif c in "`\\" or (c == "~" and i == 0):
            return None
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _ps_word(raw: str, lookup: Callable[[str], Optional[str]]) -> Optional[str]:
    if any(q in raw for q in "‘’‚‛“”„`"):
        return None
    out, i, n = [], 0, len(raw)
    while i < n:
        c = raw[i]
        if c == "'":
            j = i + 1
            while True:
                k = raw.find("'", j)
                if k < 0:
                    return None
                if raw.startswith("'", k + 1):
                    out.append(raw[j:k] + "'")
                    j = k + 2
                    continue
                out.append(raw[j:k])
                i = k + 1
                break
        elif c == '"':
            j = i + 1
            while True:
                if j >= n:
                    return None
                d = raw[j]
                if d == '"':
                    if raw.startswith('"', j + 1):
                        out.append('"')
                        j += 2
                        continue
                    break
                if d == "$":
                    name, k = _var_at(raw, j)
                    v = lookup(name) if name and not raw.startswith(":", k) else None
                    if v is None:
                        return None
                    out.append(v)
                    j = k
                    continue
                out.append(d)
                j += 1
            i = j + 1
        elif c == "$":
            name, k = _var_at(raw, i)
            v = lookup(name) if name and not raw.startswith(":", k) else None
            if v is None:
                return None
            out.append(v)
            i = k
        elif c in "(){}@[":
            return None
        else:
            out.append(c)
            i += 1
    return "".join(out)


def expand_word(raw: str, dialect: str, lookup: Callable[[str], Optional[str]], split_safe: bool = True) -> Optional[str]:
    """`raw` (a word's source text) with every $NAME / ${NAME} replaced by lookup(NAME); None when any expansion
    is not a plain resolvable name, or the dialect never resolves (cmd). split_safe=False (bash: the command
    writes IFS) refuses every UNQUOTED expansion, whose word splitting the guard can no longer predict."""
    if dialect == "bash":
        return _bash_word(raw, lookup, split_safe)
    if dialect == "powershell":
        return _ps_word(raw, lookup)
    return None


# ------------------------------------------------------------------------------------------------- splatting
# Guard gap fix (move splat, 2026-11-29): `$p=@{LiteralPath='<install>/Data'; Destination='C:/x'}; Move-Item @p`
# moves Data away, and targets._resolve rightly reads `@p` as no file. ps_splat reads the hashtable $p certainly
# holds, so the move rules can judge the folder it names. CERTAIN only (else None, and the caller fails closed): the
# text mentions `$name` exactly once, in the assignment (no second write, no `$p.Path = ...`, no `$p['Path']`, no
# `$p.Add(...)`, no `foreach ($p in ...)`), nothing poisons resolution (Set-Variable, -OutVariable, `[ref]`, iex and
# the rest of POLICY: the writes that need no `$name`), and every entry is `Key = 'literal'`,
# `Key = "literal"` (no `$`, no backtick) or `Key = $true|$false|$null`, keys plain and unique.
_PS_VAR_NAMED = r"\$\{?%s\}?(?![\w:])"
_PS_HASH_OPEN = re.compile(r"[ \t]{0,64}=[ \t]{0,64}@\{")
_PS_HASH_KEY = re.compile(r"[ \t\r\n;]*(?:(" + _IDENT + r")|'(" + _IDENT + r")'|\"(" + _IDENT + r")\")[ \t]{0,64}=(?!=)[ \t]{0,64}")
_PS_HASH_CONST = re.compile(r"\$(?:true|false|null)(?![\w:])", re.IGNORECASE)
_PS_HASH_END = re.compile(r"[ \t\r\n;]*\}")
_PS_HASH_SEP = re.compile(r"[ \t]{0,64}[;\r\n}]")
_PS_HASH_TAIL = re.compile(r"[ \t]{0,64}(?:[;\r\n]|\Z)")
# Review of 3f10839 (B2): PowerShell 7 carries a pipeline on when the next line that holds code starts with `|`.
_PS_NEXT_CODE = re.compile(r"(?:[ \t\r]*(?:#[^\n]*)?\n)*[ \t\r]*")


def _continued(text: str, at: int) -> bool:
    """After the table's line ends at `at`: the next line holding code continues it (`| ...`), or a block comment
    hides what follows (`<#`)."""
    j = _PS_NEXT_CODE.match(text, at).end()
    return text.startswith("|", j) or text.startswith("<#", j)


# Review of 3d0de03: another splat in the command can hand a call a common variable parameter whose key is no literal
# `@{}` key (`$q="OutVariable=p" | ConvertFrom-StringData`, ``@{"Out`Variable"='p'}``, `$q.Item('OutVariable')='p'`,
# ConvertFrom-Json -AsHashtable, ...), and so write $name without spelling it. Every OTHER unquoted splat word must be
# a plainly named, certain literal table (_ps_table) with no variable-writing key, or $name is not certain.
_PS_SPLAT_USE = re.compile("(?:^|(?<=[\\s;|&(,=]))@(?![({\\s" + _SQ + _DQ + "])([^\\s;|&(),]{1,256})")
_PLAIN_NAME = re.compile(_IDENT)


@functools.lru_cache(maxsize=256)
def ps_splat(text: str, name: str) -> Optional[Dict[str, str]]:
    """{key (lower case): value} of the literal hashtable `$name = @{...}` the command certainly assigns, for a
    PowerShell splat `@name`; None when that is not certain (see above). Cached (review L2: two rules ask for each
    mover); callers must not change the dict it returns."""
    table = _ps_table(text, name)
    if table is None:
        return None
    for m in _PS_SPLAT_USE.finditer(text):
        other = m.group(1)
        if other.lower() == name.lower():
            continue
        if not _PLAIN_NAME.fullmatch(other):
            return None                                 # `@q.x`, `@global:q`, `@\u00e4`: a splat this reader cannot read
        # A certain table never holds a variable-writing key: poisoned() (inside _ps_table) refuses any such key
        # of a `@{}` table, so the other table's being certain is the whole test.
        if _ps_table(text, other) is None:
            return None
    return table


def _ps_table(text: str, name: str) -> Optional[Dict[str, str]]:
    """ps_splat's own reading of `$name = @{...}`, without the other-splat check. Linear: one pass over the table."""
    if not name or poisoned(text, "powershell"):
        return None
    if write_counts(normalize(text)).get(name.lower(), 0) != 1:
        return None                                     # review H2: written somewhere without spelling `$name`
    uses = list(re.finditer(_PS_VAR_NAMED % re.escape(name), text, re.IGNORECASE))
    if len(uses) != 1:
        return None
    m = _PS_HASH_OPEN.match(text, uses[0].end())
    if not m:
        return None
    i, out = m.end(), {}
    while True:
        end = _PS_HASH_END.match(text, i)
        if end:
            # Review H1: the table must be the whole value (`@{..} + @{LiteralPath=..}`, `@{..} | % {...}` are not).
            tail = _PS_HASH_TAIL.match(text, end.end())
            return out if tail and not _continued(text, tail.end()) else None
        k = _PS_HASH_KEY.match(text, i)
        if not k:
            return None
        key = (k.group(1) or k.group(2) or k.group(3)).lower()
        if key in out:
            return None                                 # PowerShell refuses a duplicate key: not one certain table
        i = k.end()
        c = text[i:i + 1]
        if c == "'":
            j, buf = i + 1, []
            while True:
                q = text.find("'", j)
                if q < 0:
                    return None
                buf.append(text[j:q])
                if text.startswith("''", q):
                    buf.append("'")
                    j = q + 2
                    continue
                break
            value, i = "".join(buf), q + 1
            if any(ch in value for ch in "‘’‚‛"):
                return None
        elif c == '"':
            q = text.find('"', i + 1)
            if q < 0:
                return None
            value = text[i + 1:q]
            if any(ch in value for ch in "$`“”„"):
                return None
            i = q + 1
        else:
            const = _PS_HASH_CONST.match(text, i)
            if not const:
                return None                             # a variable, an expression, a nested table: not a literal
            value, i = const.group().lower(), const.end()
        out[key] = value
        if not _PS_HASH_SEP.match(text, i):
            return None                                 # `Key = 'a' Key2 = 'b'`: not one PowerShell table
