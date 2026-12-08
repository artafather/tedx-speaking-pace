#!/usr/bin/env python3
"""Write the public Kaggle starter notebook (kernel) that reproduces the mean +/- SD bar plots from the dataset.
    python kaggle/make_notebook.py --out ../kernel
"""
import argparse, json, os
import nbformat as nbf

DATASET = 'artafather/tedx-talks-speaking-pace'
GITHUB = 'https://github.com/artafather/tedx-speaking-pace'
cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s))
code = lambda s: cells.append(nbf.v4.new_code_cell(s))

md(f"""# TEDx speaking pace: mean ± SD of words per minute in every 10 s

This notebook uses the dataset [TEDx Talks Speaking Pace](https://www.kaggle.com/datasets/{DATASET}) (derived data, no transcripts)
and reproduces the **mean ± standard deviation bar plot of speaking pace per 10-second bin**, for the first **15** and **30** minutes
of the most-viewed English-language TEDx talks (uploaded before 2025). Code and method: {GITHUB}.

1. locate and load the bin statistics,
2. plot mean ± SD per bin (15 and 30 min),
3. re-compute the same statistics from the per-talk matrix to prove that they agree,
4. look at the per-talk distribution and at manual vs automatic captions.""")

code('''import glob, json, os, re
import numpy as np, pandas as pd
import matplotlib.pyplot as plt

# find the dataset on Kaggle (or in a local checkout: results/<label>/)
roots = ['/kaggle/input', 'results', '../results']
files = [f for r in roots for f in glob.glob(os.path.join(r, '**', 'top*_bins_15min.csv'), recursive=True)]
assert files, 'dataset not found - attach artafather/tedx-talks-speaking-pace to the notebook'
def k(f): return int(re.search(r'top(\\d+)k', os.path.basename(f)).group(1))
bins_file = max(files, key=k)                      # use the largest run that is present
D, LABEL = os.path.dirname(bins_file), os.path.basename(bins_file).split('_')[0]
print('using', LABEL, 'from', D)
summary = json.load(open(os.path.join(D, f'{LABEL}_summary.json')))
talks = pd.read_csv(os.path.join(D, f'{LABEL}_talks.csv'))
print(f"{summary['talks_used']:,} talks: {summary['manual_subs']:,} with human captions, {summary['auto_subs']:,} with YouTube auto-captions")''')

code('''bins15 = pd.read_csv(os.path.join(D, f'{LABEL}_bins_15min.csv'))
bins30 = pd.read_csv(os.path.join(D, f'{LABEL}_bins_30min.csv'))
bins30.head()''')

md('## Mean ± SD bar plots\nEach bar is one 10-second bin; the error bar is ±1 sample SD **across talks**. Grey bars have fewer than 30 talks (the video is shorter than the bin for most talks).')

code('''def barplot(b, minutes, fname):
    x = b.bin_start_s.values / 60
    low = b.n_talks.values < 30
    fig, ax = plt.subplots(figsize=(18 if minutes <= 15 else 24, 6.5))
    ax.bar(x, b.mean_wpm, width=10 / 60 * 0.88, align='edge', color=np.where(low, '#bbbbbb', '#e62b1e'), alpha=0.9)
    ax.errorbar(x + 10 / 60 * 0.44, b.mean_wpm, yerr=b.std_wpm, fmt='none', ecolor='#333', elinewidth=0.7, capsize=1.2, alpha=0.7)
    ax.set_xlim(0, minutes); ax.set_xticks(np.arange(0, minutes + 0.01, 1 if minutes <= 15 else 2))
    ax.set_xlabel('minutes into the talk (each bar = one 10 s bin)'); ax.set_ylabel('speaking pace (words per minute)')
    ax.grid(axis='y', alpha=0.3)
    ax2 = ax.twinx(); ax2.step(np.append(x, minutes), np.append(b.n_talks, b.n_talks.iloc[-1]), where='post', color='#1f77b4', alpha=0.5)
    ax2.set_ylabel('talks contributing to the bin', color='#1f77b4')
    ax.set_title(f'Mean ± SD of speaking pace per 10 s, first {minutes} min - {summary["talks_used"]:,} most-viewed English TEDx talks (before 2025); grey: N < 30')
    fig.tight_layout(); fig.savefig(fname, dpi=110); plt.show()

barplot(bins15, 15, 'pace_15min_mean_sd.png')''')
code("barplot(bins30, 30, 'pace_30min_mean_sd.png')")

