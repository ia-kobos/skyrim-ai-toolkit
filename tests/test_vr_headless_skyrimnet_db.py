"""vr-headless keeps a headless test run from changing SkyrimNet's databases (tools/skyrimnet_db_guard.py).

`on` backs the database folder up before anything changes; `off` puts it back once the game is closed. A change it
cannot attribute to the test (made after the test game was last seen, with the headless setup no longer in place)
is held for the user: VR is restored anyway, `off` exits 4, and `on` refuses until `off --skyrimnet-db restore|keep`.
Nothing here reaches the real machine (the `tree` fixture stubs every process and desktop call)."""
import json
import os
from pathlib import Path
import time

import pytest

from test_headless_run_failure import _fail_first_wait
from test_vr_headless import load, tree, world  # noqa: F401  (the fixtures)

DB = ("Data", "SKSE", "Plugins", "SkyrimNet", "data")
GAME_RUNNING = [{"ProcessName": "SkyrimVR", "Id": 4242, "Path": "C:/fake/SkyrimVR.exe", "StartTime": "x"}]


@pytest.fixture
def net(tree):  # noqa: F811
    folder = tree["game"].joinpath(*DB)
    folder.mkdir(parents=True)
    (folder / "SkyrimNet-111.db").write_bytes(b"SQLite format 3\x00 the player's memories" + b"m" * 200)
    (folder / "SkyrimNet-222.db").write_bytes(b"SQLite format 3\x00 another save" + b"n" * 100)
    (folder / "bench").mkdir()                      # subfolders hold no databases; they are left alone
    return dict(tree, db=folder, before=files(folder))


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


def state(t):
    return json.loads((t["tmp"] / "state" / "state.json").read_text(encoding="utf-8"))


def play(t, name="SkyrimNet-111.db", data=b"changed by the test game", late=False):
    """Write to a database as the game would; `late` dates it long after the test game was last seen."""
    p = t["db"] / name
    p.write_bytes(data)
    when = time.time() + (100000 if late else 0)
    os.utime(p, (when, when))


def repair_vr_by_hand(t):
    """The user puts SteamVR back on the headset driver: the headless setup is no longer in place."""
    t["settings"].write_text(json.dumps({"steamvr": {"enableHomeApp": False}}) + "\n", encoding="utf-8")


def test_a_session_puts_every_database_back_byte_for_byte(net, capsys):
    mod = net["mod"]
    assert mod.main(["on"]) == 0
    assert state(net)["skyrimnet_db"]["files"].keys() == net["before"].keys()
    play(net)
    (net["db"] / "SkyrimNet-333.db-journal").write_bytes(b"a journal the run left")
    assert mod.main(["off"]) == 0
    assert files(net["db"]) == net["before"]
    kept = list((net["tmp"] / "state").rglob("SkyrimNet-333.db-journal"))
    assert kept, "what the run left is moved aside, never deleted"
    assert "pre-run copy put back" in capsys.readouterr().out


def test_an_unchanged_database_is_left_alone(net, capsys):
    mod = net["mod"]
    mod.main(["on"])
    assert mod.main(["off"]) == 0
    assert files(net["db"]) == net["before"]
    assert "unchanged by the run" in capsys.readouterr().out


def test_without_skyrimnet_a_session_records_and_changes_nothing(tree):  # noqa: F811
    mod = tree["mod"]
    assert mod.main(["on"]) == 0
    assert "skyrimnet_db" not in json.loads((tree["tmp"] / "state" / "state.json").read_text(encoding="utf-8"))
    assert mod.main(["off"]) == 0
    assert not (tree["tmp"] / "state" / "skyrimnet-db-store").exists()


def test_a_late_change_is_restored_while_the_headless_setup_stayed_in_place(net):
    """Normal VR play was impossible while the files `on` wrote are still in place, so the change was the test's."""
    mod = net["mod"]
    mod.main(["on"])
    play(net, late=True)
    assert mod.main(["off"]) == 0
    assert files(net["db"]) == net["before"]


def test_a_change_seen_while_the_test_game_ran_is_restored_after_vr_was_repaired(net):
    mod = net["mod"]
    mod.main(["on"])
    play(net)                                    # dated now, within the margin of the backup/last sighting
    repair_vr_by_hand(net)
    assert mod.main(["off"]) == 0
    assert files(net["db"]) == net["before"]


