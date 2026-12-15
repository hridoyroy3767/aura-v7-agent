#!/usr/bin/env python3
"""P0 — resolve the io/edge disagreement found in the v7 contract.

The contract carries two interface descriptions. `edges` says what actually flows; `io.in/out`
is prose. Where they disagree a coding agent invents producers that do not exist, so this
script produces a *proposal* to replace `io` with what the edges say, and reports anything
the edges do not explain.

It writes `agent/io_proposal.json`; it does not touch the v7 HTML.
Run: python3 agent/resolve_io.py
"""
from __future__ import annotations
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODEL = ROOT / 'review_assets' / 'AURA_v7_model.json'

def norm(s: str) -> list[str]:
    """'SpawnBridge / RPC' → ['spawnbridge', 'rpc']"""
    parts = [p.strip().lower() for p in re.split(r'[/,+()]', s) if p.strip()]
    return [re.sub(r'[^a-z0-9_\- ]', '', p).strip() for p in parts if p]

def main() -> int:
    m = json.loads(MODEL.read_text(encoding='utf-8'))
    nodes = {n['id']: n for n in m['nodes']}
    edges = m['edges']

    # what each node is told it receives/sends, taken from the labels of its edges
    from_labels: dict[str, set[str]] = {nid: set() for nid in nodes}
    to_labels: dict[str, set[str]] = {nid: set() for nid in nodes}
    for e in edges:
        to_labels[e['to']].update(norm(e['label']))
        from_labels[e['from']].update(norm(e['label']))

    proposal, unexplained, orphan_edges = {}, {}, []
    for nid, n in nodes.items():
        ins = sorted({x for v in n['io']['in'] for x in norm(v)})
        outs = sorted({x for v in n['io']['out'] for x in norm(v)})
        keep_in = [i for i in ins if i in to_labels[nid]]
        keep_out = [o for o in outs if o in from_labels[nid]]
        drop_in = [i for i in ins if i not in to_labels[nid]]
        drop_out = [o for o in outs if o not in from_labels[nid]]
        new_in = sorted(set(keep_in) | to_labels[nid])
        new_out = sorted(set(keep_out) | from_labels[nid])
        proposal[nid] = {'in': new_in, 'out': new_out}
        if drop_in or drop_out:
            unexplained[nid] = {'drop_in': drop_in, 'drop_out': drop_out}
        if not to_labels[nid] and not from_labels[nid]:
            orphan_edges.append(nid)

    out = {'model': 'AURA_v7_model.json', 'generated_by': 'agent/resolve_io.py',
           'rule': 'io := the labels of the edges that actually touch this module',
           'proposal': proposal,
           'prose_that_has_no_edge': unexplained,
           'modules_with_no_edges': orphan_edges}
    dest = ROOT / 'agent' / 'io_proposal.json'
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')

    total = sum(len({x for v in n['io']['in'] for x in norm(v)}) +
                len({x for v in n['io']['out'] for x in norm(v)}) for n in nodes.values())
    dropped = sum(len(v['drop_in']) + len(v['drop_out']) for v in unexplained.values())
    print(f"modules                : {len(nodes)}")
    print(f"io terms declared      : {total}")
    print(f"terms with no edge     : {dropped} of {total}  ({(dropped/total*100):.0f}% — the invented ones)")
    print(f"modules without edges  : {len(orphan_edges)} {orphan_edges}")
    print(f"proposal written       : {dest.relative_to(ROOT)}")
    return 0

if __name__ == '__main__':
    sys.exit(main())
