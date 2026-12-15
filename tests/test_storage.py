"""P4 storage gate: migrations, encryption at rest, FTS search, redacted traces."""
import pathlib, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'runtime'))

from myagent.storage.db import Store, SCHEMA_VERSION, Vault, _redact


def fresh(tmp_path=None):
    d = pathlib.Path(tmp_path or tempfile.mkdtemp())
    return Store(d / 'aura.db', vault=Vault(b'k' * 32))


def test_migrations_are_idempotent(tmp_path):
    s = fresh(tmp_path)
    assert s.version() == SCHEMA_VERSION
    s.close()
    s2 = fresh(tmp_path)                       # reopen the same file
    assert s2.version() == SCHEMA_VERSION, 'reopening must not re-run migrations'
    s2.close()


def test_content_is_not_plaintext_on_disk(tmp_path):
    s = fresh(tmp_path)
    sid = s.create_session('টেস্ট')
    tid = s.add_turn(sid, 'user', 'আমার পাসওয়ার্ড হলো গোপন-১২৩', lang='bn')
    s.conn.execute('PRAGMA wal_checkpoint(FULL)')
    raw = (pathlib.Path(tmp_path) / 'aura.db').read_bytes()
    assert 'গোপন-১২৩'.encode('utf-8') not in raw, 'turn text must not be readable in the db file'
    assert 'গোপন-১২৩' in s.turn_text(tid), 'and it must still decrypt'
    s.close()


def test_fts_finds_bangla_sql_and_english(tmp_path):
    s = fresh(tmp_path)
    sid = s.create_session()
    s.add_turn(sid, 'user', 'কাজটা কেমন চলছে ভাই?')
    s.add_turn(sid, 'user', 'open the quarterly report in excel')
    s.add_turn(sid, 'user', 'SELECT * FROM invoices WHERE total > 1000')
    assert s.search('চলছে'), 'Bangla token search failed'
    assert s.search('quarterly'), 'English token search failed'
    assert s.search('invoices'), 'SQL text search failed'
    s.close()


def test_forget_is_soft_and_idempotent(tmp_path):
    s = fresh(tmp_path)
    mid = s.add_memory('user prefers Bangla replies')
    assert s.forget(mid) is True
    assert s.forget(mid) is False, 'second forget must report nothing changed'
    row = s.conn.execute('SELECT deleted_at FROM memories WHERE id=?', (mid,)).fetchone()
    assert row['deleted_at'] is not None
    s.close()


def test_traces_redact_secrets_and_replay_in_order(tmp_path):
    s = fresh(tmp_path)
    s.trace('t1', 1, 'plan', {'verb': 'send_message', 'args': {'token': 'abc', 'body': 'hi'}})
    s.trace('t1', 2, 'policy', {'verdict': 'CONFIRM'})
    rep = s.replay('t1')
    assert [r['seq'] for r in rep] == [1, 2]
    assert rep[0]['data']['args']['token'] == '[redacted]'
    assert rep[0]['data']['args']['body'] == 'hi', 'non-secret fields must survive for replay'
    s.close()


def test_redact_handles_nesting_and_long_strings():
    out = _redact({'a': {'api_key': 'x', 'keep': 'y'}, 'big': 'z' * 9000})
    assert out['a']['api_key'] == '[redacted]' and out['a']['keep'] == 'y'
    assert out['big'].endswith('…') and len(out['big']) < 4100
