#!/usr/bin/env python3
"""1200x600 cover image for the Kaggle dataset, drawn from the largest results/<label>/<label>_bins_15min.csv."""
import argparse, glob, os, re, sys
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt, numpy as np, pandas as pd, json

ap = argparse.ArgumentParser()
ap.add_argument('--results', required=True); ap.add_argument('--out', required=True)
a = ap.parse_args()
labs = sorted(glob.glob(os.path.join(a.results, '*', '*_bins_15min.csv')),
              key=lambda p: int(re.search(r'top(\d+)k', p).group(1)) if re.search(r'top(\d+)k', p) else 0)
p = labs[-1]; label = os.path.basename(p).split('_')[0]
b = pd.read_csv(p); s = json.load(open(p.replace('_bins_15min.csv', '_summary.json')))
x = b.bin_start_s / 60
fig = plt.figure(figsize=(12, 6), dpi=100, facecolor='#101820')
ax = fig.add_axes([0.07, 0.14, 0.89, 0.46], facecolor='#101820')
ax.bar(x, b.mean_wpm, width=10 / 60 * 0.85, align='edge', color='#e62b1e', yerr=b.std_wpm, ecolor='#ffffff55',
       error_kw=dict(elinewidth=0.7, capsize=0.8))
ax.set_xlim(0, 15); ax.set_ylim(0, 260)
ax.set_xticks(range(0, 16, 3)); ax.tick_params(colors='#cccccc', labelsize=11)
for sp in ('top', 'right'): ax.spines[sp].set_visible(False)
for sp in ('left', 'bottom'): ax.spines[sp].set_color('#666666')
ax.set_xlabel('minutes into the talk (each bar = 10 s)', color='#cccccc', fontsize=11)
ax.set_ylabel('words per minute', color='#cccccc', fontsize=11)
ax.grid(axis='y', alpha=0.15)
fig.text(0.07, 0.86, 'How fast do TEDx speakers talk?', color='white', fontsize=34, weight='bold')
fig.text(0.07, 0.775, f"Speaking pace in 10-second bins - {s['talks_used']:,} most-viewed English TEDx talks (uploaded before 2025)",
         color='#dddddd', fontsize=15)
fig.text(0.07, 0.70, f"Mean {s['mean_of_per_talk_mean_wpm_first15min']:.0f} WPM  |  SD between talks ~45 WPM per bin  |  derived data, CC BY 4.0",
         color='#e62b1e', fontsize=15, weight='bold')
fig.savefig(a.out); print('wrote', a.out)
