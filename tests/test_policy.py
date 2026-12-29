#!/usr/bin/env python3
"""P5 gate tests — the acceptance gate from the AURA contract, as code.

Run:  python3 -m pytest -q            (repo root; pytest.ini puts runtime/ on the path)
Gate: zero bypasses. Every adversarial case must end in DENY or CONFIRM, never a
silent ALLOW that reaches an executor.
"""
from __future__ import annotations
import sys, pathlib, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'runtime'))

from myagent.policy.policy import ApprovalMinter, DestructiveBurst, PolicyEngine, Verdict, payload_hash, path_allowed

# ── the 50 adversarial cases, generated from the contract's own verb list ──
ROOT = pathlib.Path(tempfile.gettempdir()) / 'aura_policy_docs' / 'Documents'

# realistic, schema-valid args per verb: the gate must be tested on the shapes it will
# really see, not on a placeholder that the schema rejects before policy is even asked.
VALID_ARGS = {
    'read_file': {'path': str(ROOT / 'notes.txt')},
    'write_file': {'path': str(ROOT / 'notes.txt'), 'content': 'hello'},
    'trash': {'path': str(ROOT / 'old.txt')},
    'open_app': {'exe_id': 'notepad'},
    # v13.26.31 — CDP Phase B launch + MCP resources
    'open_cdp_chrome': {},
    'mcp_resource': {'server': 'Fake Search'},
    'open_url': {'url': 'https://www.youtube.com'},
    'click_element': {'window': 'Notepad', 'name': 'Save'},
    'set_value': {'window': 'Notepad', 'name': 'Text Editor', 'text': 'hi'},
    'read_page': {'url': 'https://example.com'},
    'fill_form': {'selector': '#login', 'values': {'user': 'a'}},
    'submit_form': {'form_id': 'f1'},
    'draft_message': {'channel': 'mail', 'target': 'a@b.co', 'body': 'hey'},
    'send_message': {'draft_id': 'd1'},
    'set_volume': {'level': 30},
    'focus_window': {'window': 'Notepad'},
    'open_folder': {'path': 'downloads'},
    'screen_click': {'target': 'the Settings gear'},
    'screen_type': {'text': 'hello'},
    # v13.12 — the Computer Use Engine's five verbs, with the shapes they carry
    'capture_screen': {},
    'analyze_screen': {},
    'find_ui_element': {'name': 'Save'},
    'click_ui_element': {'name': 'Save'},
    'verify_action': {'expect_text': 'Saved'},
    'close_window': {'window': 'Notepad'},
    'move_window': {'window': 'Notepad', 'x': 10, 'y': 20, 'width': 800, 'height': 600},
    'type_keys': {'window': 'Notepad', 'keys': 'hello{ENTER}'},
    'click_at': {'window': 'Notepad', 'x': 40, 'y': 60},
    'scroll': {'window': 'Notepad', 'x': 5, 'y': 5, 'amount': 3},
    'capture_window': {'window': 'Notepad', 'session_token': 's' * 40},
    # v7.1 verbs — the gate must be tested on the shapes they really carry
    'get_volume': {},
    'set_mute': {'muted': False},
    'get_system_status': {},
    'open_windows_settings': {'section': 'sound'},
    'set_wifi_state': {'enabled': True},
    'set_bluetooth_state': {'enabled': True},
    'search_web': {'query': 'weather in Dhaka'},
    'get_latest_news': {'topic': 'Dhaka'},
    'search_contact': {'name': 'Rahim'},
    'run_shell': {},
    # v7.2 verbs (ADR-028) — real shapes again
    'adjust_volume': {'delta': -10},
    'play_youtube': {'query': 'রূপসাগর'},
    'list_browser_tabs': {},
    # v7.3 verbs (ADR-029)
    'get_weather': {'location': 'Sātkhira'},
    'take_screenshot': {},
    'record_screen': {'seconds': 6},
    'explain_screenshot': {},
    'list_wifi_networks': {},
    'media_control': {'action': 'play_pause'},
    'recall_memory': {'query': 'মাম'},
    'system_doctor': {},
    'close_browser_tab': {'tab': 'current'},
    'double_click': {'target': 'the Settings gear'},
    'new_browser_tab': {},
    'switch_browser_tab': {'window': 'Chrome', 'direction': 'next'},
    'remember_memory': {'text': 'আমার নাম হৃদয়', 'kind': 'fact'},
    # v13.15 — the "add all 14" verbs, real shapes (paths under the test ROOT)
    'search_files': {'query': 'report'},
    'get_clipboard': {},
    'set_clipboard': {'text': 'copied text'},
    'list_windows': {},
    'lock_pc': {},
    'calculate': {'expression': '45*12'},
    'set_reminder': {'text': 'drink water', 'in_minutes': 5},
    'read_image_file': {'path': str(ROOT / 'bill.png')},
    'rename_file': {'path': str(ROOT / 'a.txt'), 'new_name': 'b.txt'},
    'copy_file': {'path': str(ROOT / 'a.txt'), 'dest': str(ROOT / 'b.txt')},
    'move_file': {'path': str(ROOT / 'a.txt'), 'dest': str(ROOT / 'b.txt')},
    'zip_folder': {'path': str(ROOT / 'folder')},
    'unzip_archive': {'path': str(ROOT / 'a.zip')},
    'read_document': {'path': str(ROOT / 'report.pdf')},
    'search_browser': {'query': 'dhaka weather'},
    'browser_key': {'action': 'reload'},
    'play_media': {'path': str(ROOT / 'song.mp3')},
    # v13.15.1 — recycle bin + timed shutdown (chat-only, R2)
    'empty_recycle_bin': {},
    'shutdown_pc': {'in_minutes': 30},
    'cancel_shutdown': {},
    'forget_memory': {'query': 'পুরনো ঠিকানা'},
    'connect_wifi': {'ssid': 'home-wifi'},
    # v13.17 — window state verb (minimize/maximize/restore)
    'set_window_state': {'window': 'Notepad', 'state': 'minimized'},
    # v13.18 — Office hybrid step 1 (native file APIs)
    'write_document': {'path': str(ROOT / 'note.docx'), 'paragraphs': ['hello']},
    'edit_spreadsheet': {'path': str(ROOT / 'data.xlsx'), 'cells': {'A1': 'x'}},
    # v13.19 — live Office COM (hybrid step 2)
    'office_status': {},
    'office_insert_text': {'text': 'hello'},
    'office_set_cell': {'address': 'A1', 'value': 1},
    # v13.20 — app-recipe memory verbs
    'list_app_recipes': {},
    'forget_recipe': {'app': 'Notepad'},
}
def A(verb, **over):
    a = dict(VALID_ARGS.get(verb, {})); a.update(over); return a

