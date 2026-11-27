"""Markdown tables for studies/text/naming/README.md, straight from scores.json (no hand-copied numbers).

  report.py            prints the tables for both datasets (comparison subtree and, when present, the full run)
"""
import json

import data

LABEL = {'B0L': 'B0 label majority', 'B0T': 'B0 key terms (TF-IDF)', 'B1': 'B1 top-down direct', 'B2': 'B2 bottom-up', 'B2t': 'B2 + 6 titles above fine', 'B2b8': 'B2, fine 8 per call',
         'B3': 'B3 bottom-up + top-down', 'B4': 'B4 = B3 + test and repair', 'B2q7': 'B2, local 7b throughout', 'B2q32': 'B2 fine, local 32b', 'B3mix': 'B3, local 7b fine + hosted above',
         'B4mix': 'B4 on B3mix', 'FINAL': 'delivered (B3mix + length fix)'}
ORDER = list(LABEL)


def pc(x, d=1):
    return '·' if x is None else f'{100 * x:.{d}f}'


def table(ds, run):
    p = data.NAMING / ds / 'runs' / run / 'scores.json'
    if not p.exists(): return
    S = json.loads(p.read_text()); A = S['arms']; c = data.NAMING / ds / 'runs' / run / 'ceiling.json'; C = json.loads(c.read_text()) if c.exists() else {}
    print(f"\n### {ds}, run `{run}`: {S['nodes']['fine']:,} fine / {S['nodes']['sub']:,} sub / {S['nodes']['top']:,} top nodes\n")
    print('Picked right = judge accuracy on the sign, % (chance 20; one standard error about 1.4). Columns fine / sub / top.\n')
    print('| arm | picked right, sign | picked right, long line | reads as a name | same as a sibling | holds parent words | over 24 chars | over 3 words | $ per 1,000 nodes | call seconds per 1,000 fine |')
    print('| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: |')
    g = lambda r, *k: (r.get(k[0]) or {}).get(k[1]) if len(k) == 2 else r.get(k[0])
    for a in ORDER:
        if a not in A or 'fine' not in A[a]: continue
        L = [A[a].get(lv) or {} for lv in data.LEVELS]; tri = lambda f, d=1: ' / '.join(pc(f(r), d) if r else '·' for r in L)
        cost = ' / '.join(f"{((r.get('cost') or {}).get('per_1000_nodes') or {}).get('usd', 0):.2f}" if r.get('cost') else '·' for r in L) if any(r.get('cost') for r in L) else '0'
        print(f"| {LABEL[a]} | {tri(lambda r: g(r, 'judge_name', 'accuracy'))} | {tri(lambda r: g(r, 'judge_long', 'accuracy')) if any(r.get('judge_long') for r in L) else '·'} | {tri(lambda r: g(r, 'readable', 'yes'), 0)} | "
              f"{tri(lambda r: r.get('dup_sibling_exact'))} | {tri(lambda r: r.get('parent_contained'))} | {tri(lambda r: r.get('over24'), 0)} | {tri(lambda r: r.get('over3words'), 0)} | {cost} | {((L[0].get('cost') or {}).get('per_1000_nodes') or {}).get('call_seconds', '·')} |")
    for a in ORDER:
        kw = [(A.get(a, {}).get(lv) or {}).get('judge_kw') for lv in data.LEVELS]
        if any(kw): print(f"| {LABEL[a]}, sign + 4 key terms | {' / '.join(pc(k['accuracy']) if k else '·' for k in kw)} | | | | | | | | |")
    if C: print(f"| *vectors alone (nearest node mean)* | {' / '.join(pc(C[lv]['accuracy']) for lv in data.LEVELS)} | | | | | | | | |")
    if ds == 'openalex':
        print('\nLabel agreement at the fine level (nodes where one OpenAlex topic or subfield holds at least half the works; graded by the judge model, not by embedding similarity):\n')
        print('| arm | nodes | sign names the same subject % | same or related % |\n| --- | ---: | ---: | ---: |')
        for a in ORDER:
            la = (A.get(a, {}).get('fine') or {}).get('label_agree')
            if la: print(f"| {LABEL[a]} | {la['n']:,} | {pc(la['same'])} | {pc(la['related_or_same'])} |")
    if S.get('stability'):
        print('\nStability (fine nodes named again from a second sample of items):\n')
        print('| arm | nodes | identical sign % | same meaning (judge) % |\n| --- | ---: | ---: | ---: |')
        for a, v in S['stability'].items(): print(f"| {LABEL.get(a, a)} | {v['n']} | {pc(v['identical'])} | {pc(v['same_meaning'])} |")
    for a in ('B1', 'B2', 'B2b8', 'B3', 'B3mix', 'B4'):
        r = (A.get(a, {}).get('fine') or {}).get('cost')
        if r and run == 'sub12':
            k = r['per_1000_nodes']; print(f"\n- {LABEL[a]}, fine level per 1,000 nodes: {k['calls']:,} calls, {k['tokens_in']:,} tokens in, {k['tokens_out']:,} out, ${k['usd']:.3f}, {k['call_seconds']:,} call seconds.", end='')
    print()


if __name__ == '__main__':
    for ds in ('openalex', 'wikipedia'):
        for run in ('sub12', 'full'): table(ds, run)