md('## Re-computing the bins from the per-talk matrix\n`*_wpm_matrix.csv` has one row per talk and one column per 10-second bin (empty = video shorter than the bin). Mean and sample SD over the non-empty cells must reproduce the published bin table.')

code('''M = pd.read_csv(os.path.join(D, f'{LABEL}_wpm_matrix.csv'))
assert (M.video_id.values == talks.video_id.values).all()
X = M.drop(columns='video_id').to_numpy(float)
n = (~np.isnan(X)).sum(0); mean = np.nanmean(X, 0); sd = np.nanstd(X, 0, ddof=1)
print('max |mean diff| =', round(float(np.abs(mean - bins30.mean_wpm.to_numpy()).max()), 4), ' max |SD diff| =', round(float(np.abs(sd - bins30.std_wpm.to_numpy()).max()), 4),
      ' N identical:', (n == bins30.n_talks.values).all())
assert np.allclose(mean, bins30.mean_wpm, atol=0.01) and np.allclose(sd, bins30.std_wpm, atol=0.01)''')

md('## Per-talk pace and caption type')
code('''per = talks.mean_wpm_first15min
print(f"per-talk mean over the first 15 min: mean {per.mean():.1f} WPM, SD {per.std():.1f}, median {per.median():.1f}")
print(talks.groupby('caption_type').mean_wpm_first15min.agg(['count', 'mean', 'std', 'median']).round(1))
fig, ax = plt.subplots(1, 2, figsize=(14, 4.5))
for kind, c in (('manual', '#1f77b4'), ('auto', '#e62b1e')):
    ax[0].hist(talks[talks.caption_type == kind].mean_wpm_first15min, bins=np.arange(20, 260, 5), alpha=0.6, label=kind + ' captions', color=c)
ax[0].set_xlabel('per-talk mean WPM (first 15 min)'); ax[0].set_ylabel('talks'); ax[0].legend()
for kind, c in (('manual', '#1f77b4'), ('auto', '#e62b1e')):
    idx = (talks.caption_type == kind).values
    ax[1].plot(np.arange(90) * 10 / 60, np.nanmean(X[idx][:, :90], 0), label=kind, color=c)
ax[1].set_xlabel('minutes into the talk'); ax[1].set_ylabel('mean WPM'); ax[1].legend(); ax[1].grid(alpha=0.3)
plt.tight_layout(); plt.savefig('pace_by_caption_type.png', dpi=110); plt.show()''')

md(f"""## Notes
* Pace is transcript-based (words per minute), not an acoustic measurement; human captions omit some fillers, ASR keeps them.
* Late bins (after ~18 min) rest on few talks, hence the grey bars.
* Full method, caveats and the data dictionary: {GITHUB} and the dataset description. Data: CC BY 4.0.""")

ap = argparse.ArgumentParser(); ap.add_argument('--out', required=True); a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
nb = nbf.v4.new_notebook(); nb.cells = cells
nb.metadata['kernelspec'] = {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'}
nbf.write(nb, os.path.join(a.out, 'tedx-speaking-pace-bar-plot.ipynb'))
json.dump({'id': 'artafather/tedx-speaking-pace-bar-plot', 'title': 'TEDx speaking pace bar plot',
           'code_file': 'tedx-speaking-pace-bar-plot.ipynb', 'language': 'python', 'kernel_type': 'notebook',
           'is_private': False, 'enable_gpu': False, 'enable_tpu': False, 'enable_internet': False,
           'dataset_sources': [DATASET], 'competition_sources': [], 'kernel_sources': [], 'model_sources': [],
           'keywords': ['linguistics', 'education']}, open(os.path.join(a.out, 'kernel-metadata.json'), 'w'), indent=1)
print('wrote notebook to', a.out)
