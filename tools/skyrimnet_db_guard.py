"""Keep a headless test run from changing SkyrimNet's databases.

A test game loads a copy of a real save, and SkyrimNet opens the database for that save's ID, so the test can add or
delete the player's memories (a test that answers SkyrimNet's "Delete History" prompt erases the history after that
save's point). The run's lifecycle therefore backs the database folder up before anything changes, and puts it back
after the game exits.

- Files are copied, never opened by SQLite: no reader takes a lock on a database the game might use.
- Every call takes `idle`, a function that raises while the game runs. It is called before the first
  file is touched and again just before the files are replaced, so nothing here runs beside a game.
- Nothing SkyrimNet is installed: every call is a no-op.
- Nothing is deleted. What the run left is copied or moved into a `kept` folder before the backup goes back.
- A late restore (after a crash) could follow the player's own play. Unless the caller knows the test setup was in
  place the whole time (`session_intact`: normal play was impossible), `restore` refuses with Held when a file
  changed after the test game was last seen (`last_seen`), and the caller asks the user.
"""
import hashlib
import os
from pathlib import Path
import shutil
import time

DB_DIR = Path("Data/SKSE/Plugins/SkyrimNet/data")
# SkyrimNet may finish a write just after the last sighting of the game; later than this counts as someone else's.
SEEN_MARGIN_S = 120
PART = ".restore-part"


class Held(RuntimeError):
    """The database changed after the test game was last seen: restoring could undo the player's own play."""

    def __init__(self, message, late):
        super().__init__(message)
        self.late = late


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _files(folder):
    return {p.name: p for p in folder.iterdir() if p.is_file()}


def _move(src, dst):
    """Move a file aside, across drives too: the kept folder may be on another drive than the game (os.replace then
    fails with WinError 17, and every later restore failed the same way)."""
    shutil.move(str(src), str(dst))


def _replace(src, dst, tries=6):
    """os.replace inside SkyrimNet's folder, retried briefly while another program (antivirus, the indexer) holds the
    target; a game holding it keeps refusing, which leaves the restore for the next `off` to finish."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.25)


def take(root, store, idle):
    """Back up every file directly in SkyrimNet's data folder into `store` (content-addressed, so unchanged files
    cost no space on later runs). Returns the record to keep with the session, or None when SkyrimNet is not
    installed. Raises if a game runs or any copy does not verify: the caller must not start the run."""
    folder = Path(root) / DB_DIR
    if not folder.is_dir():
        return None
    idle()
    store = Path(store)
    store.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, path in sorted(_files(folder).items()):
        digest = _sha(path)
        kept = store / digest
        if not kept.is_file() or _sha(kept) != digest:
            part = store / (digest + ".part")
            shutil.copyfile(path, part)
            if _sha(part) != digest:
                part.unlink()
                raise RuntimeError("SkyrimNet database backup did not verify: " + name)
            os.replace(part, kept)
        if _sha(path) != digest:
            raise RuntimeError("SkyrimNet database changed while it was backed up: " + name)
        files[name] = digest
    idle()  # a game that started while this copied may have changed what was read: refuse the run
    return {"folder": str(folder), "store": str(store), "files": files, "taken_at": time.time()}


def state(record):
    """{name: sha256} of every file in the folder now: what a held decision is about."""
    folder = Path(record["folder"])
    return {n: _sha(f) for n, f in sorted(_files(folder).items())} if folder.is_dir() else {}


def changed(record):
    """(names whose content differs from the backup or that are gone, names the run added)."""
    folder = Path(record["folder"])
    now = _files(folder) if folder.is_dir() else {}
    differ = sorted(n for n, d in record["files"].items() if n not in now or _sha(now[n]) != d)
    extra = sorted(set(now) - set(record["files"]))
    return differ, extra


def restore(record, kept_dir, idle, last_seen=None, force=False, session_intact=False, on_first_change=None):
    """Put the backup back. Without `force` or `session_intact`, a changed file newer than `last_seen` (epoch
    seconds) plus SEEN_MARGIN_S raises Held and changes nothing. Returns what was done.

    Order: keep copies of what the run left, stage and verify every backup copy beside its target, then move the
    run's extra files aside and replace. An interruption leaves the folder for the next restore to finish (a
    leftover staged copy is just another extra file); nothing is lost on the way. `on_first_change` is called
    just before the first database file is moved or replaced: a failure before it changed nothing."""
    if not record:
        return {"skyrimnet": "not installed"}
    idle()
    folder, store = Path(record["folder"]), Path(record["store"])
    differ, extra = changed(record)
    if not differ and not extra:
        return {"restored": False, "unchanged": True}
    for name, digest in record["files"].items():
        backup = store / digest
        if not backup.is_file() or _sha(backup) != digest:
            raise RuntimeError("SkyrimNet database backup missing or corrupt: " + str(backup))
    if not force and not session_intact and last_seen is not None:
        late = [n for n in differ + extra       # a staged copy an interrupted restore left is this tool's own file
                if not n.endswith(PART) and (folder / n).is_file()
                and (folder / n).stat().st_mtime > last_seen + SEEN_MARGIN_S]
        if late:
            raise Held("SkyrimNet's database changed after the test game was last seen ({}): {}. Restoring could "
                       "undo your own play, so it was left as it is.".format(
                           time.strftime("%Y-%m-%d %H:%M", time.localtime(last_seen)), ", ".join(late)), late)
    kept_dir = Path(kept_dir)
    kept_dir.mkdir(parents=True, exist_ok=True)
    for name in differ:
        if (folder / name).is_file():
            shutil.copy2(folder / name, kept_dir / name)
            if _sha(kept_dir / name) != _sha(folder / name):
                raise RuntimeError("Could not keep the run's copy of " + name + "; nothing restored")
    staged = []
    for name in differ:
        part = folder / (name + PART)
        shutil.copyfile(store / record["files"][name], part)
        if _sha(part) != record["files"][name]:
            raise RuntimeError("Staged copy of " + name + " did not verify; nothing replaced")
        staged.append((part, folder / name))
    idle()  # last check before any database file is replaced
    if on_first_change:
        on_first_change()
    for name in extra:  # a file the run created (a database, a journal): moved aside, never deleted
        if not name.endswith(PART):
            _move(folder / name, kept_dir / name)
    for part, target in staged:
        _replace(part, target)
    for name in extra:  # a staged copy left by an earlier interrupted restore
        if name.endswith(PART) and (folder / name).is_file():
            _move(folder / name, kept_dir / name)
    differ_after, extra_after = changed(record)
    if differ_after or extra_after:
        raise RuntimeError("SkyrimNet database restore did not verify: " + ", ".join(differ_after + extra_after))
    return {"restored": True, "changed": differ, "moved_aside": [n for n in extra], "kept": str(kept_dir)}


def keep(record, kept_dir, idle):
    """The user chose to keep the database as it is now: copy what differs from the backup, change nothing."""
    if not record:
        return {"skyrimnet": "not installed"}
    idle()
    differ, extra = changed(record)
    kept_dir = Path(kept_dir)
    kept_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(record["folder"])
    for name in differ + extra:
        if name.endswith(PART):
            continue
        if (folder / name).is_file():
            shutil.copy2(folder / name, kept_dir / name)
    for name in extra:  # a staged copy an interrupted restore left is this tool's, not SkyrimNet's: out of its folder
        if name.endswith(PART) and (folder / name).is_file():
            _move(folder / name, kept_dir / name)
    return {"restored": False, "kept_current": True, "changed": differ, "added": extra, "copy": str(kept_dir)}
