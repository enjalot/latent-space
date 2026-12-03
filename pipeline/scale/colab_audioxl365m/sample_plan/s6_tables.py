"""Stage 6: render the markdown tables used in audit.md / plan.md and write summary.json from the stage 4-5 outputs.

Writes sample_plan/tables/*.md fragments and sample_plan/summary.json. The prose in audit.md / plan.md is written
by hand around these fragments.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

SP = Path('/data2/hunt-lab/hexmap/build/audioxl365m/sample_plan')
T = SP / 'tables'
C = 1_046_727


def fmt(x):
    if isinstance(x, (int, np.integer)):
        return f'{x:,}'
    if isinstance(x, float):
        return f'{x:,.1f}'
    return str(x)


def md(df):
    cols = list(df.columns)
    lines = ['| ' + ' | '.join(cols) + ' |', '|' + '|'.join('---' if i == 0 else '---:' for i in range(len(cols))) + '|']
    for _, r in df.iterrows():
        lines.append('| ' + ' | '.join(fmt(r[c]) for c in cols) + ' |')
    return '\n'.join(lines)


def kind_label(r):
    ks = [('hosted_nc', 'hosted parquet (noncommercial)'), ('hosted_os', 'hosted parquet (open/sharealike)'),
          ('hf_file', 'HF dataset file path'), ('hf_tar', 'HF tar/zip member'), ('inst_file', 'per-clip page with file endpoint'),
          ('web_file', 'direct file URL'), ('youtube', 'YouTube id + start/end'), ('page', 'landing page / release only'),
          ('none', 'none')]
    tot = sum(r[f'n_{k}'] for k, _ in ks)
    parts = [f'{lab} {100 * r[f"n_{k}"] / tot:.0f}%' for k, lab in ks if r[f'n_{k}'] / max(tot, 1) >= 0.05]
    return ', '.join(parts)


def main():
    plan = json.loads((T / 'plan.json').read_text())
    lv = json.loads((SP / 'liveness.json').read_text())
    srcs = pd.read_csv(T / 'sources_audit.csv')
    lics = pd.read_csv(T / 'licences_audit.csv')
    card = pd.read_csv(SP / 'card/sources.csv')
    pat = re.compile(r'non-?commercial|academic|research (?:use )?only|redistribut|terms of use|scientific', re.I)

    # ---- sources table
    srcs['url_kind'] = srcs.apply(kind_label, axis=1)
    srcs['source'] = srcs.source.replace({'': '(no links row: hosted, unmatched)'})
    s = srcs.copy()
    s['rows_pct'] = 100 * s.rows / s.rows.sum()
    top = s.head(40)[['source', 'rows', 'rows_pct', 'cells', 'cells_only', 'cells_no_clip', 'url_kind']]
    (T / 'sources_table.md').write_text(md(top.rename(columns={'rows_pct': 'rows %', 'cells': 'cells present',
                                                                  'cells_only': 'cells where only source',
                                                                  'cells_no_clip': 'present in cells w/o clip',
                                                                  'url_kind': 'URL kind (share of rows)'})))
    l = lics.head(30).copy()
    (T / 'licences_table.md').write_text(md(l.rename(columns={'cells': 'cells present', 'cells_only': 'cells where only licence'})))

    # ---- terms per source (sources with >= 10k rows on the map, plus every flagged one)
    card['flag'] = card.attribution.fillna('').map(lambda x: '; '.join(sorted(set(m.group(0).lower() for m in pat.finditer(x)))))
    lic_flag = card.license_spdx.fillna('').str.contains('NC|academic|research|BVD|Tampere|see-source', regex=True)
    on_map = dict(zip(srcs.source, srcs.rows))
    card['rows_on_map'] = card.dataset.map(on_map).fillna(0).astype(int)
    keep = card[(card.rows_on_map >= 10000) | (card.flag != '')].sort_values('rows_on_map', ascending=False)
    lines = []
    for _, r in keep.iterrows():
        note = []
        if r.flag:
            note.append('FLAG: ' + r.flag)
        if 'see-source' in str(r.license_spdx):
            note.append("media under the owner's own terms")
        lines.append(f'- **{r.dataset}** ({r.rows_on_map:,} rows): `{r.license_spdx}`' + (f' — {"; ".join(note)}' if note else ''))
    (T / 'terms_lines.md').write_text('\n'.join(lines))

    # ---- liveness
    rows = []
    for k, v in sorted(lv['labels'].items()):
        rows.append({'class / stratum': k, 'n': v['n'], 'alive': v['alive'], 'rate': f"{100*v['p']:.0f}%",
                     '95% interval': f"{100*v['lo95']:.0f}-{100*v['hi95']:.0f}%",
                     'statuses': ', '.join(f'{a}: {b}' for a, b in v['statuses'].items())})
    (T / 'liveness_table.md').write_text(md(pd.DataFrame(rows)))

    # ---- stage table
    st = pd.DataFrame(plan['stages'])
    st2 = pd.DataFrame({
        'stage': st.stage, 'cells with candidates': st.cells_with_candidates,
        'expected requests (with retries)': st.expected_attempts.round(0).astype(int),
        'distinct hosts': st.distinct_hosts, 'expected new cells': st.expected_new_cells.round(0).astype(int),
        'cum. cells with clip': st.cum_expected_cells_with_clip.round(0).astype(int),
        'cum. %': st.cum_pct.map(lambda x: f'{x:.1f}%'),
        'low-high %': [f'{a:.1f}-{b:.1f}%' for a, b in zip(st.cum_low_pct, st.cum_high_pct)]})
    (T / 'stages_table.md').write_text(md(st2))

    # ---- districts
    d = plan['districts']
    rows = [{'state': 'today (79,831 packed cells)', **d['now']}]
    for a in d['after_stage']:
        rows.append({'state': 'after ' + a['stage'], **{k: a[k] for k in ('>=1', '>=3', '>=5', '>=10')}})
    (T / 'districts_table.md').write_text(md(pd.DataFrame(rows)))
    q = plan['quilts']
    rows = []
    for K, v in q.items():
        rows.append({'K': K, 'free clips used': v['clips_free'], 'clips to fetch': v['clips_to_fetch'],
                     **{f'from {t}': n for t, n in v['by_tier'].items()},
                     'expected requests': round(v['expected_attempts']),
                     'complete free': v['districts_complete_free'],
                     'complete without YouTube': v['districts_complete_without_youtube'],
                     'completable at all': v['districts_completable_at_all'],
                     'short of K': v['districts_short_of_K']})
    (T / 'quilts_table.md').write_text(md(pd.DataFrame(rows)))

    # ---- per-cell vs district comparison
    cov = json.loads((T / 'coverage_scenarios.json').read_text())
    ye = json.loads((T / 'youtube_expected.json').read_text())
    stg = {r['stage'][:2]: r for r in plan['stages']}
    hf_req = stg['S1']['expected_attempts'] + stg['S2']['expected_attempts']
    inst_req = stg['S3']['expected_attempts']
    web_req = stg['S4']['expected_attempts']
    qp = plan['quilt_tier_p']
    comp = [{
        'plan': 'per cell, all stages', 'clips wanted': plan['cells_without_clip'],
        'HF requests': round(hf_req), 'institutional requests': round(inst_req), 'web-file requests (hosts)': f"{round(web_req):,} ({stg['S4']['distinct_hosts']:,})",
        'YouTube videos (shared / unshared)': f"{round(ye['expected_distinct_videos_shared_order']):,} / {round(ye['expected_distinct_videos_score_order']):,}",
        'expected coverage': f"{cov['first_per_stage']['pct']['p_success']:.1f}-{cov['all5']['pct']['p_success']:.1f}% of cells (low {cov['first_per_stage']['pct']['p_low']:.1f}%)"},
        {'plan': 'per cell, no YouTube (S1-S4)', 'clips wanted': plan['cells_without_clip'],
         'HF requests': round(hf_req), 'institutional requests': round(inst_req), 'web-file requests (hosts)': f"{round(web_req):,} ({stg['S4']['distinct_hosts']:,})",
         'YouTube videos (shared / unshared)': '0',
         'expected coverage': f"{stg['S4']['cum_pct']:.1f}% of cells ({stg['S4']['cum_low_pct']:.1f}-{stg['S4']['cum_high_pct']:.1f}%)"}]
    for K, v in plan['quilts'].items():
        bt = v['by_tier']
        hf_k = bt['hosted_nc'] / qp['hosted_nc'][0] + bt['hosted_os_extra'] / qp['hosted_os_extra'][0] + bt['hf'] / max(qp['hf'][0], 1e-6)
        comp.append({'plan': f'district quilt K={K}', 'clips wanted': v['clips_to_fetch'],
                     'HF requests': round(hf_k), 'institutional requests': round(bt['inst_file'] / qp['inst_file'][0]),
                     'web-file requests (hosts)': f"{round(bt['web_file'] / qp['web_file'][0]):,}",
                     'YouTube videos (shared / unshared)': f"{v['youtube_distinct_videos_shared_within_district']:,} / {v['youtube_distinct_videos_first_choice']:,}",
                     'expected coverage': f"{v['districts_expected_complete_with_rot']:,} of {plan['districts']['n']:,} districts complete ({v['districts_complete_without_youtube']:,} without YouTube)"})
    (T / 'compare_table.md').write_text(md(pd.DataFrame(comp)))

    # ---- summary.json
    yt = plan['youtube']
    last = plan['stages'][-1]
    summary = {
        'cells': C, 'cells_with_clip_today': plan['cells_with_clip'], 'cells_without_clip': plan['cells_without_clip'],
        'coverable_by_tier_cells_first_available': plan['coverable_by_tier'],
        'uncovered_cells_with_no_fetchable_row': plan['uncovered_no_fetchable_row'],
        'youtube_only_cells': plan['youtube_only_cells'],
        'stages': [{k: r[k] for k in ('stage', 'cells_with_candidates', 'first_choice_requests', 'expected_attempts', 'distinct_hosts',
                                      'expected_new_cells', 'cum_expected_cells_with_clip', 'cum_pct', 'cum_low_pct', 'cum_high_pct')}
                   for r in plan['stages']],
        'expected_final_coverage': {
            'all_candidates_tried_pct': cov['all5']['pct'], 'first_candidate_per_stage_only_pct': cov['first_per_stage']['pct'],
            'range_pct': [cov['first_per_stage']['pct']['p_low'], cov['all5']['pct']['p_high']],
            'note': 'all5 assumes independent failures across a cell\'s 5 candidates and that an oEmbed-visible video downloads; '
                    'first_per_stage tries one candidate per stage. YouTube download success given oEmbed 200 is not measured.'},
        'youtube_expected': ye,
        'distinct_hosts_whole_plan': plan['distinct_hosts_whole_plan'],
        'youtube': {**yt, 'shared_all_reaching': plan.get('youtube_shared_all_reaching')},
        'liveness': {'requests_sent': lv['requests_sent'], 'per_stratum': lv['labels'], 'per_class': lv['classes'],
                     'note': 'small-sample estimates (n per stratum 5-90); Wilson 95% intervals'},
        'medoid_pool': plan['medoid_pool'],
        'districts': {**plan['districts'], 'quilts': plan['quilts'], 'spread': plan['district_spread'],
                      'medoid_pool': plan['district_medoid_pool']},
    }
    (SP / 'summary.json').write_text(json.dumps(summary, indent=1, default=float))
    print('ok')


if __name__ == '__main__':
    main()
