"""Stage 7: render audit.md and plan.md from the templates next to this script and the tables in sample_plan/."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
SP = Path('/data2/hunt-lab/hexmap/build/audioxl365m/sample_plan')
T = SP / 'tables'
NAMES = ['none', 'hosted_nc', 'hosted_os', 'hf_file', 'hf_tar', 'inst_file', 'web_file', 'youtube', 'page']


def f(x):
    return f'{x:,.0f}' if isinstance(x, (int, float, np.integer, np.floating)) else str(x)


def main():
    plan = json.loads((T / 'plan.json').read_text())
    ye = json.loads((T / 'youtube_expected.json').read_text())
    cov = json.loads((T / 'coverage_scenarios.json').read_text())
    frag = {p.stem: p.read_text() for p in T.glob('*.md')}
    C = plan['cells']

    cc = np.load(T / 'cell_class.i64.npy')
    has = np.load(T / 'has_clip.npy')
    pres = cc > 0
    n = pres.sum(1)
    class_rows = []
    for k, nm in enumerate(NAMES):
        class_rows.append(f'| {nm} | {f(cc[:, k].sum())} | {f(pres[:, k].sum())} | {f((pres[:, k] & (n == 1)).sum())} | '
                          f'{f((pres[:, k] & ~has).sum())} | {f((pres[:, k] & (n == 1) & ~has).sum())} |')
    unc = plan['cells_without_clip']
    tier_rows = []
    for t in plan['coverable_by_tier']:
        name = t['stage'].split(' ', 1)[1].replace(' pilot (3,000 cells)', '')
        tier_rows.append(f"| {name} | {f(t['cells_first_coverable_here'])} | {f(t['cumulative'])} | {100 * t['cumulative'] / unc:.1f} % |")
    tier_rows.append(f"| nothing fetchable | {f(plan['uncovered_no_fetchable_row'])} | {f(unc)} | 100.0 % |")
    mp = plan['medoid_pool']
    medoid_rows = [
        f"| empty cells with a fetchable non-YouTube row | {f(mp['uncovered_cells_with_nonyt_rows'])} |",
        f"| ... of which no medoid is a fetchable non-YouTube row | {f(mp['of_which_no_nonyt_medoid'])} ({100 * mp['of_which_no_nonyt_medoid'] / mp['uncovered_cells_with_nonyt_rows']:.0f} %) |",
        f"| empty cells whose medoids are all YouTube | {f(mp['uncovered_cells_all10_medoids_youtube'])} |",
        f"| mean YouTube share of medoids / of all rows (empty cells) | {100 * mp['mean_youtube_share_of_medoids_uncovered']:.1f} % / {100 * mp['mean_youtube_share_of_rows_uncovered']:.1f} % |",
    ]
    dn = plan['districts']['now']
    d_now = ' | '.join(f(dn[k]) for k in ('>=1', '>=3', '>=5', '>=10'))

    audit = (HERE / 'audit.md.tmpl').read_text()
    for k, v in {'class_rows': '\n'.join(class_rows), 'tier_rows': '\n'.join(tier_rows), 'sources_table': frag['sources_table'],
                 'licences_table': frag['licences_table'], 'terms_lines': frag['terms_lines'], 'medoid_rows': '\n'.join(medoid_rows),
                 'd_now': d_now}.items():
        audit = audit.replace('{{' + k + '}}', v)
    (SP / 'audit.md').write_text(audit)

    # plan.md
    h = pd.read_csv(T / 'requests_per_host.csv', index_col=0)
    stage_cols = [c for c in h.columns if c != 'total']
    host_rows = []
    for host, r in h.sort_values('total', ascending=False).head(16).iterrows():
        st = ', '.join(c.split(' ')[0] for c in stage_cols if r[c] > 0.5)
        host_rows.append(f'| {host} | {f(r.total)} | {st} |')
    yt = plan['youtube']
    sa = plan['youtube_shared_all_reaching']
    yt_rows = [
        f"| YouTube rows (all sources) / distinct videos / clips per video | {f(yt['youtube_rows_all_sources'])} / {f(yt['distinct_videos_all_rows'])} / {yt['clips_per_video_mean']:.1f} |",
        f"| empty cells that only YouTube can serve | {f(yt['youtube_only_cells'])} ({100 * yt['youtube_only_cells'] / unc:.1f} % of empty) |",
        f"| ... distinct videos, each cell's best row / shared plan | {f(yt['first_choice_distinct_videos_youtube_only_cells'])} / {f(yt['shared_plan_distinct_videos_youtube_only_cells'])} |",
        f"| all cells with a YouTube list: cells / videos best-row / shared | {f(sa['cells'])} / {f(sa['first_choice_distinct_videos'])} / {f(sa['shared_distinct_videos'])} |",
        f"| expected cells still empty when YouTube starts | {f(ye['expected_cells_reaching_youtube'])} |",
        f"| expected distinct videos, best-row / shared | {f(ye['expected_distinct_videos_score_order'])} / {f(ye['expected_distinct_videos_shared_order'])} |",
        f"| videos serving ≥2 cells / cells on them / max cells on one video | {f(ye['videos_serving_2plus_cells'])} / {f(ye['cells_on_shared_videos'])} / {f(ye['max_cells_one_video'])} |",
        f"| expected YouTube cell attempts (with retries) | {f(yt['expected_youtube_attempts'])} |",
    ]
    order_rows = []
    for i, s in enumerate(plan['stages']):
        order_rows.append(f"| {i + 1} | {s['stage']} | {f(s['expected_new_cells'])} | {f(s['cum_expected_cells_with_clip'])} | "
                          f"{s['cum_pct']:.1f} % ({s['cum_low_pct']:.1f}–{s['cum_high_pct']:.1f}) |")
    a5 = cov['all5']; fp = cov['first_per_stage']
    cov_all5 = f"{f(a5['p_success'])} cells, {a5['pct']['p_success']:.1f} % (range {a5['pct']['p_low']:.1f}–{a5['pct']['p_high']:.1f} %)"
    cov_first = f"{f(fp['p_success'])} cells, {fp['pct']['p_success']:.1f} % (range {fp['pct']['p_low']:.1f}–{fp['pct']['p_high']:.1f} %)"
    pl = (HERE / 'plan.md.tmpl').read_text()
    for k, v in {'liveness_table': frag['liveness_table'], 'stages_table': frag['stages_table'], 'host_rows': '\n'.join(host_rows),
                 'yt_rows': '\n'.join(yt_rows), 'order_rows': '\n'.join(order_rows), 'districts_table': frag['districts_table'],
                 'quilts_table': frag['quilts_table'], 'compare_table': frag['compare_table'], 'cov_all5': cov_all5,
                 'cov_first': cov_first}.items():
        pl = pl.replace('{{' + k + '}}', v)
    (SP / 'plan.md').write_text(pl)
    left = [x for x in ('{{',) if x in audit + pl]
    print('rendered', 'unfilled placeholders' if left else 'ok')


if __name__ == '__main__':
    main()
