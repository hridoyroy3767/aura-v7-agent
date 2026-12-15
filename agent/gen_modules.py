#!/usr/bin/env python3
"""P0 — one interface description, generated.

Adopts the decision: **edges are the truth**, `io` becomes a derived view.

Output: contracts/modules.json — 43 modules, each with
  * `file`      (the path the coding agent must create)
  * `consumes`  (labels of edges entering it)
  * `produces`  (labels of edges leaving it)
  * `ioLegacy`  (the prose from the v7 model, kept only so nothing is silently deleted)
  * `probe`     (the acceptance check, English, from the contract)

Nothing downstream may read `ioLegacy`; `audit.sh` fails if any module has an empty
`consumes`/`produces` pair while also having edges.
"""
from __future__ import annotations
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODEL = ROOT / 'review_assets' / 'AURA_v7_model.json'
OUT = ROOT / 'contracts' / 'modules.json'


def parts(label: str) -> list[str]:
    out = []
    for chunk in re.split(r'[/,+]', label):
        c = re.sub(r'\s+', ' ', chunk).strip()
        if c:
            out.append(c)
    return out


def main() -> int:
    m = json.loads(MODEL.read_text(encoding='utf-8'))
    modules = {}
    for n in m['nodes']:
        ins, outs = [], []
        for e in m['edges']:
            if e['to'] == n['id']:
                ins += parts(e['label'])
            if e['from'] == n['id']:
                outs += parts(e['label'])
        modules[n['id']] = {
            'title': n['title'],
            'file': n['file'],
            'lane': n['lane'],
            'row': n['row'],
            'process': n['proc'],
            'risk': n['risk'],
            'consumes': sorted(set(ins)),
            'produces': sorted(set(outs)),
            'ioLegacy': {'in': n['io']['in'], 'out': n['io']['out']},
            'probe': n.get('probeEn') or n.get('probe'),
            'libs': n['libs'],
            'source': 'edges',
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        'generated_by': 'agent/gen_modules.py',
        'rule': 'consumes/produces are the labels of the edges that touch the module; ioLegacy is retired',
        'count': len(modules),
        'modules': modules,
    }, indent=2, ensure_ascii=False), encoding='utf-8')
    empty = [k for k, v in modules.items() if not v['consumes'] and not v['produces']]
    print(f"modules written      : {len(modules)}")
    print(f"edge-less modules    : {len(empty)} {empty}")
    print(f"interface terms      : {sum(len(v['consumes']) + len(v['produces']) for v in modules.values())}")
    print(f"output               : {OUT.relative_to(ROOT)}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
