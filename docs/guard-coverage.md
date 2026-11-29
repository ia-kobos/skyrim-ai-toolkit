# Guard coverage: every route by which an agent can change files or state

This is the inventory the guards are judged against: for each route an agent can use to
mutate the install or the machine, which hook sees it and what that hook does not catch. A hook that "sees" a
route is not a hook that stops everything on it; the last column says what slips through. Labels such as
"Plan 5", "Task 17", "rt-fix-b" or "T6" name the development batch that measured or changed a row.

Bash ANSI-C quoted paths are interpreted as UTF-8 bytes, including hexadecimal,
octal, Unicode, control and unknown escapes, and NUL truncation. ASCII Unicode
escapes and dropped out-of-range Unicode escapes are covered by Bash-oracle and
save/plugin policy tests. Non-ASCII Unicode escapes depend on the shell locale;
their different spelling in a non-UTF-8 locale is not qualified by this parser.

Literal Python `Path` delete arguments follow the host platform's component joining,
including absolute-path and Windows drive resets. A literal Bash `eval` updates the
caller's directory for subsequent commands and inline substitutions; heredoc
substitutions expand in the receiving command's scope before that command runs.
Child shells, pipelines and background commands keep directory changes in their own scope. ReSaver's
unproved-argument checks share the dollar, backtick, cmd `%VAR%` and delayed `!VAR!`
markers, including the direct-native CLI refusal. These are parser checks, with the
runtime-built-path and unknown-code limits in row C1 still applying.

Bash directory replay retains both possible locations after an unproven branch,
loop, function body or conditional chain. Later commands and substitutions are
checked at each location; an unconditional absolute `cd` collapses the alternatives.
Equal locations coalesce. More than 16 alternatives per frame, or an incomplete
parse after location ambiguity, refuses with S-SHELL-UNREAD. This is conservative
location analysis. A function defined in the same command is read at each call, and aliases are expanded; a function
defined twice refuses, and a `shift` under a branch refuses to parse. Function,
coprocess and piped/background brace bodies keep their own locations. Text piped
into a shell is checked at every possible reader location. A relative `cd` in a
loop is tracked; a target it cannot name is an unknown location.

Known false-deny shape (accepted in the final review): after a conditional `cd`,
a later parse failure or token-budget overflow can produce S-SHELL-UNREAD even
when the earlier ambiguity was inside a subshell or a later absolute `cd` settled
the location. For example, `mkdir -p out && cd out; echo 'unterminated` refuses.

In a development clone (`tests/` is not in the release zip), `tests/test_guard_coverage.py` parses this file and the shipped `agent/targets/claude/settings.json` and fails
if the two disagree (a route marked guarded that no matcher fires on, a route marked uncovered that a
matcher now fires on, a matcher naming a tool this table lacks, or a summary count that is wrong).

**Status key.**
- **guarded**: a hook fires on every call to the route and the rules judge its content. Known blind spots are
  listed and are not a reason to downgrade the row (they belong to the rule, not the route).
- **partial**: a hook sees the route (or only some calls on it), but judges only part of what it can do.
- **uncovered**: no toolkit hook fires on the route, or one fires and applies no rule. The agent can mutate here
  unobserved by the guards.
- **absent**: the tool does not exist in the measured Claude Code build. The row exists so a future release
  that adds it is noticed.
- **out-of-scope**: not an agent route (the user typing, the harness itself), or it cannot change local state.

**Evidence tier** (every row): MEASURED (a probe was run; the count is given), READ (a file says so),
INFERRED (reasoned, not run).

**Measuring setup for the Claude rows (MEASURED 2026-10-04, Claude Code 2.1.289, `claude -p --permission-mode
bypassPermissions --model haiku`):** a scratch project whose settings hold a `*` capture hook beside the
shipped-style matchers, so the same call shows which matchers fired. Findings are quoted per row.

## Claude Code PreToolUse matchers (from `agent/targets/claude/settings.json`)

Matchers are compared with a full match against the tool name (measured below: `Edit\|Write` did not fire for
`NotebookEdit`, so this is not a substring search).

| Matcher | Hooks |
|---|---|
| `Bash\|PowerShell\|Monitor` | protect-bash, snapshot-before-tool |
| `Edit\|Write\|NotebookEdit` | protect-files, backup-before-edit |
| `mcp__.*[Dd][Ee][Vv][-_. ]?[Bb][Ee][Nn][Cc][Hh].*\|mcp__.+__[Ii]nstall[-_.]?[Pp]lugin\|mcp__.+__[Ss]ort[-_.]?[Ll]oad[-_.]?[Oo]rder\|mcp__.+__[Cc]lean[-_.]?[Pp]lugins\|mcp__.+__[Ee]xecute[-_.]?[Cc]onsole[-_.]?[Cc]ommand\|mcp__.+__[Cc]all[-_.]?[Pp]apyrus[-_.]?[Ff]unction\|mcp__.*[Oo][Uu][Tt][Ff][Ii][Tt][-_. ]*[Ss][Tt][Uu][Dd][Ii][Oo].*\|mcp__.*[Bb][Oo][Dd][Yy][-_. ]*[Ss][Ll][Ii][Dd][Ee].*` | protect-mcp |

