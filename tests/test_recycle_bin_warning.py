"""The session-start Recycle Bin warning: one Windows total, queried at most once a day (user ruling 2026-11-29).

PR #31 removed the warning with the Bin inventory; the user's deletion rule asks for it so the Bin is emptied
deliberately. Windows computes the total from the Bin's own records (slow with tens of thousands of items), so the
answer is cached for 24 hours. No test here touches the real Bin: every query is injected (and
test_x4housekeep.py stubs the note for its in-process session runs).
"""
import ast
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("housekeep_backups_bin", REPO / "tools" / "housekeep_backups.py")
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)

GIB = 1024 ** 3
DAY = 24 * 3600


def cfg(tmp_path, **extra):
    return dict(root=str(tmp_path), **extra)


class Counting:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def __call__(self):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_recycle_bin_uses_windows_packed_64bit_abi():
    import ctypes

    class Query:
        def __call__(self, root, pointer):
            info = pointer._obj
            assert root is None
            expected = 24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 20
            assert ctypes.sizeof(info) == info.cbSize == expected
            info.bytes = 12 * GIB
            info.items = 12345
            return 0
    assert b.recycle_bin_usage(shell32=SimpleNamespace(SHQueryRecycleBinW=Query())) == dict(bytes=12 * GIB, items=12345)


@pytest.mark.parametrize("width,size,offsets", [(4, 20, (4, 12)), (8, 24, (8, 16))])
def test_recycle_bin_layout_matches_both_windows_header_branches(width, size, offsets):
    import ctypes
    info = b._recycle_bin_info_type(width)
    assert ctypes.sizeof(info) == size
    assert (info.bytes.offset, info.items.offset) == offsets


def test_a_large_bin_warns_and_a_small_one_does_not(tmp_path):
    assert "12.0 GiB" in b.recycle_bin_note(cfg(tmp_path), query=Counting(dict(bytes=12 * GIB, items=7)), now=1e9)
    assert b.recycle_bin_note(cfg(tmp_path / "other"), query=Counting(dict(bytes=GIB, items=7)), now=1e9) == ""


def test_zero_disables_the_query(tmp_path):
    query = Counting(AssertionError("disabled query"))
    assert b.recycle_bin_note(cfg(tmp_path, recycle_bin_warn_gib=0), query=query, now=1e9) == ""
    assert query.calls == 0


def test_the_bin_is_queried_at_most_once_a_day(tmp_path):
    query = Counting(dict(bytes=12 * GIB, items=7))
    first = b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)
    again = b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + DAY - 1)
    assert query.calls == 1 and first == again and "12.0 GiB" in again


def test_a_day_old_answer_is_queried_again(tmp_path):
    query = Counting(dict(bytes=12 * GIB, items=7))
    b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)
    query.result = dict(bytes=GIB, items=1)
    assert b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + DAY) == ""
    assert query.calls == 2


def test_a_cache_dated_in_the_future_is_not_trusted(tmp_path):
    query = Counting(dict(bytes=12 * GIB, items=7))
    b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + DAY)
    b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)      # the clock went back a day
    assert query.calls == 2


def test_a_failure_is_reported_and_also_cached_for_a_day(tmp_path):
    query = Counting(OSError("probe failed"))
    assert "probe failed" in b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)
    assert "probe failed" in b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + 60)
    assert query.calls == 1


def test_an_unavailable_answer_is_never_an_empty_bin(tmp_path):
    assert b.recycle_bin_note(cfg(tmp_path), query=Counting(None), now=1e9) == ""   # non-Windows: nothing to say
    cache = tmp_path / ".claude/diag/housekeep/recycle-bin.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"checked": 1e9, "usage": {"bytes": 12 * GIB}}), encoding="utf-8")
    assert "malformed cache" in b.recycle_bin_note(cfg(tmp_path), query=Counting(None), now=1e9 + 1)


def test_a_cache_that_cannot_be_written_says_so(tmp_path):
    (tmp_path / ".claude").write_text("a file where the folder should be", encoding="utf-8")
    note = b.recycle_bin_note(cfg(tmp_path), query=Counting(dict(bytes=GIB, items=1)), now=1e9)
    assert "cache not written" in note


@pytest.mark.parametrize("result,expected", [(dict(bytes=50 * GIB, items=9), "50.0 GiB"),
                                             (OSError("probe failed"), "unavailable (checked")])
def test_an_unwritable_cache_never_hides_the_finding(tmp_path, result, expected):
    (tmp_path / ".claude").write_text("a file where the folder should be", encoding="utf-8")
    note = b.recycle_bin_note(cfg(tmp_path), query=Counting(result), now=1e9)
    assert expected in note and "cache not written" in note


