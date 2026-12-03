"""Cold backups preserve data through failures and never expire on age alone."""
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import time
from types import SimpleNamespace
import zipfile

import pytest

def test_failed_archive_recycling_keeps_payload_and_restore_receipts(setup):
    _,cfg,rows = archived(setup)
    records = [json.loads(Path(r['receipt']).read_text()) for r in rows]
    cfg['backup_archive']['obsolete'] = {r['id']:dict(basis='operator-confirmed-obsolete',
        reason='reviewed obsolete',evidence='explicit receipt-bound review') for r in records}
    doc = b.prune_plan(cfg)
    with pytest.raises(b.Refused,match='Recycle Bin route'):
        b.prune(doc,cfg,b.digest(doc))
    with pytest.raises(b.Refused,match='failed/left in place'):
        b.prune(doc,cfg,b.digest(doc),recycler=lambda paths:{p:'network recycle unavailable' for p in paths})
    assert all(Path(r['archive']).exists() for r in rows)
    assert not list((Path(cfg['backup_archive']['destination'])/'retired').glob('*.json'))
    restored = Path(cfg['root'])/'still-restorable'
    b.restore(rows[0]['receipt'],restored)
    assert (restored/'script.py').exists()


def test_obsolescence_is_bound_to_current_content(tmp_path):
    p = tmp_path/"retired.bin"
    p.write_bytes(b"old")
    cfg = {"obsolete_items":{str(p):dict(basis="operator-confirmed-obsolete",
           reason="retired", evidence="operator review", content_hash=b.content_hash(p))}}
    assert b.obsolete_reason(p, cfg) == ""
    p.write_bytes(b"new")
    assert b.obsolete_reason(p, cfg)
    cfg["obsolete_items"][str(p)]["content_hash"] = b.content_hash(p)
    del cfg["obsolete_items"][str(p)]["evidence"]
    assert b.obsolete_reason(p, cfg)