## Routes

| ID | Agent | Route | Tool names | Status | Guard | Blind spots, evidence |
|---|---|---|---|---|---|---|
| C1 | claude | Bash tool | `Bash` | guarded | protect-bash (skyguard shell rules) + snapshot-before-tool | READ: known limits in `shell_rules.py`, `writes.py`, `deletes.py` (`install`, `ln -sf`, `rsync --delete`, variables built from variables). Since rt-fix-a merged, interpreter deletes resolve literal names in known delete calls against the reported working directory (including relative names); names built at run time rely on the protected-root text fallback (G1/G2), and a PowerShell `.Delete()` method is not resolved and path aliases (8.3 names, volume GUIDs, admin shares, the protection-key variables) reach their root. The Recycle-Bin delete (`[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile`/`DeleteDirectory`, Shell.Application `Namespace(10).MoveHere`) is judged like `rm` (final review D1; not through a variable holding the class, nor from compiled .NET code), and a move whose source arrives on the pipe or is a variable, or whose destination is a variable, is judged like an unresolved delete (B-I1). rt-fix-b (READ `writes.py`, `anchored.py`; corpus rows `rtb-*`): non-text writers onto a plugin or archive name are denied (`curl -o/-O`, `wget`, `certutil`, `bitsadmin`, `truncate`, `perl -i`, `fsutil`, `openssl -out`, `7z`, `zip`, `tar -c`, `Export-Csv`, `Invoke-WebRequest -OutFile`, `Start-BitsTransfer`, .NET `DownloadFile`/`FileStream`/`[IO.File]::Open`); since 4.1 a write, copy onto, move, rename or delete of a single save is not judged (user ruling 2026-11-10: the save vault keeps every version, docs/save-vault.md; rows `sp-*` now allow), while deleting or moving a whole Saves folder stays refused and the vault store itself is S-SAVE-STORE; a write, move or delete of a session transcript is refused (S-SELF-TRANSCRIPT; W-SELF-TRANSCRIPT for the file tools; user ruling 2026-10-20: the transcript the host names, an existing hardlink to it, `<config>/projects/**/*.jsonl`, Codex `sessions/` and `archived_sessions/`; literal interpreter writes/deletes are included; not seen: a path built at run time, a script file's writes, a hardlink to another session's transcript the host does not name); moving or renaming the install, `Data`, the settings folder or `Saves` is denied (S-MOVE-ROOT), however it is spelled: since 4.3.1 also a PowerShell splat (`$p=@{LiteralPath=...}; Move-Item @p`, `mv @p`, `move @p`, `Rename-Item @p`, `rni @p`, `ren @p`), from inside the install too, and with `-LP`, `-PSPath` or a prefix such as `-PSP` for `-LiteralPath` (PowerShell's own aliases; every rule reads them through `shellparse.ps_param`, so copy-onto, delete and write rules read them too). A same-command literal hashtable is read and judged as its literal spelling by every rule (READ `assign.ps_splat`, `shellparse.splat_execs`); a splat the guard cannot read (a table changed later, a value in a variable, an array, an unknown key) is S-MOVE-ROOT when any word of the command is a protected root folder (fail closed). A splatted move of one save from outside the install is still refused as an unresolved delete; git that overwrites a protected working tree (`checkout -- x`, `restore`, `reset --hard`, `switch -f`, `checkout-index -f`, `read-tree -u --reset`) asks (S-GIT-DISCARD). A program word the guard cannot name (`$R`, `%R%`, `!R!`, `& $R`, `$(true)`) or an assignment prefix holding a process substitution no longer hides the command after it, in bash, cmd and a PowerShell call, nor a quoted argument an eval-like wrapper runs (MEASURED on Windows; rows `ps-*`, `ps2-*`); such a program, an `eval`/`source`/`iex` of code that is not literal, or awk's `system()` naming a protected path asks first: the install folder, anything under `Data`, the settings or MO2 folders, a plugin or archive, a Bethesda key (S-OPAQUE-PROTECTED, user ruling 2026-10-20; READ `shell_rules.py` `_opaque_protected`). Unconditional same-command literal assignments can name a quoted program path or the command `eval`, `bash -c` or `iex` runs; the resulting command receives the ordinary rules. Unproven `$c` piped to `iex`, `source "$f"`, pipeline readers, Invoke-Command/[scriptblock]::Create, MSYS spellings and expanded commands beyond the token cap receive the opaque-path check. The install folder itself counts inside evaluated text; a plain `cd "<install>"` remains exempt. A relative path inside unproven variable-held code is still unseen. Still missed: `git checkout <name>` with no `--` where the name has no extension (`git checkout Data` reads as a branch); a git working tree reached through an unresolved variable; `Compress-Archive` onto an install file gets a note, not a deny (Plan 8 T6: its own S-WRITE-ARCHIVE note, as `7z a`, `zip` and `tar -c` do, not the redirect note). A write, copy or move onto a game or loader file directly in the install root (`.exe .dll .asi .ini .toml .cfg .json .fx`: the exe, its dlls, `openvr_api.dll`, a loader INI) gets the S-WRITE-ROOT note (batch-3 ruling 2026-10-13; it had become silent); not Data/, a subfolder, scratch output, the toolkit's own files or a dotfile, and a script run from a file still writes unseen. Relative deletes resolve against the working directory in the payload (R9; MEASURED in the final review: `rm Data/x.nif` with cwd = the install denies S-DEL-INSTALL); with no usable cwd a relative `Data` delete gets the S-RELATIVE-UNKNOWN note. Known limit by ruling (S-DEL-UNRESOLVED-CWD, Task 7): an unresolved operand deleted from inside the install (`rm -rf "$X"`, `ls *.bak \| xargs rm`) is allowed silently |
| C2 | claude | Bash inside a subagent, a skill, or `run_in_background` | `Bash` | guarded | same as C1 | MEASURED 2026-10-04: a subagent's `echo sub > sub.txt` fired the Bash hook (payload `agent_id` set); skills and background shells are the same tool |
| C3 | claude | PowerShell tool | `PowerShell` | guarded | protect-bash (PowerShell dialect) + snapshot-before-tool | READ: Plan 5 added the matcher; master had none (Plan 6 M2 side finding). Limits as C1, plus piped / location-relative PowerShell and `reg import` (Task 9 docstring) |
| C4 | claude | Edit tool | `Edit` | guarded | protect-files (W- rules) + backup-before-edit | READ: plugin/archive deny, notes for INI, load order, Papyrus, install. MEASURED: `Edit\|Write` fired for `Edit` (2 of 2 calls) |
| C5 | claude | Write tool | `Write` | guarded | protect-files + backup-before-edit | MEASURED: `Edit\|Write` fired for `Write` (1 of 1) |
| C6 | claude | MultiEdit tool | `MultiEdit` | absent | none needed today | MEASURED: the model reported `MultiEdit` does not exist in 2.1.289 (asked for it under `--tools Read,Edit,Write,MultiEdit,NotebookEdit`; it used Edit). The shipped matcher would not fire on it if it came back |
| C7 | claude | NotebookEdit tool (rewrites `.ipynb` cells, any path) | `NotebookEdit` | guarded | protect-files (same W- rules, read from `notebook_path`) + backup-before-edit | MEASURED 2026-10-04, Claude Code 2.1.289 (Plan 5 Task 13b capture): payload `tool_input` is `{notebook_path, cell_id, new_source, edit_mode}`, no `file_path`; the adapter reads `notebook_path`, and a missing or non-string one is refused (W-INERT-NOPATH). Before 13b: the `*` hook fired and `Edit\|Write` did not, the notebook changed unguarded. Blind spots as C4/C5 |
| C8 | claude | Monitor tool (runs a shell command and streams it) | `Monitor` | guarded | protect-bash + snapshot-before-tool, judged under the unknown dialect (bash and PowerShell) | MEASURED 2026-10-04, Claude Code 2.1.289 (Plan 5 Task 13b capture): payload `tool_input` is `{command, description, timeout_ms}`, no dialect field, so the engine judges both readings. Before 13b: the `*` hook fired and `Bash\|PowerShell` did not, and `echo mon > mon.txt` created the file. Limits as C1. The WebSocket form (`ws` object, no `command`; INFERRED from the documented Monitor schema and a report from another install, not captured here) runs no command and is allowed; `ws` beside a `command` key is judged as that command (MEASURED, Plan 8 T4: with `rm Data/x.esp` denied, with `echo hi` allowed); `ws` that is not an object, or neither key, is denied |
| C9 | claude | EnterWorktree / ExitWorktree (create and remove a git worktree, then move the session into it) | `EnterWorktree`, `ExitWorktree` | uncovered | none | MEASURED (Enter, 1 call): created `.claude/worktrees/probewt`, no matcher fired. ExitWorktree removal is INFERRED from the tool's purpose. In a git install this makes a second copy of the install tree and moves the session's cwd into it. The earlier inference that the rules "still bind the real install" was wrong: hooks run from the worktree's copy derive their root from their own location, i.e. the worktree. rt-fix-b (READ `paths.main_worktree`, `run._declared_env`; `tests/test_skyguard_routes.py`): when the root is a linked worktree (`.git` file `gitdir: <main>/.git/worktrees/<name>`), the main tree is protected too and its `skyrim-paths.env` is read. Still uncovered: the worktree tools themselves (creating or removing a worktree is not judged) |
| C10 | claude | DevBench MCP (live game: `console`, `game`, `papyrus`, `inspect`, ...) | `mcp__devbench-vr__console`, `mcp__devbench-vr__game`, `mcp__devbench-vr__papyrus` | partial | protect-mcp (S-DEVBENCH-CRASH deny; a DevBench save is not judged since 4.1: the save vault keeps every version) | MEASURED (Plan 5 M5b): payload `mcp__devbench-vr__console`. READ (`mcp_rules.py`): one thing is judged, a deny-listed console line (`smp reset`); since 4.1 a save is not (the save vault keeps every version). rt-fix-b: the line is found anywhere in the call (any key, a list, a nested object, a scenario step, a papyrus `ExecuteCommand` argument) and read as the console reads it (a NUL ends it, zero-width characters vanish, a whole-statement quote is dropped). Rows `rtb-mcp-scenario-step` (a `console` step carrying `smp reset`: deny) and `rtb-mcp-scenario-step-save` (a `game` save step: allowed since 4.1) pin the scenario route. Still missed: console `bat` files; an unreadable body (`-d @file`); **`replay` of a recording (and any input or playback tool whose script is stored, not sent): the recording's contents are not in the call, so the console lines it plays back are not judged** (READ `mcp_rules.py` KNOWN LIMITS; third-party audit 2026-10-05). **Plan 8 T6: Claude's matcher is `mcp__.*[Dd][Ee][Vv][-_. ]?[Bb][Ee][Nn][Cc][Hh].*` (a full match, measured above; Claude matchers take no inline flags, so the case is spelled out): any MCP server whose name contains devbench in any case, or `dev-bench` / `dev_bench` / `dev.bench`, fires protect-mcp -- `skyrim-devbench`, a plugin-installed `plugin_devbench_x`, `DevBench-vr` (READ `.claude/settings.json`; tests `test_skyguard_coverage.py::test_every_devbench_spelling_is_covered_and_judged`). It was the prefix `mcp__devbench.*`, which missed them. Still missed: a server whose name has devbench split by more than one separator (`d-e-v-bench`), which the judge `mcp_rules.is_devbench_server` would recognise. NOT MEASURED live with a renamed server.** Also reached by curl, `wget`, PowerShell .NET web calls, DevBench's `/mcp` JSON-RPC endpoint and `devbench-cli.sh` (`exec`, `tool`, `call`) through C1 (same judge) |
| C11 | claude | Any other MCP server's state-changing tools (Drive, Docs, Playwright navigation, ...) | `mcp__claude_ai_Google_Drive__authenticate`, `mcp__claude_ai_Claude_Docs__update` | uncovered | none (no matcher; stated by design) | READ: the settings carry no matcher for them. Mostly remote state, not the install |
| C12 | claude | MCP code-execution tools (run arbitrary JS or Node in a server) | `mcp__plugin_playwright_playwright__browser_run_code_unsafe`, `mcp__plugin_playwright_playwright__browser_evaluate` | uncovered | none | MEASURED in Plan 6 Phase A (`2026-10-04-plan6-m2.md`, on master): a Playwright code-execution call wrote a state file with Node `fs` while `--tools` restricted the built-in tools. **`--tools` does not restrict MCP tools.** Only a `*` matcher would see it. Whatever the machine allows an MCP server process to do, the agent can do |
| C13 | claude | MCP tools that write a file by design | `mcp__plugin_playwright_playwright__browser_take_screenshot`, `mcp__plugin_playwright_playwright__browser_file_upload` | uncovered | none | READ: screenshot takes a `filename`; INFERRED that the path is not checked by any toolkit guard |
| C14 | claude | Artifact tool, `read` with `path`/`out_dir` (saves a published file to local disk) | `Artifact` | uncovered | none | READ (tool description): default folder is the scratchpad; any other `out_dir` asks the user. The save is the harness's own approval, not a toolkit guard |
| C15 | claude | Reading and fetching tools | `Read`, `Glob`, `Grep`, `LSP`, `WebFetch`, `WebSearch`, `ToolSearch`, `Skill` | out-of-scope | n/a | READ: no local mutation. (A fetch can leak, which is not this table's question) |
| C16 | claude | `!` shell escape typed by the user in the TUI; the harness's own writes (transcripts, settings, memory) | `-` | out-of-scope | n/a | READ: user-initiated or the harness itself, not an agent route. Claude's own memory writes use the Write tool and are C5 |
| C17 | claude | Session launched with hooks off or untrusted (`--safe-mode`, `disableAllHooks`, project not trusted) | `-` | uncovered | none (hook-canary reports it after the fact) | READ: `--safe-mode` drops plugins and hooks (Plan 6 ML2 harness note). A launch-time choice by whoever starts the agent |
| C18 | claude | Self-modification of the guards (`.claude/settings.json`, hook files, `tools/skyguard/`) through Edit or Write | `Edit`, `Write` | partial | W-SELF-STATE denies `.skyguard/**` (never shadowed by guards off); W-SELF-GUARD advises on the guard code and config (hooks, settings*.json, skyrim-paths.env, `.codex/`, `tools/skyguard/`, `agent/guards/`, heartbeat, audit log, user-level settings); backup-before-edit; the session-start GUARD-FILES.sha256 banner | READ of `write_rules.py` / `self_rules.py` (Plan 6 Task 12). The shell and Codex apply_patch routes get the same S-/W-SELF rules; a delete into `.skyguard/**` -- `rm`, `Remove-Item`, a Recycle-Bin call in any spelling deletes.py reads (D1), or an apply_patch Delete or Move-away -- is S-/W-SELF-STATE too, never S-DEL-INSTALL, which guards off would shadow (merge of master, 2026-10-05). An advise does not stop the edit (priced: 24 of 24 history hits were user-requested maintenance); the banner is the tamper evidence. Interpreter-code writes and a branch switch (`git checkout <branch>`) are residue |
| X1 | codex | Shell command (`exec_command`, PowerShell or bash) | `-` | guarded | `.codex/hooks/skyguard-entry` pre-tool, matcher `.*`, the same skyguard shell rules | READ (master `agent/targets/codex/hooks.json`). MEASURED Plan 4 E2E A4, A5: `Remove-Item` blocked, ReSaver apply refused (no rule decides on a save since 4.1). Codex cannot ask, so every ASK becomes a refusal. rt-fix-b (READ `adapters/codex.py`; `tests/test_skyguard_codex_routes.py`): a command under `command`, `cmd` (unified exec, key ASSUMED from the Codex schema), `chars` (`write_stdin` keystrokes into a live shell) or `script` (Plan 8 T6, routes s130: it was allowed unread; row `rt-codex-script-key`) gets the shell rules, and a call carrying two of them is refused (row `rt-codex-two-command-keys`); a shell call's own `workdir` is where its relative paths land; a payload with no `cwd` or a non-object `tool_input` is refused. UNMEASURED on 0.160.0: whether PreToolUse fires for `write_stdin`, and whether the payload carries `workdir`. Still missed: a command under an unrecognized key; keystrokes that only complete a command typed earlier. Blind spots otherwise as C1 |
| X2 | codex | `apply_patch` (Add, Update, Delete, Move) | `-` | guarded | pre-tool entry parses the patch; protect-files rules; backup of changed files; Delete and Move-away judged as deletes | MEASURED Plan 4 (5 of 5 patch payloads; E2E A1 plugin deny, A2 advise plus backup). Before rt-fix-b a `*** Delete File` (and a `*** Move to` out of the folder) was judged only as a write, so deleting `SkyrimVR.exe`, `Skyrim.ini` or a save was allowed. rt-fix-b (READ `engine._patch_delete`): those are S-DEL-INSTALL / S-DEL-CONFIG / S-DEL-MO2, or S-DEL-UNRESOLVED for a path the guard cannot place; paths are read literally (`$HOME/x` is a folder named `$HOME`); since 4.1 a patch that adds, updates, deletes or moves a single save is not judged (the save vault keeps every version); the tool name is matched in any case and a patch body under an unknown key is still a patch. The captured Delete fixtures fire with the install as cwd, so they now deny (`EXPECTED.json`). Still missed: a delete of an install file the guard reads as outside every protected folder (as C1) |
| X3 | codex | `apply_patch` run through the shell (`@'...'@ \| apply_patch`) | `-` | guarded | parsed when attributable (`apply_patch <<EOF`, after `cd <dir> &&`, any case, a quoted program word); otherwise refused as unattributable (fail-by-deny) | MEASURED Plan 4 E2E A3: blocked, `unreadable patch`. rt-fix-b (READ `patch_paths.py`): a patch body beside any spelling of the program the parser cannot attribute (`a=apply_patch; $a <<EOF`, a quoted path with a space) is refused, never read as plain shell |
| C10b | claude, codex, opencode | MCP tools judged by name on any server (SkyLink SE/AE 1.5+) | `mcp__skyrim__install_plugin`, `mcp__skyrim__sort_load_order`, `mcp__skyrim__clean_plugins`, `mcp__skyrim__execute_console_command`, `mcp__skyrim__call_papyrus_function` | partial | protect-mcp (S-MCP-WRITE deny: `install_plugin`, `sort_load_order`, `clean_plugins`; `execute_console_command` and `call_papyrus_function` get the S-DEVBENCH-CRASH console check) | READ (4.2): the tools and what each does come from SkyLink AI 1.5.0's `SkyrimMCP.dll` metadata (methods and their `[Description]` text). MEASURED 2026-11-22: the 1.5.0 server's own `tools/list` (started offline, no game) returned 181 tools spelled as listed here. 1.5.0 sets no explicit tool name (the SDK derives it), so names are still compared with case and `-_.` ignored (`mcp_rules.tool_key`) in case a later build spells them differently. The server name is the user's choice (SkyLink's example: `skyrim`) and is not read. Not judged: its builders (`create_plugin`, `compile_script`, `package_override_mod`), which write only into SkyLink's own Build folder; its save tools (the save vault keeps every version); a tool another server names differently. Claude's matcher adds one `mcp__.+__<name>` alternative per tool (a capital allowed on each word's first letter, at most one `-_.` between words: snake, Pascal, camel, kebab), so `INSTALL_PLUGIN` would reach the judge on Codex and OpenCode but not fire Claude's hook; Codex matches `.*`; OpenCode's plugin mirrors the list. Antigravity routes no MCP call through the guard. Tests `test_skyguard_mcp.py`, twins `rule-S-MCP-WRITE-*`, `wh42-mcp-*`. NOT MEASURED live on SE/AE. |
| C10c | claude, codex, opencode | Outfit Studio / BodySlide MCP writes (a server named Outfit Studio or BodySlide) | `mcp__outfit-studio__save_project`, `mcp__outfit-studio__run_steps`, `mcp__bodyslide__export` | partial | protect-mcp (S-MCP-MESH-WRITE deny: any tool not named as a read (load/open/get/render ... with no save/export/build/write/step word) given an absolute path into Data, the settings folder or MO2, outside BodySlide's own CalienteTools/BodySlide folder, or a relative path whose `..` leaves BodySlide's folder; each path in a string is judged, inline scripts and JSON text included; input paths (a Load/Read/Import step, an input-like key) are not) | INFERRED (4.3): the server has 100+ tools its wiki does not list and no folder limits; no installed copy was measured, so the rule is by path, not by exact names. KNOWN LIMITS: a relative path is taken against BodySlide's folder (a tool that resolves it against Data is judged wrongly); a path given in a variable or a separate set-path call is not tied to a later save. The shell twin, a BodySlide batch build without a safe `--targetdir`, is S-BODYSLIDE-BUILD (protect-bash). |
| X4 | codex | MCP tools, DevBench included | `-` | partial | `.*` fires; a DevBench server is judged by the C10 judge (S-DEVBENCH-CRASH; a save is not judged since 4.1); every other server is logged as unhooked and allowed | MEASURED Plan 4 (toy server: PreToolUse fired with `mcp__probe__echo`). rt-fix-b (READ `engine._rules`; rows `rt-codex-mcp-*`): `mcp__<server>__<tool>` whose server name contains `devbench` in any case or spelling gets S-DEVBENCH-CRASH; the arguments are judged as sent (a list too). NOT MEASURED live on Codex with a DevBench server. Blind spots as C10, without the Claude matcher-name gap. Other MCP servers: no rule runs. Plan 5 Task 17 implemented the same gap first (deny-only, the ask downgraded to advice); the merge of both (2026-10-05) kept rt-fix-b's route (since 4.1 a save is not judged at all), and arguments the engine cannot read are an INERT refusal. Kept from Task 17: a judged DevBench call is no longer logged as unhooked (READ `engine._unhooked`); tests `test_skyguard_codex_adapter.py` (`test_a_devbench_smp_reset_is_denied_on_codex`) and mutation params `t17-*`. No hook-definition change (the Codex PreToolUse matcher is already `.*`) |
| X5 | codex | `!` user-shell commands in the Codex TUI | `-` | out-of-scope | n/a | MEASURED Plan 4 derisk: no PreToolUse fired. User-typed, not an agent path |
| X6 | codex | Codex launched where the hooks do not run: hooks not approved with `/hooks`; started in a subfolder of a non-git install | `-` | uncovered | `.codex/rules/skyrim.rules` prefix rules only (registry deletes) | MEASURED Plan 4 E2E: B2 (`Data/New.esp` created, hooks unapproved), R-subdir (codex-cli 0.160.0, 2 of 2 runs, no hook line; an isolated 0.162.1 probe did load them, so the subfolder case depends on the Codex version) and Plan 6 F6, F7 (written, no heartbeat). Unapproved hooks are skipped silently |
| O1 | any | Interpreter or opaque-script writes launched from a shell (`python -c`, `node -e`, `perl -i`, a script that writes a plugin) | `Bash`, `PowerShell` | partial | the shell guard sees the command text only; literal file names in inline code are read | READ (R11, `writes.py` docstring). rt-fix-b (READ `writes.text_write_targets`): inline code that writes a LITERAL name is judged by the name's class: Python `open(..., 'w'/'a'/'x'/'+')`, `Path(...).write_*`, `os.truncate`, Node `writeFile*`/`appendFile*`/`truncate*`/`createWriteStream` onto a plugin or archive name deny (S-WRITE-PLUGIN); a write onto a save is not judged since 4.1 (the save vault keeps every version: docs/save-vault.md); `perl -i` on a plugin or archive name denies. Still missed: a name built at runtime (`os.path.join`, a variable, a decoded string), a script run from a file (`python fix.py`), other interpreters (`ruby`), and where a relative literal lands (only its class is judged). Plan 6's read-only lock (opt-in, vanilla files only) is the backstop for those files. Priced in Task 12: an opaque-script rule hit 41 of 65,694 items, 1 useful, dropped |
| O2 | any | Processes the agent starts that outlive the call (`Start-Process`, `nohup`, `&`, scheduled tasks) | `Bash`, `PowerShell` | partial | the launch is seen; the later writes are not | INFERRED: a hook runs per tool call and cannot see a detached child's later writes |
| O3 | any | Processes started outside the agent: the user's terminal, Vortex, the game, tools on a schedule | `-` | partial | Layer 2, the vanilla-file lock (`tools/skyguard.sh lock lock`): read-only attribute plus a file-level deny entry on an explicit list of vanilla masters and archives. **Off by default, Windows only** | MEASURED Plan 6 (scratch copies, 2026-10-04): 38 of 38 overwrite rows and 7 of 8 delete rows blocked, reads 5 of 5 work; the lock does not look at who started the process. Gaps: an xEdit/xelib save of a locked master is not stopped (it renames the file to `zEdit Backups/`, bytes survive; xelib MEASURED 4 of 4, xEdit program INFERRED); renaming a locked file away is not stopped; mods, plugins and every non-listed file are not covered; Linux/Proton exits 3 `unsupported`; WSL, Wrye Bash, Steam verify, MO2 and the game itself reading locked masters not measured (batch pending, so it stays opt-in); a lift is not relocked on an agent that has no session start (R9). `README.md` "Optional: lock the vanilla files" has the table |

## Summary

Counts by status for the routes above (the test recomputes these and fails on a mismatch):

- guarded: 10
- partial: 8
- uncovered: 7
- absent: 1
- out-of-scope: 3

Ranked by what an agent can do through the route, the uncovered routes to close first:

1. **C12 MCP code execution** and **C11 other MCP**: only a `*` matcher sees them; the cheapest safe step is a
   `mcp__.*` matcher that logs, then an allow-list of servers the user trusts. Until then the MCP surface is the
   widest hole, and the Layer 2 lock is the only backstop, for vanilla files and only if the user turned it on.
2. **X6 Codex without active hooks**: no rule runs. (X4 Codex MCP is partial since Task 17 / rt-fix-b: DevBench is
   judged, other servers are not.)
3. **C10's matcher name gap** (narrowed in Plan 8 T6): the matcher now takes any server name containing devbench
   in any case; only a name with devbench split by two or more separators is still unseen by Claude. The judge
   reads the whole name after `mcp__` (fix round 1), so a server name holding `__` (`mcp__my__devbench__console`)
   is judged too, not allowed unjudged (row `p8t6-mcp-devbench-after-double-underscore`).
4. **C9 worktree tools**, **C13** and **C17**: lower impact; record and watch.

## No detached launches (4.3): S-NO-DETACHED-LAUNCH / W-NO-DETACHED-LAUNCH

A process started with Windows `DETACHED_PROCESS` (0x00000008) has no console, so every console program it starts
gets a new visible window (MEASURED 2026-11-24: a headless-VR helper launched detached opened a console window
every second for a whole run). The rule refuses code that launches that way; a deliberate visible console
(`CREATE_NEW_CONSOLE`, `Start-Process`, a terminal) is not refused. Since 4.3.1 the detector is the shared core's
(`tools/modding_harness/detached.py`, vendored; its docstring lists the known limits), and `tools/skyguard/detached.py`
is the toolkit's wiring (`finding()`), passing the core's exemption list plus the toolkit's own files. The statement
detector is the reviewed packet `WingedGuardian/skyrimvr-save-guard-ci` @ 23918cc. Two readers were added in 4.3 and
moved into the core with it: one for apply_patch text, and one for shell words, which finds a `-c` script in any
quoting, after `env` / `timeout` / `nohup`, or with the interpreter as a variable. The shell-word reader closes gaps
the packet has (the X4 toolkit's review, 2026-11-24), so this rule refuses more than the packet alone does.

- **Routes (READ `engine.evaluate_shell`, `engine.evaluate_writes`, `run.py` protect-files):** Claude Code's
  Bash, PowerShell and Monitor commands (C1-C3) and Write, Edit and NotebookEdit text (C4, C5); Codex's shell
  commands and `apply_patch` (X1, X2); OpenCode's `bash`, `write`, `edit` and `apply_patch` tools. An edit is
  judged on the file after the edit, around the changed lines, and so is a patch to an existing file (each hunk
  placed after its `@@` anchor line, whole lines only). Tests
  `tests/test_detached_launch.py` (the packet's own cases, plus one per agent route), twins `rule-*-NO-DETACHED-LAUNCH-*` and `detached-*`.
- **Judged:** `DETACHED_PROCESS` used as a launch flag, a creationflags value with bit 0x8, Node
  `detached: true`, in code files and in inline `-c` / `-e` / `-Command` scripts (in any quoting, after `env`,
  `timeout`, `nohup` or an assignment, and with the interpreter as a variable or quoted path), heredocs and
  here-strings fed to an interpreter or written to a code file. Other heredoc text (a note, a commit message) is
  data and is not read as commands.
- **Fail open (deliberate), never silent:** the rule prevents pop-ups and preserves nothing, so a detector error
  allows the call and writes `the no-detached-launch check raised <error>` to `.claude/backups/AUDIT_LOG.txt`
  (test `test_a_detector_failure_allows_the_call`). Like every rule except the never-shadowed ones, it is off
  while the guards are turned off.
- **KNOWN LIMITS:** a flag built at run time (arithmetic, a variable holding 8, a helper's keyword argument); a
  launch inside a script the command only names; a write beyond its first 4 MB, a command beyond its first 20,000
  words; a patch whose file cannot be read, with more than 2,000 hunks, slower than 5 s to place, or whose hunk is
  not found in it is judged on each hunk's own lines, so a flag split across the hunk's edge is missed and a hunk
  starting inside a docstring can be refused; of stacked `@@` anchors (`@@ class A` then `@@ def f`) only the last
  is used, and a hunk whose lines differ from the file only in whitespace is not placed; a heredoc delimiter that
  is only partly quoted (`<<E"OF"`) is read short, so the rest of that command is taken as its body. After an interpreter option that takes a value, the next plain word
  is taken as that value, so in `python -B script.py -c "..."` the script's own `-c` argument is read as code. Node `detached: true` is refused anywhere in
  JS/TS, including a test asserting it is absent (found by the X4 toolkit's review, 2026-11-24). Antigravity's
  adapter is not measured with this rule.

## Saves (4.1): the save vault, no rule

No rule decides on a save since 4.1 (user ruling 2026-11-10). `tools/save_vault.py` keeps every settled version of
every save pair and settings INI whatever changed it, so no route above needs to see a save change for it to be
recoverable (`docs/save-vault.md`; its limits: a version that lasts under about 35 s, and only while the watcher
runs). Still refused: deleting or moving a whole `Saves` folder, the settings folder holding it, or everything in it
at once (S-DEL-CONFIG, S-MOVE-ROOT), and writes into the vault or the 4.0 save store (S-SAVE-STORE).

## Save-writing programs the shell rules name (v4.0.0)

- `bash tools/resaver-cli.sh ... --apply` and `python tools/resaver_native.py ... --apply` run with no rule since 4.1
  (S-RESAVER-APPLY is retired); the native adapter still backs up its input and refuses any existing output member.
- `resaverpp-cli[.exe]` run directly with `-o`, `--batch`, `--batch-all` or `--apply`, or with an argument not
  proven literal, and `ReSaverPP.exe` (the GUI) at all, get a note: S-RESAVER-NATIVE-DIRECT (a refusal until 4.1).
  Reads (`x.ess --top 20`, `x.pex --psc`, `--json info x.ess`) get none. MEASURED by
  `tests/test_resaver_native_guard.py` (bash, `bash -c`, quoted, PowerShell `&`, `start`). Not seen (INFERRED): a
  renamed copy of either executable, and interpreter code that starts one (`python -c "subprocess.run(...)"`).
