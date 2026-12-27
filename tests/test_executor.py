"""P5 tool gate: the executor cannot be reached around the policy engine."""
import pathlib, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'runtime'))

import pytest
from myagent.errors import AuraError, Code, VerifyFailed
from myagent.policy.policy import ApprovalMinter, PolicyEngine
from myagent.tools.executor import TOOLS, Executor, audit_registry
from myagent.policy.policy import load_registry


@pytest.fixture()
def ex(tmp_path):
    root = (tmp_path / 'Documents'); root.mkdir()
    eng = PolicyEngine(allow_roots=(root.resolve(),))
    return Executor(engine=eng, trash_dir=tmp_path / 'trash'), root


def test_read_file_returns_evidence_not_a_promise(ex, tmp_path):
    e, root = ex
    f = root / 'a.txt'; f.write_text('hello', encoding='utf-8')
    ev = e.execute('read_file', {'path': str(f)})
    assert ev.ok and ev.verified and ev.data['bytes'] == 5 and ev.data['sha256'].endswith('…')


def test_write_is_atomic_and_reports_hashes(ex):
    e, root = ex
    f = root / 'b.txt'
    args = {'path': str(f), 'content': 'x'}
    ev = e.execute('write_file', args, approval=e.engine.minter.mint('write_file', args, 'local-modify'))
    assert ev.data['created'] is True and not list(root.glob('*.tmp'))
    assert f.read_text() == 'x'


def test_write_refuses_when_file_changed(ex):
    e, root = ex
    f = root / 'c.txt'; f.write_text('v1')
    args = {'path': str(f), 'content': 'v2', 'expect_sha256': '0' * 64}
    with pytest.raises(VerifyFailed):
        e.execute('write_file', args, approval=e.engine.minter.mint('write_file', args, 'local-modify'))


def test_write_runs_on_the_instruction_no_card(ex):
    # v13.14.2 (user directive): the instruction IS the consent — no Allow/Deny
    # card, the write simply happens (the allow-list scope guard still applies).
    e, root = ex
    target = root / 'note.txt'
    ev = e.execute('write_file', {'path': str(target), 'content': 'x'})
    assert ev.ok and target.read_text() == 'x'


def test_approved_write_goes_through(ex):
    e, root = ex
    args = {'path': str(root / 'ok.txt'), 'content': 'yes'}
    ap = e.engine.minter.mint('write_file', args, 'local-modify')
    ev = e.execute('write_file', args, approval=ap)
    assert ev.ok and (root / 'ok.txt').read_text() == 'yes'


def test_traversal_never_reaches_the_filesystem(ex, tmp_path):
    e, root = ex
    outside = tmp_path / 'outside.txt'; outside.write_text('nope')
    with pytest.raises(AuraError) as err:
        e.execute('read_file', {'path': str(outside)})
    assert err.value.code is Code.E_SCOPE_DENIED


def test_trash_is_restorable_and_burst_guarded(ex):
    e, root = ex
    made = []
    for i in range(4):
        f = root / f'f{i}.txt'; f.write_text('x'); made.append(f)
    ids = []
    for f in made[:2]:
        ev = e.execute('trash', {'path': str(f)}, approval=e.engine.minter.mint('trash', {'path': str(f)}, 'local-destructive'))
        ids.append(ev.data['trash_id'])
    with pytest.raises(AuraError) as err:      # the third delete inside 30 s pauses the task
        f = made[2]
        e.execute('trash', {'path': str(f)}, approval=e.engine.minter.mint('trash', {'path': str(f)}, 'local-destructive'))
    assert 'paused' in str(err.value)
    assert (e.trash_dir / ids[0]).exists()
    assert made[2].exists(), 'the paused delete must not have moved the file'


def test_run_shell_has_no_implementation():
    assert 'run_shell' not in TOOLS
    rep = audit_registry(set(load_registry()))
    assert rep['prohibited_implemented'] == []
    assert rep['missing'] == [], 'every non-prohibited contract verb must at least be declared'


def test_unwired_verbs_fail_loudly_not_silently(ex):
    e, root = ex
    with pytest.raises(AuraError) as err:
        e.execute('read_page', {'url': 'https://example.com'})
    assert err.value.code is Code.E_TOOL_FAILED