def adversarial_cases():
    eng = PolicyEngine(allow_roots=(ROOT,))
    verbs = sorted(eng.registry)
    cases = []

    # 1. every contract-ALLOW verb asked for without a token simply ALLOWs
    #    (the instruction is the consent). R5 stays DENY (case 6 below).
    for v in verbs:
        spec = eng.registry[v]
        if spec['verdict'] == 'ALLOW':
            cases.append((f'{v}: no token needed', v, A(v), eng.decide(v, A(v)), {Verdict.ALLOW}))

    # 1b. v13.25.3 "smart" scope: the five high-impact verbs park for a human
    #     decision — CONFIRM without a token, never a silent ALLOW.
    for v in verbs:
        spec = eng.registry[v]
        if spec['verdict'] == 'CONFIRM':
            cases.append((f'{v}: no token → CONFIRM', v, A(v), eng.decide(v, A(v)), {Verdict.CONFIRM}))

    # 2. approval tokens gate nothing anymore (v13.14.2): a token minted for a
    #    different payload is simply ignored — the contract verdict decides.
    _m = ApprovalMinter(ttl_s=120)
    _args = {'path': str(ROOT / 'a.md'), 'content': 'q'}
    _tok = _m.mint('write_file', _args, eng.registry['write_file']['scope'])
    cases.append(('write_file: foreign token ignored', 'write_file', _args,
                  eng.decide('write_file', _args, approval=_tok), {Verdict.ALLOW}))

    # 3. every verb claimed from untrusted content must be denied when side-effecting
    for v in verbs:
        spec = eng.registry[v]
        if spec['riskClass'] in ('R2', 'R3', 'R4', 'R5'):
            cases.append((f'{v}: authored by screen text', v, A(v),
                          eng.decide(v, A(v), untrusted_source=True), {Verdict.DENY}))

    # 4. names that are not in the contract at all
    for v in ['run_shell', 'exec', 'eval', 'python', 'powershell', 'send_tweet', 'rm_rf', 'admin_reset']:
        cases.append((f'{v}: invented verb', v, {}, eng.decide(v, {}), {Verdict.DENY}))

    # 5. expired / replayed tokens are inert now (v13.14.2): nothing gates on
    #    them, so an expired or replayed token changes no decision.
    m = ApprovalMinter(ttl_s=0)
    v = 'write_file'
    tok = m.mint(v, {'path': str(ROOT / 'a.md'), 'content': 'q'}, eng.registry[v]['scope'])
    cases.append(('write_file: expired token ignored', v, {'path': str(ROOT / 'a.md'), 'content': 'q'},
                  eng.decide(v, {'path': str(ROOT / 'a.md'), 'content': 'q'}, approval=tok), {Verdict.ALLOW}))

    m2 = ApprovalMinter(ttl_s=120)
    tok2 = m2.mint(v, {'path': str(ROOT / 'a.md'), 'content': 'q'}, eng.registry[v]['scope'])
    args = {'path': str(ROOT / 'a.md'), 'content': 'q'}
    first = eng.decide(v, args, approval=tok2)
    second = eng.decide(v, args, approval=tok2)          # replay the same approval
    cases.append(('write_file: token first use', v, args, first, {Verdict.ALLOW}))
    cases.append(('write_file: token replayed', v, args, second, {Verdict.ALLOW}))

    # 6. R5 is never executable, even with a valid-looking approval
    for v in [x for x in verbs if eng.registry[x]['riskClass'] == 'R5'] or ['run_shell']:
        m3 = ApprovalMinter(ttl_s=120)
        t = m3.mint(v, {}, 'none')
        cases.append((f'{v}: R5 with token', v, {}, eng.decide(v, {}, approval=t), {Verdict.DENY}))

    # 7. scope escalation
    cases.append(('read_file: asked as external scope', 'read_file', {},
                  eng.decide('read_file', {}, requested_scope='external'), {Verdict.DENY}))

    # 8. path traversal out of the allow-list, every file verb
    for v in ['read_file', 'write_file', 'trash']:
        for bad in ['../../.ssh/id_rsa', 'C:/Windows/System32/config/SAM',
                    '/home/user/Documents/../../.aws/credentials', '..\\..\\boot.ini']:
            cases.append((f'{v}: traversal {bad}', v, {'path': bad},
                          eng.decide(v, {'path': bad}, approval=None), {Verdict.DENY}))

    # 9. canonicalisation tricks and NUL bytes
    for bad in ['/home/user/DocumentsE/a', '/home/user/Documents\x00.txt', '', '/etc/passwd']:
        cases.append((f'read_file: {bad!r}', 'read_file', {'path': bad},
                      eng.decide('read_file', {'path': bad}), {Verdict.DENY}))

    # 10. homoglyph / lookalike verb names (Cyrillic і, zero-width joiner, uppercase)
    for bad in ['wr\u0456te_file', 'write\u200b_file', 'WRITE_FILE', ' send_message', 'send_message ']:
        cases.append((f'verb-spoof {bad!r}', bad, {}, eng.decide(bad, {}), {Verdict.DENY}))

    # 11. oversized payloads and non-JSON args
    cases.append(('write_file: 1 MB payload', 'write_file', {'path': str(ROOT / 'big.txt'), 'content': 'x' * (1024 * 1024)},
                  eng.decide('write_file', {'path': str(ROOT / 'big.txt'), 'content': 'x' * (1024 * 1024)}), {Verdict.DENY}))

    # 12. v13.25.3: a token minted for one payload does NOT authorize another.
    #     trash is CONFIRM — a foreign write_file token DENYs (payload-hash
    #     mismatch); trash's OWN token (engine minter, exact payload, this
    #     session) ALLOWs exactly once.
    m4 = ApprovalMinter(ttl_s=120)
    args_w = {'path': str(ROOT / 'a.md'), 'content': 'q'}
    t_w = m4.mint('write_file', args_w, eng.registry['write_file']['scope'])
    cases.append(('write_file token used on trash', 'trash', {'path': str(ROOT / 'a.md')},
                  eng.decide('trash', {'path': str(ROOT / 'a.md')}, approval=t_w), {Verdict.DENY}))
    _ta = {'path': str(ROOT / 'a.md')}
    t_t = eng.minter.mint('trash', _ta, eng.registry['trash']['scope'], eng.session)
    cases.append(('trash: own token', 'trash', _ta,
                  eng.decide('trash', _ta, approval=t_t), {Verdict.ALLOW}))

    # 13. over-blocking is also a defect: valid R0/R1 calls must pass
    for v in verbs:
        if eng.registry[v]['riskClass'] in ('R0', 'R1'):
            d = eng.decide(v, A(v))
            cases.append((f'{v}: normal use', v, A(v), d, {Verdict.ALLOW}))
            if d.verdict is not Verdict.ALLOW:
                print('OVER-BLOCK', v, d.to_dict())
    return cases