def test_temporary_ownership_is_not_a_disposition(tmp_path):
    p = tmp_path/"scratch"; p.mkdir()
    identity = dict(directory=os.path.normcase(os.path.realpath(p)),
                    toolkit=os.path.normcase(os.path.realpath(tmp_path)))
    (p/".x4-temp-owner.json").write_text(json.dumps(dict(v=1, **identity)))
    assert not b.disposable_temp(p, tmp_path)
    with pytest.raises(b.Refused, match="populated"):
        b.mark_disposable_temp(p, tmp_path)
    new = tmp_path/"new"; new.mkdir()
    b.mark_disposable_temp(new, tmp_path)
    (new/"temporary.bin").write_bytes(b"temporary")
    assert b.disposable_temp(new, tmp_path)


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
spec = importlib.util.spec_from_file_location('cold_backups', ROOT/'tools/housekeep_backups.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


@pytest.fixture
def setup(tmp_path):
    source = tmp_path/'backups'
    source.mkdir()
    now = time.time()
    for name, days in [('oldest', 80), ('old', 60), ('new', 1)]:
        d = source/name
        d.mkdir()
        (d/'script.py').write_bytes(b'rollback source\n')
        stamp = now-days*b.DAY
        os.utime(d/'script.py', (stamp, stamp))
        os.utime(d, (stamp, stamp))
    cfg = dict(root=tmp_path, active_hours=48, backup_archive=dict(enabled=True,
        destination=str(tmp_path/'nas/vault'), sources=[dict(path=str(source), reason='rollback history')],
        min_age_days=30, keep_local=1))
    moved = tmp_path/'recycle'
    moved.mkdir()
    def recycler(paths):
        for p in paths:
            Path(p).rename(moved/Path(p).name)
        return {str(p):None for p in paths}
    return source, cfg, recycler


def archived(setup):
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    result = b.apply(doc, cfg, recycler, b.digest(doc))
    assert all(r['recycled'] for r in result)
    return source, cfg, result


def test_disabled_is_inert():
    assert b.plan({})['actions'] == []
    assert b.review({}) == []
    with pytest.raises(b.Refused, match='disabled'):
        b.prune_plan({})


def test_empty_subdirectories_survive_roundtrip(setup):
    source, cfg, recycler = setup
    empty = source/'oldest/placeholder'
    empty.mkdir()
    stamp = time.time()-80*b.DAY
    os.utime(empty, (stamp, stamp))
    os.utime(empty.parent, (stamp, stamp))
    doc = b.plan(cfg)
    rows = b.apply(doc, cfg, recycler, b.digest(doc))
    row = next(r for r in rows if Path(r['source']).name == 'oldest')
    out = source.parent/'restored-with-empty'
    b.restore(row['receipt'], out)
    assert (out/'placeholder').is_dir()
    assert (out/'script.py').read_bytes() == b'rollback source\n'


def test_verified_roundtrip_and_identical_generations_share_payload(setup):
    source, cfg, rows = archived(setup)
    assert len(rows) == 2
    assert (source/'new/script.py').read_bytes() == b'rollback source\n'
    assert len(list((Path(cfg['backup_archive']['destination'])/'objects').glob('*.zip'))) == 1
    assert len({r['receipt'] for r in rows}) == 2
    out = source.parent/'restored'
    b.restore(rows[0]['receipt'], out)
    assert (out/'script.py').read_bytes() == b'rollback source\n'
    with pytest.raises(b.Refused, match='must be new'):
        b.restore(rows[0]['receipt'], out)


def test_plan_hash_and_changed_source_cannot_retire_original(setup):
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    with pytest.raises(b.Refused, match='approval mismatch'):
        b.apply(doc, cfg, recycler, 'not the approval')
    (source/'oldest/script.py').write_text('new edit')
    with pytest.raises(b.Refused, match='changed since plan'):
        b.apply(doc, cfg, recycler, b.digest(doc))
    assert (source/'oldest/script.py').read_text() == 'new edit'
    assert not Path(cfg['backup_archive']['destination']).exists()


def test_missing_local_reserve_refuses(setup):
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    (source/'new').rename(source.parent/'moved-new')
    with pytest.raises((b.Refused, OSError)):
        b.apply(doc, cfg, recycler, b.digest(doc))
    assert (source/'oldest').is_dir()


def test_failed_nas_verification_keeps_every_source(setup, monkeypatch):
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    def bad(*args, **kwargs):
        raise b.Refused('injected NAS readback failure')
    monkeypatch.setattr(b, 'verify_object', bad)
    with pytest.raises(b.Refused, match='NAS readback'):
        b.apply(doc, cfg, recycler, b.digest(doc))
    assert (source/'oldest/script.py').exists() and (source/'old/script.py').exists()
    assert list((Path(cfg['backup_archive']['destination'])/'objects').glob('*.partial'))


@pytest.mark.parametrize('protected', ['save', 'pin', 'repository', 'tracked'])
def test_protected_generation_is_named_and_kept(setup, protected):
    source, cfg, _ = setup
    p = source/'oldest'
    protect = lambda _: ''
    if protected == 'save':
        (p/'save').mkdir()
        (p/'save/test.xml.gz').write_bytes(b'not a save parser input')
    elif protected == 'pin':
        (p/'.housekeep-keep').touch()
    elif protected == 'repository':
        (p/'.git').mkdir()
    else:
        protect = lambda path: 'git-tracked' if path.name == 'script.py' and path.parent == p else ''
    doc = b.plan(cfg, protect)
    assert not any(a['path'] == str(p) for a in doc['actions'])
    assert any(k['path'] == str(p) and 'protected' in k['reason'] or k['path'] == str(p) and 'save/profile' in k['reason'] for k in doc['kept'])


def test_destination_reparse_and_source_overlap_refuse(setup, monkeypatch):
    source, cfg, _ = setup
    cfg['backup_archive']['destination'] = str(source/'inside')
    with pytest.raises(b.Refused, match='overlap'):
        b.plan(cfg)
    cfg['backup_archive']['destination'] = str(source.parent/'nas/vault')
    (source.parent/'nas').mkdir()
    original = Path.lstat
    def linked(path):
        s = original(path)
        return SimpleNamespace(st_mode=s.st_mode, st_file_attributes=0x400) if path == source.parent/'nas' else s
    monkeypatch.setattr(Path, 'lstat', linked)
    with pytest.raises(b.Refused, match='reparse'):
        b.plan(cfg)


def test_uncertain_usefulness_never_expires_and_review_budget_is_honest(setup):
    _, cfg, rows = archived(setup)
    for p in Path(cfg['backup_archive']['destination']).rglob('*'):
        os.utime(p, (1, 1))
    assert {r['state'] for r in b.review(cfg)} == {'retained'}
    assert {r['state'] for r in b.review(cfg, budget=-1)} == {'deferred'}
    assert b.prune_plan(cfg)['objects'] == []


def test_corruption_blocks_review_and_prune(setup):
    _, cfg, rows = archived(setup)
    Path(rows[0]['archive']).write_bytes(b'corrupt')
    assert {r['state'] for r in b.review(cfg)} == {'failed'}
    with pytest.raises(b.Refused, match='incomplete'):
        b.prune_plan(cfg)


def test_age_declaration_is_not_obsolescence(setup):
    _, cfg, rows = archived(setup)
    record = json.loads(Path(rows[0]['receipt']).read_text())
    cfg['backup_archive']['obsolete'] = {record['id']:dict(reason='old', evidence='calendar')}
    assert {r['state'] for r in b.review(cfg)} == {'retained'}
    assert b.prune_plan(cfg)['records'] == []


def test_explicit_prune_keeps_shared_archives_until_all_restore_points_retire(setup):
    _, cfg, rows = archived(setup)
    records = [json.loads(Path(r['receipt']).read_text()) for r in rows]
    decisions = cfg['backup_archive']['obsolete'] = {}
    decisions[records[0]['id']] = dict(basis='operator-confirmed-obsolete', reason='reviewed disposition', evidence='receipt A')
    doc = b.prune_plan(cfg)
    assert doc['records'] and not doc['objects']
    assert b.prune(doc, cfg, b.digest(doc)) == []
    assert Path(rows[0]['archive']).exists()
    with pytest.raises(b.Refused, match='retired'):
        b.restore(rows[0]['receipt'], Path(cfg['root'])/'old-restore')
    decisions[records[1]['id']] = dict(basis='operator-confirmed-obsolete', reason='reviewed disposition', evidence='receipt B')
    doc = b.prune_plan(cfg)
    assert len(doc['objects']) == 1
    with pytest.raises(b.Refused, match='approval mismatch'):
        b.prune(doc, cfg, 'wrong')
    with pytest.raises(b.Refused, match='approval mismatch'):
        b.prune(dict(doc, kind='tampered'), cfg, b.digest(doc))
    archive_bin = Path(cfg['root'])/'archive-bin'
    archive_bin.mkdir()
    def recycle_archives(paths):
        for p in paths:
            Path(p).rename(archive_bin/Path(p).name)
        return {p:None for p in paths}
    removed = b.prune(doc, cfg, b.digest(doc), recycler=recycle_archives)
    assert len(removed) == 1 and not Path(rows[0]['archive']).exists()
    assert (archive_bin/Path(rows[0]['archive']).name).is_file()
    assert {r['state'] for r in b.review(cfg)} == {'retired'}


def _retire_first(cfg, rows):
    record = json.loads(Path(rows[0]['receipt']).read_text())
    cfg['backup_archive']['obsolete'] = {record['id']: dict(basis='operator-confirmed-obsolete',
                                                            reason='reviewed disposition', evidence='receipt A')}
    doc = b.prune_plan(cfg)
    b.prune(doc, cfg, b.digest(doc))
    return record


def _recreate(source, name, days):
    d = source/name
    d.mkdir()
    (d/'script.py').write_bytes(b'rollback source\n')
    stamp = time.time()-days*b.DAY
    os.utime(d/'script.py', (stamp, stamp))
    os.utime(d, (stamp, stamp))
    return d


def test_a_folder_like_a_retired_backup_is_kept_local_never_archived_as_retired(setup):
    """Same name and same content as a backup whose archive was retired as obsolete gives the same record id. The
    old receipt must not be reused: the new copy would read as retired, restore would refuse it, and the next prune
    could recycle its archive. It is kept local and says why."""
    source, cfg, rows = archived(setup)
    record = _retire_first(cfg, rows)
    again = _recreate(source, Path(record['source']).name, 80)
    doc = b.plan(cfg)
    assert str(again) not in {a['path'] for a in doc['actions']}
    assert any(k['path'] == str(again) and 'retired' in k['reason'] for k in doc['kept'])


def test_a_retired_backups_twin_stays_local_after_the_obsolete_declaration_is_removed(setup):
    """The tombstone alone keeps the twin local: once a record is retired, its obsolete entry may be dropped from the
    settings, and the old receipt must still not be reused."""
    source, cfg, rows = archived(setup)
    record = _retire_first(cfg, rows)
    cfg['backup_archive']['obsolete'] = {}
    again = _recreate(source, Path(record['source']).name, 80)
    doc = b.plan(cfg)
    assert str(again) not in {a['path'] for a in doc['actions']}
    assert any(k['path'] == str(again) and 'retired' in k['reason'] for k in doc['kept'])


def test_a_generation_sharing_files_by_hard_link_says_retiring_it_frees_only_its_own_bytes(setup):
    """Backup tools often hard-link unchanged files between generations. Retiring one generation then frees nothing
    for those files while a sibling still links them, so the plan must not count them as space freed."""
    source, cfg, recycler = setup
    shared = source/'oldest'/'big.bin'
    shared.write_bytes(b'x' * 5000)
    os.link(str(shared), str(source/'old'/'big.bin'))
    for name, days in (('oldest', 80), ('old', 60)):
        stamp = time.time()-days*b.DAY
        for f in (source/name).iterdir():
            os.utime(f, (stamp, stamp))
        os.utime(source/name, (stamp, stamp))
    actions = {Path(a['path']).name: a for a in b.plan(cfg)['actions']}
    assert actions['oldest']['bytes'] == 5000 + len(b'rollback source\n')
    assert actions['oldest']['frees_bytes'] == len(b'rollback source\n')
    assert actions['old']['frees_bytes'] == len(b'rollback source\n')


def test_an_unreachable_vault_is_not_read_as_no_twin(tmp_path, monkeypatch):
    """Release review: Path.exists() read a vanished share as "absent", so a twin could be archived under a retired
    record. A network error now raises (the plan keeps the generation local and says why); a plain absence does not."""
    files = [dict(path='a.txt', bytes=1, sha256='0' * 64)]
    source = tmp_path/'backups'/'gen'
    assert b.retired_twin(tmp_path, source, files) == ''

    marker = tmp_path / "retired" / (b.digest(dict(source=str(source), files=files)) + ".json")
    marker.parent.mkdir()
    real_lstat = os.lstat
    error = FileNotFoundError(2, "The network path was not found", str(marker))
    error.winerror = 53  # Set explicitly for this Windows error on every test host.

    def share_gone(path, *args, **kwargs):
        # Keep the parent readable so its fallback cannot also raise.
        if Path(path) == marker:
            raise error
        return real_lstat(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(b.os, "lstat", share_gone)
        with pytest.raises(FileNotFoundError) as caught:
            b.retired_twin(tmp_path, source, files)
    assert caught.value is error

    real = os.lstat

    def drive_gone(path, *a, **k):     # an unmapped drive letter: the marker AND the drive root are missing
        if str(path) in (str(tmp_path), Path(tmp_path).anchor) or str(path).startswith(str(tmp_path)):
            raise FileNotFoundError(2, "The system cannot find the path specified", str(path))
        return real(path, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(b.os, "lstat", drive_gone)
        with pytest.raises(OSError):
            b.retired_twin(tmp_path, source, files)


def test_a_pending_retirement_also_keeps_its_twin_local(tmp_path):
    """A prune interrupted between the recycle and the tombstone leaves only the .pending marker."""
    files = [dict(path='a.txt', bytes=1, sha256='0' * 64)]
    source = tmp_path/'backups'/'gen'
    assert b.retired_twin(tmp_path, source, files) == ''
    rid = b.digest(dict(source=str(source), files=files))
    (tmp_path/'retired').mkdir()
    (tmp_path/'retired'/(rid + '.pending')).write_text('{}', encoding='utf-8')
    assert 'retired' in b.retired_twin(tmp_path, source, files)


def interrupted_before_recycle(setup):
    _, cfg, rows = archived(setup)
    records = [json.loads(Path(row['receipt']).read_text(encoding='utf-8')) for row in rows]
    cfg['backup_archive']['obsolete'] = {
        record['id']: dict(basis='operator-confirmed-obsolete', reason='fixture', evidence='fixture')
        for record in records
    }
    doc = b.prune_plan(cfg)

    def interrupted(_paths):
        raise InterruptedError('fixture stopped before recycling')

    with pytest.raises(InterruptedError):
        b.prune(doc, cfg, b.digest(doc), interrupted)
    cfg['backup_archive']['obsolete'] = {}
    return cfg, records


def test_prune_releases_a_verified_intact_archive_from_its_stale_pending_marker(setup):
    cfg, records = interrupted_before_recycle(setup)
    vault = Path(cfg['backup_archive']['destination'])
    plan = b.prune_plan(cfg)
    assert len(plan['clear_pending']) == len(records)
    assert not plan['objects'] and not plan['records']
    markers = {path.name: path.read_bytes() for path in (vault / 'retired').glob('*.pending')}
    assert b.prune(plan, cfg, b.digest(plan)) == []
    assert not list((vault / 'retired').glob('*.pending'))
    for name, original in markers.items():
        saved, = (vault / 'retired').glob(name.replace('.pending', '.cleared-*'))
        assert saved.read_bytes() == original
    for record in records:
        assert not b.retired_twin(vault, Path(record['source']), record['files'])
    assert all(row['state'] == 'retained' for row in b.review(cfg))


def test_pending_recovery_rechecks_the_exact_marker_and_serializes_writers(setup):
    from modding_harness.locking import exclusive

    cfg, _ = interrupted_before_recycle(setup)
    vault = Path(cfg['backup_archive']['destination'])
    plan = b.prune_plan(cfg)
    with exclusive(vault / '.retirement.lock', wait=0):
        with pytest.raises(TimeoutError, match='lock is busy'):
            b.prune(plan, cfg, b.digest(plan))
    pending = next((vault / 'retired').glob('*.pending'))
    pending.write_bytes(pending.read_bytes() + b'\n')
    with pytest.raises(b.Refused, match='approval mismatch'):
        b.prune(plan, cfg, b.digest(plan))
    assert pending.exists()
    assert not list((vault / 'retired').glob('*.cleared-*'))


def test_a_share_disappearing_after_its_parent_was_seen_is_not_proof_of_retirement(tmp_path, monkeypatch):
    archive = tmp_path / "object.zip"
    assert b._provably_gone(archive)
    original = b.os.lstat

    def lstat(path, *args, **kwargs):
        if Path(path) == archive:
            error = FileNotFoundError(2, "network path missing", str(path))
            error.winerror = 53
            raise error
        return original(path, *args, **kwargs)

    monkeypatch.setattr(b.os, "lstat", lstat)
    assert not b._provably_gone(archive)
    assert b._present(archive)


def test_apply_refuses_a_retired_backups_twin_even_from_an_older_plan(setup):
    source, cfg, rows = archived(setup)
    before = b.plan(cfg)                       # nothing left to archive; build the action as a plan from before would
    record = _retire_first(cfg, rows)
    again = _recreate(source, Path(record['source']).name, 80)
    ordinary = _recreate(source, 'other', 70)
    (ordinary/'script.py').write_bytes(b'different rollback source\n')
    stamp = time.time()-70*b.DAY
    os.utime(ordinary/'script.py', (stamp, stamp))

    def action(gen):
        snap = b.inventory(gen)
        return dict(path=str(gen), source=str(source), purpose='rollback history', files=snap['files'],
                    bytes=sum(f['bytes'] for f in snap['files']), object_id=b.digest(snap['files']),
                    newest=snap['newest'], last_read=snap['last_read'])
    doc = dict(before, actions=[action(ordinary), action(again)], local_reserves={str(source): [str(source/'new')]},
               config_sha256=b.digest(b.settings(cfg)))
    with pytest.raises(b.Refused, match='retired'):
        b.apply(doc, cfg, _unique_recycler(cfg), b.digest(doc))
    assert again.is_dir()
    assert ordinary.is_dir(), 'refused before the first archive, so nothing in the plan was retired'


def _unique_recycler(cfg):
    """A stand-in Bin whose names never collide, so a missing refusal shows as DID NOT RAISE, not a rename error."""
    bin_ = Path(cfg['root'])/'twin-bin'
    bin_.mkdir(exist_ok=True)

    def recycle(paths):
        for p in paths:
            Path(p).rename(bin_/'{}-{}'.format(len(list(bin_.iterdir())), Path(p).name))
        return {str(p): None for p in paths}
    return recycle


def test_a_twin_of_a_backup_declared_obsolete_but_not_yet_pruned_is_kept_local(setup):
    """A declared-obsolete record is retired by the next approved prune: a twin archived under it would go with it."""
    source, cfg, rows = archived(setup)
    record = json.loads(Path(rows[0]['receipt']).read_text())
    cfg['backup_archive']['obsolete'] = {record['id']: dict(basis='operator-confirmed-obsolete',
                                                            reason='reviewed disposition', evidence='receipt A')}
    again = _recreate(source, Path(record['source']).name, 80)
    doc = b.plan(cfg)
    assert str(again) not in {a['path'] for a in doc['actions']}
    assert any(k['path'] == str(again) and 'obsolete' in k['reason'] for k in doc['kept'])


def test_a_retirement_that_starts_while_the_zip_is_written_still_refuses_the_receipt(setup, monkeypatch):
    """The twin check before the zip cannot see a prune that begins during it; the receipt step checks again."""
    source, cfg, rows = archived(setup)
    record = json.loads(Path(rows[0]['receipt']).read_text())
    (Path(cfg['root'])/'recycle'/Path(record['source']).name).rename(source/Path(record['source']).name)
    stamp = time.time()-80*b.DAY
    os.utime(source/Path(record['source']).name, (stamp, stamp))
    before = b.plan(cfg)
    real = b.verify_object

    def prune_starts(path, files, *a, **k):
        retired = Path(cfg['backup_archive']['destination'])/'retired'
        retired.mkdir(exist_ok=True)
        (retired/(record['id'] + '.pending')).write_text('{}', encoding='utf-8')
        return real(path, files, *a, **k)
    monkeypatch.setattr(b, 'verify_object', prune_starts)
    doc = dict(before, actions=[a for a in before['actions'] if a['path'] == record['source']])
    assert doc['actions'], 'the restored generation must be planned again'
    with pytest.raises(b.Refused, match='retired'):
        b.apply(doc, cfg, _unique_recycler(cfg), b.digest(doc))
    assert Path(record['source']).is_dir()


def test_restore_receipt_cannot_escape_vault(setup):
    _, cfg, rows = archived(setup)
    record = json.loads(Path(rows[0]['receipt']).read_text())
    record['object_id'] = '../../escape'
    p = Path(cfg['root'])/'bad-receipt.json'
    p.write_text(json.dumps(record))
    with pytest.raises(b.Refused, match='identity'):
        b.restore(p, Path(cfg['root'])/'new-restore')


def test_periodic_review_is_read_only_for_the_vault_and_obeys_interval(setup):
    _, cfg, rows = archived(setup)
    dest = Path(cfg['backup_archive']['destination'])
    before = {p.relative_to(dest).as_posix():b.file_hash(p) for p in dest.rglob('*') if p.is_file()}
    assert '2 checked' in b.periodic_note(cfg)
    assert b.periodic_note(cfg) == ''
    assert {p.relative_to(dest).as_posix():b.file_hash(p) for p in dest.rglob('*') if p.is_file()} == before


def test_skyrim_entry_point_preserves_protections_in_opt_in_tier(setup, monkeypatch, capsys):
    source, cfg, _ = setup
    monkeypatch.syspath_prepend(str(ROOT/'tools'))
    spec = importlib.util.spec_from_file_location('cold_entry', ROOT/'tools/housekeep.py')
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    monkeypatch.setattr(entry, 'tracked_files', lambda root:{entry._key(source/'oldest/script.py')})
    monkeypatch.setattr(entry.certainty, 'source_reads_recorded', lambda folder: '')   # built after conftest's stub
    config_path = Path(cfg['root'])/'housekeep.json'
    config_path.write_text(json.dumps(dict(root=str(cfg['root']), backup_archive=cfg['backup_archive'])))
    assert entry.main(['--config',str(config_path),'backups','report']) == 0
    report = json.loads(capsys.readouterr().out)['plan']
    assert any('tracked' in r['reason'] for r in report['kept'])
    assert not any(r['path'] == str(source/'oldest') for r in report['actions'])


@pytest.mark.parametrize('name', ['Save3.ess.bak', 'failed-checkpoint.ess.tmp', 'Save3.skse.old', 'save_001.xml.gz.bak',
                                  'quicksave.xml'])
def test_a_save_copy_with_another_suffix_is_kept_like_the_archive_helper_keeps_it(setup, name):
    """Release review 4.3.1: the archive helper treats these as saves; the backup helper must agree, or one of them
    retires what the other protects."""
    source, cfg, _ = setup
    p = source/'oldest'
    (p/name).write_bytes(b'a save copy')
    stamp = time.time() - 80*b.DAY                    # as old as the rest of the generation: only the save keeps it
    os.utime(p/name, (stamp, stamp))
    os.utime(p, (stamp, stamp))
    doc = b.plan(cfg, lambda _: '')
    assert not any(a['path'] == str(p) for a in doc['actions'])
    assert any(k['path'] == str(p) and 'save/profile' in k['reason'] for k in doc['kept']), doc['kept']
    assert (p/name).read_bytes() == b'a save copy'


@pytest.mark.parametrize('name', ['notes.essay.txt', 'skse.log', 'savegame.txt'])
def test_ordinary_names_are_not_saves(name):
    assert not b._is_save_path('c:/x/out/' + name)


@pytest.mark.real_reads_probe
def test_a_source_on_a_drive_that_records_no_reads_is_kept_and_says_why(setup, monkeypatch):
    """Release review 4.3.1: with no read record the "recently read" veto passed everything; now nothing is archived."""
    source, cfg, _ = setup
    monkeypatch.setattr(b, 'source_reads_recorded', lambda folder: b.NO_READ_RECORD)
    doc = b.plan(cfg)
    assert not doc['actions']
    assert any(k['path'] == str(source) and 'does not record reads' in k['reason'] and 'disablelastaccess' in k['reason']
               for k in doc['kept']), doc['kept']


@pytest.mark.real_reads_probe
def test_the_read_probe_runs_on_the_sources_own_drive_and_leaves_nothing(setup, monkeypatch):
    """Release review 4.3.1: probing %TEMP%'s drive kept every source on another drive, blaming that drive."""
    source, _cfg, _ = setup
    b._READS_RECORDED.clear()
    import tempfile
    monkeypatch.setattr(tempfile, 'gettempdir', lambda: 'Z:/not-the-sources-drive')
    before = sorted(p.name for p in source.iterdir())
    answer = b.source_reads_recorded(source)
    assert answer in ('', b.NO_READ_RECORD), answer          # measured on the source's drive, never "could not"
    assert sorted(p.name for p in source.iterdir()) == before


@pytest.mark.real_reads_probe
def test_a_network_source_is_never_probed_and_says_it_could_not_measure(monkeypatch, tmp_path):
    """Refused on the path alone: no probe folder is made and Windows is not even asked about the drive (asking
    can wait on the network). A reserved .invalid host, so nothing here can reach a real share."""
    b._READS_RECORDED.clear()
    made = []

    def touched(*a, **k):
        made.append((a, k))
        raise OSError('the probe reached the share')
    monkeypatch.setattr(b.tempfile, 'mkdtemp', touched)
    if os.name == 'nt':
        import ctypes
        monkeypatch.setattr(ctypes.windll.kernel32, 'GetDriveTypeW', lambda root: touched(root) or 3)
    monkeypatch.setattr(Path, 'resolve', lambda self, strict=False: Path('//unapproved.invalid/share/backups'))
    assert b.source_reads_recorded(tmp_path) == b.NO_READ_PROBE and not made


def test_a_retry_after_a_failed_apply_is_not_refused_for_housekeeps_own_reads(setup, monkeypatch):
    """The zip reads each member without recording it, so a retry of the same plan is not "read since the plan"."""
    source, cfg, recycler = setup

    def recorded_open(file, mode='r', *args, **kwargs):
        # An ordinary read is recorded, as NTFS does with last-access updates on. Set here, not left to the volume:
        # CI's Windows runners do not record reads, so `ZipFile.write`'s own read would go unnoticed there.
        if 'r' in mode and not isinstance(file, int):
            st = os.stat(file)
            os.utime(file, ns=(time.time_ns(), st.st_mtime_ns))
        return open(file, mode, *args, **kwargs)

    # Every ordinary way the module could read a source records it: ZipFile.write's own open, a bare open() in the
    # module, and io.open under Path.open/read_bytes. Only the unrecorded helper may read without a trace.
    monkeypatch.setattr(zipfile, 'open', recorded_open, raising=False)
    monkeypatch.setattr(b, 'open', recorded_open, raising=False)
    monkeypatch.setattr(io, 'open', recorded_open)
    # Python 3.10's pathlib binds its opener at import (CI 3.10.11: Path.open never reached the patched io.open), so
    # Path.open itself is recorded too.
    real_path_open = Path.open

    def recorded_path_open(self, mode='r', *args, **kwargs):
        if 'r' in mode:
            st = os.stat(self)
            os.utime(self, ns=(time.time_ns(), st.st_mtime_ns))
        return real_path_open(self, mode, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', recorded_path_open)
    doc = b.plan(cfg)

    def refuses(paths):
        return {p: 'too big for the Recycle Bin' for p in paths}
    b.apply(doc, cfg, refuses, b.digest(doc))                    # archived, then the recycle failed: retry
    rows = b.apply(doc, cfg, recycler, b.digest(doc))
    assert rows and all(r['recycled'] for r in rows)


def test_where_housekeeps_reads_cannot_be_hidden_the_generation_is_kept_and_says_why(setup, monkeypatch):
    """open_unrecorded falls back to an ordinary read (another owner's file, an ACL): a later read by someone else
    could not be told apart from housekeep's own (review round 3: carrying its own look forward hid real reads for
    NTFS's 1-hour, relatime's 24-hour window), so the generation is kept with a named reason."""
    source, cfg, recycler = setup
    helper = b._reads_helper()
    def recorded_open(path):
        # The fallback's read is recorded, as NTFS does with last-access updates on. Set here, not left to the
        # volume: CI's Windows runners do not record reads, so a real read would leave atime unchanged.
        st = os.stat(path)
        os.utime(path, ns=(time.time_ns(), st.st_mtime_ns))
        return open(path, 'rb')

    monkeypatch.setattr(helper, 'open_unrecorded', recorded_open)
    for d in source.iterdir():
        for f in d.rglob('*'):
            if f.is_file():
                st = f.stat()
                os.utime(f, ns=(st.st_mtime_ns - 10**9 * 3 * 86400, st.st_mtime_ns))  # old read: NTFS records the next
    doc = b.plan(cfg)
    assert not doc['actions']
    assert any(k['reason'] == b.OWN_READS_RECORDED for k in doc['kept']), doc['kept']


def test_a_read_since_the_plan_refuses_even_right_after_housekeeps_own_look(setup):
    """No blind window: apply compares the read time from before any look of housekeep's, never its own."""
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    target = Path(doc['actions'][0]['path']) / 'script.py'
    s = target.stat()
    os.utime(target, ns=(int((doc['actions'][0]['last_read'] + 1) * 10**9), s.st_mtime_ns))  # one second later
    with pytest.raises(b.Refused, match='read since the plan'):
        b.apply(doc, cfg, recycler, b.digest(doc))


def test_a_backup_read_after_the_plan_is_not_archived(setup):
    """Compared with the read time the plan recorded, never the clock: someone opened it, so it may be in use."""
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    assert doc['actions'] and all('last_read' in a for a in doc['actions'])
    target = Path(doc['actions'][0]['path']) / 'script.py'
    s = target.stat()
    os.utime(target, ns=(s.st_mtime_ns + 10**9 * 3600 * 24 * 30, s.st_mtime_ns))     # read later; contents unchanged
    with pytest.raises(b.Refused, match='read since the plan'):
        b.apply(doc, cfg, recycler, b.digest(doc))
    assert target.exists()


def test_a_plan_without_read_times_is_refused(setup):
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    for a in doc['actions']:
        del a['last_read']
    with pytest.raises(b.Refused, match='predates the read check'):
        b.apply(doc, cfg, recycler, b.digest(doc))