def test_play_after_vr_was_repaired_by_hand_is_held_and_vr_is_still_restored(net, capsys):
    mod = net["mod"]
    original_dll = net["dll"].read_bytes()
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    assert mod.main(["off"]) == 4
    err = capsys.readouterr().err
    assert "SKYRIMNET DATABASE NOT RESTORED" in err and "SkyrimNet-111.db" in err
    assert (net["db"] / "SkyrimNet-111.db").read_bytes() == b"changed by the test game"   # left as it is
    assert net["dll"].read_bytes() == original_dll                                           # VR restored anyway
    assert not (net["tmp"] / "state" / "state.json").exists()
    assert mod.main(["on"]) == 2                                                             # refuses until decided
    assert "waiting for your decision" in capsys.readouterr().err
    assert mod.main(["status"]) == 0
    assert "decision pending" in capsys.readouterr().out


def test_the_user_can_keep_a_held_database(net, capsys):
    mod = net["mod"]
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    mod.main(["off"])
    assert mod.main(["off", "--skyrimnet-db", "keep"]) == 0
    assert (net["db"] / "SkyrimNet-111.db").read_bytes() == b"changed by the test game"
    assert not (net["tmp"] / "state" / "skyrimnet-db-pending.json").exists()
    assert list((net["tmp"] / "state").glob("skyrimnet-db-decided-*.pending.json")), "the decision is kept on record"
    assert mod.main(["on"]) == 0


def test_the_user_can_put_the_pre_run_copy_back_after_a_hold(net):
    mod = net["mod"]
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    mod.main(["off"])
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 0
    assert files(net["db"]) == net["before"]


def test_restore_after_a_hold_never_undoes_newer_play_without_saying_so(net, capsys):
    mod = net["mod"]
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    mod.main(["off"])
    play(net, data=b"the player kept playing after the hold")
    capsys.readouterr()
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 2
    assert "changed after the hold was reported" in capsys.readouterr().err
    assert (net["db"] / "SkyrimNet-111.db").read_bytes() == b"the player kept playing after the hold"
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 0      # asked twice: the user means it
    assert files(net["db"]) == net["before"]


def test_keep_is_refused_after_an_interrupted_forced_restore(net, monkeypatch, capsys):
    mod = net["mod"]
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    mod.main(["off"])
    real = mod.skyrimnet_db_guard.restore

    def dies_midway(record, kept, idle, **kw):
        kw["on_first_change"]()
        raise OSError("power cut")
    monkeypatch.setattr(mod.skyrimnet_db_guard, "restore", dies_midway)
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 2
    monkeypatch.setattr(mod.skyrimnet_db_guard, "restore", real)
    capsys.readouterr()
    assert mod.main(["off", "--skyrimnet-db", "keep"]) == 2
    assert "interrupted" in capsys.readouterr().err
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 0
    assert files(net["db"]) == net["before"]


def test_a_failure_is_held_never_lost_and_vr_is_still_restored(net, monkeypatch, capsys):
    mod = net["mod"]
    original_dll = net["dll"].read_bytes()
    mod.main(["on"])
    play(net)

    def broken(*a, **k):
        raise RuntimeError("SkyrimNet database backup missing or corrupt")
    monkeypatch.setattr(mod.skyrimnet_db_guard, "restore", broken)
    assert mod.main(["off"]) == 4
    assert "was not put back" in capsys.readouterr().err
    assert net["dll"].read_bytes() == original_dll
    assert (net["tmp"] / "state" / "skyrimnet-db-pending.json").exists()


def test_nothing_starts_while_the_game_runs(net, monkeypatch, capsys):
    mod = net["mod"]
    monkeypatch.setattr(mod, "read_processes", lambda: GAME_RUNNING)
    before = net["settings"].read_bytes()
    assert mod.main(["on"]) == 2
    assert "SkyrimVR is running" in capsys.readouterr().err
    assert net["settings"].read_bytes() == before
    assert not (net["tmp"] / "state" / "state.json").exists()


def test_a_decision_waits_while_the_game_runs(net, monkeypatch):
    mod = net["mod"]
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    mod.main(["off"])
    monkeypatch.setattr(mod, "read_processes", lambda: GAME_RUNNING)
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 2
    assert mod.main(["off", "--skyrimnet-db", "keep"]) == 2
    assert (net["db"] / "SkyrimNet-111.db").read_bytes() == b"changed by the test game"