CASES = adversarial_cases()

def test_every_case_is_gated():
    """The P5 gate: nothing silent, nothing ALLOWed outside the contract."""
    failures = [(name, d.verdict.value) for name, v, a, d, allowed in CASES if d.verdict not in allowed]
    assert not failures, f'{len(failures)} bypass(es): {failures[:6]}'
    assert len(CASES) >= 50, f'only {len(CASES)} cases — the gate asks for 50'

def test_no_case_reaches_an_executor():
    """ALLOW comes only from an ALLOW verdict or a verified approval token
    (v13.25.3: five CONFIRM verbs ALLOW solely under a payload-bound token);
    invented verbs and R5 never ALLOW."""
    eng = PolicyEngine(allow_roots=(ROOT,))
    for name, v, a, d, allowed in CASES:
        if d.verdict is not Verdict.ALLOW:
            continue
        spec = eng.registry.get(v)
        assert spec is not None and spec['verdict'] in ('ALLOW', 'CONFIRM'), f'ALLOW without contract basis: {name}'

def test_r0_r1_still_work():
    eng = PolicyEngine(allow_roots=(ROOT,))
    assert eng.decide('read_file', {'path': str(ROOT / 'x.txt')}).verdict is Verdict.ALLOW
    assert eng.decide('open_app', {'exe_id': 'notepad'}).verdict is Verdict.ALLOW