def test_a_cached_warning_says_when_it_was_checked(tmp_path):
    import time as clock
    note = b.recycle_bin_note(cfg(tmp_path), query=Counting(dict(bytes=12 * GIB, items=7)), now=1e9)
    assert "checked {}".format(clock.strftime("%Y-%m-%d %H:%M", clock.localtime(1e9))) in note


@pytest.mark.parametrize("bad", ["10", -1, True, None])
def test_an_invalid_threshold_is_reported_and_never_queries(tmp_path, bad):
    query = Counting(AssertionError("queried"))
    note = b.recycle_bin_note(cfg(tmp_path, recycle_bin_warn_gib=bad), query=query, now=1e9)
    assert "must be a number" in note and query.calls == 0


def _housekeep(monkeypatch):
    import sys
    sys.path.insert(0, str(REPO / "tools"))
    import housekeep
    monkeypatch.setenv("SKYGUARD_HOUSEKEEP_SWEEP", "on")
    return housekeep


def test_the_session_job_adds_the_bin_note_after_it_releases_the_worker_lock(tmp_path, monkeypatch):
    """The Bin total can take minutes, and a command the user asked for waits on the worker lock: the query runs only
    after the capped sweep has returned it (release review 4.3.1)."""
    hk = _housekeep(monkeypatch)
    from modding_harness import housekeep_budget
    held = []

    def run(root, op, **_k):
        held.append(True)
        try:
            return op()
        finally:
            held.pop()
    monkeypatch.setattr(housekeep_budget, "run", run)
    monkeypatch.setattr(hk, "session", lambda cfg, state: (state.write_text("DISK: 5 GiB free" + hk.DISK_TAIL), 0)[1])

    def note(_cfg):
        assert not held, "the Bin was queried while the sweep held the worker lock"
        return "Recycle Bin is 12.0 GiB logical"
    monkeypatch.setattr(hk.certainty, "recycle_bin_note", note)
    config = tmp_path / "housekeep.json"
    config.write_text(json.dumps({"root": str(tmp_path)}), encoding="utf-8")
    state = tmp_path / "note.txt"
    assert hk.main(["--config", str(config), "session", str(state)], cli=True) == 0
    assert state.read_text(encoding="utf-8") == ("DISK: 5 GiB free; Recycle Bin is 12.0 GiB logical" + hk.DISK_TAIL)


def test_the_bin_note_is_added_once_and_a_failure_is_the_note(tmp_path, monkeypatch):
    hk = _housekeep(monkeypatch)
    state = tmp_path / "note.txt"
    monkeypatch.setattr(hk.certainty, "recycle_bin_note", lambda _cfg: "Recycle Bin is 12.0 GiB logical")
    hk.add_bin_note({"root": tmp_path}, state)
    hk.add_bin_note({"root": tmp_path}, state)
    assert state.read_text(encoding="utf-8") == "DISK: Recycle Bin is 12.0 GiB logical" + hk.DISK_TAIL

    def broken(_cfg):
        raise RecursionError("deep cache")
    monkeypatch.setattr(hk.certainty, "recycle_bin_note", broken)
    hk.add_bin_note({"root": tmp_path}, state)                     # never raises out of session start
    assert "Recycle Bin check failed (RecursionError: deep cache)" in state.read_text(encoding="utf-8")


def test_no_test_reaches_the_real_bin_and_says_so(monkeypatch):
    """Windows' total reads every Bin record (minutes with a large Bin): a test that forgot to inject a query must not
    hang on, or depend on, the user's real Bin, and the refusal is said, never a silent empty answer."""
    import ctypes
    import os

    def real(*_a, **_k):
        raise AssertionError("a test reached the real shell32")
    monkeypatch.setattr(ctypes, "WinDLL", real, raising=False)
    monkeypatch.delenv("HOUSEKEEP_REAL_BIN_IN_TESTS", raising=False)
    # Windows seen by this module only: setting os.name for the whole process breaks pytest's own path handling off
    # Windows, so a failing run there wrote no report (CI run 46331085454).
    import types
    monkeypatch.setattr(b, "os", types.SimpleNamespace(name="nt", environ=os.environ))
    with pytest.raises(OSError, match="not queried: test environment"):
        b.recycle_bin_usage()


def test_no_bin_here_is_not_cached(tmp_path):
    query = Counting(None)
    assert b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9) == ""
    assert b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + 60) == ""
    assert query.calls == 2 and not (tmp_path / ".claude/diag/housekeep/recycle-bin.json").exists()