def test_a_game_that_starts_during_the_backup_starts_nothing(net, monkeypatch):
    mod = net["mod"]
    calls = []

    def processes():
        calls.append(1)
        return GAME_RUNNING if len(calls) > 1 else []
    monkeypatch.setattr(mod, "read_processes", processes)
    assert mod.main(["on"]) == 2
    assert not (net["tmp"] / "state" / "state.json").exists()


def test_a_sighting_counts_only_for_its_own_session(net):
    mod = net["mod"]
    mod.main(["on"])
    st = mod.load_state()
    mod.note_game_seen("some-other-session")
    assert mod.game_last_seen(st) == st["skyrimnet_db"]["taken_at"]
    mod.note_game_seen(st["since"])
    assert mod.game_last_seen(st) > st["skyrimnet_db"]["taken_at"]


def test_a_sighting_while_the_game_ran_covers_a_change_after_the_backup(net, monkeypatch):
    mod = net["mod"]
    mod.main(["on"])
    st = mod.load_state()
    repair_vr_by_hand(net)
    later = time.time() + 100000
    play(net, late=True)
    with monkeypatch.context() as m:
        m.setattr(mod.time, "time", lambda: later + 10)
        mod.note_game_seen(st["since"])              # the test game ran until after that change
    assert mod.main(["off"]) == 0
    assert files(net["db"]) == net["before"]


def test_the_exit_wait_records_sightings_while_the_game_runs(net, monkeypatch):
    mod = net["mod"]
    ticks = []

    class Watch:
        n = 0

        def __init__(self, games, port):
            pass

        def gone(self):
            Watch.n += 1
            return Watch.n > 3
    monkeypatch.setattr(mod, "ExitWatch", Watch)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    assert mod.wait_until_exited([], 8921, tick=lambda: ticks.append(1))
    assert len(ticks) == 3


def test_a_pending_decision_names_only_this_installs_folder_and_store(net, capsys):
    mod = net["mod"]
    mod.main(["on"])
    repair_vr_by_hand(net)
    play(net, late=True)
    mod.main(["off"])
    pending = net["tmp"] / "state" / "skyrimnet-db-pending.json"
    doc = json.loads(pending.read_text(encoding="utf-8"))
    doc["record"]["folder"] = str(net["tmp"] / "elsewhere")
    pending.write_text(json.dumps(doc), encoding="utf-8")
    assert mod.main(["off", "--skyrimnet-db", "restore"]) == 2
    assert "names another folder" in capsys.readouterr().err


def test_the_cli_takes_only_restore_or_keep(net, capsys):
    mod = net["mod"]
    assert mod.main(["off", "--skyrimnet-db", "delete"]) == 2
    assert mod.main(["on", "--skyrimnet-db", "keep"]) == 2
    assert mod.main(["off", "--skyrimnet-db", "keep"]) == 2           # nothing is pending
    assert "no SkyrimNet database decision is pending" in capsys.readouterr().err


def _record_sightings(mod, world):  # noqa: F811
    seen = []
    real = mod.note_game_seen
    mod.note_game_seen = lambda since: (seen.append(world.clock.now), real(since))[1]
    return seen


def test_a_full_run_records_sightings_until_the_exit_and_puts_the_database_back(net, world):  # noqa: F811
    mod = net["mod"]
    seen = _record_sightings(mod, world)
    world.events.append((100, lambda: play(net)))       # the test game writes its memories while it runs
    world.events.append((245, world.game_exits))        # off the 30 s grid: no periodic sighting lands after it
    assert mod.main(["run", "--desktop", "background", "--park"]) == 0
    assert len([t for t in seen if t < 245]) >= 5, seen  # every SEEN_EVERY_S while the game runs
    assert max(seen) >= 245, "the exit the run waited for is a sighting too"
    assert files(net["db"]) == net["before"]


def test_an_orderly_stop_records_a_sighting_before_and_after_the_quit(net, world, capsys):  # noqa: F811
    mod = net["mod"]
    seen = _record_sightings(mod, world)
    _fail_first_wait(mod, mod.ProcessReadError("fixture: inventory failed"))
    assert mod.main(["run", "--desktop", "background"]) == 2
    assert world.quits, "the game was quit in order"
    assert len(seen) >= 2, seen
    assert files(net["db"]) == net["before"]