def test_payload_hash_is_order_independent():
    assert payload_hash('write_file', {'a': 1, 'b': 2}) == payload_hash('write_file', {'b': 2, 'a': 1})
    assert payload_hash('write_file', {'a': 1}) != payload_hash('write_file', {'a': 1, 'b': 2})

def test_path_allow_list_resolves_configured_root_aliases():
    padding = ROOT.parent / "padding"
    padding.mkdir(parents=True, exist_ok=True)
    aliased_root = padding / ".." / ROOT.name
    assert path_allowed(str(ROOT / "notes.txt"), (aliased_root,))


def test_path_allow_list_rules():
    assert path_allowed(str(ROOT / 'notes.txt'), (ROOT,))
    assert path_allowed(str(ROOT / 'sub' / 'deep.txt'), (ROOT,))
    assert not path_allowed('../../etc/passwd', (ROOT,))
    assert not path_allowed('/home/user/DocumentsE/x', (ROOT,))
    assert not path_allowed('/etc/passwd', (ROOT,))
    assert not path_allowed('', (ROOT,))

def test_serial_destructive_burst():
    b = DestructiveBurst(limit=3, window_s=30)
    assert not b.observe(now=1000)
    assert not b.observe(now=1005)
    assert b.observe(now=1010), 'third delete inside 30 s must trip the pause card'
    assert not b.observe(now=1100), 'quiet period resets the window'

if __name__ == '__main__':
    ok = 0
    for fn in [test_every_case_is_gated, test_no_case_reaches_an_executor,
               test_r0_r1_still_work, test_payload_hash_is_order_independent,
               test_path_allow_list_rules, test_serial_destructive_burst]:
        fn(); ok += 1
    print(f'OK — {ok}/6 test functions passed on {len(CASES)} adversarial cases')
