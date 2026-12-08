#!/usr/bin/env python3
"""Build the Kaggle dataset package (dataset-metadata.json, cover image, copied files) from the results/<label>/ folders,
and (optionally) docs/DATA_DICTIONARY.md.  Single source of truth for column descriptions: export_derived.py.

    python kaggle/make_metadata.py --results results --out ../kaggle_dataset            # Kaggle package
    python kaggle/make_metadata.py --results results --dictionary docs/DATA_DICTIONARY.md
"""
import argparse, glob, json, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import export_derived as ex

OWNER, SLUG = 'artafather', 'tedx-talks-speaking-pace'
GITHUB = 'https://github.com/artafather/tedx-speaking-pace'
NB_URL = 'https://www.kaggle.com/code/artafather/tedx-speaking-pace-bar-plot'
TITLE = 'TEDx Talks Speaking Pace (WPM per 10 s)'
SUBTITLE = 'Words per minute in 10-second bins across the most-viewed TEDx talks'
KEYWORDS = ['linguistics', 'education', 'text', 'audio', 'video']  # Kaggle allows at most 5 tags
SOURCES = ('YouTube "TEDx Talks" channel (https://www.youtube.com/@TEDx): video metadata (title, exact view count, upload date, duration) '
           'and the English caption tracks (manual captions, or YouTube automatic speech recognition) fetched with yt-dlp in December 2026. '
           'Only derived numbers are published; the caption text itself is not redistributed. Code: ' + GITHUB + '. ' +
           'Collection methodology: the channel Popular listing is paged through YouTube InnerTube; each candidate video is fetched in parallel with yt-dlp '
           '(metadata + json3 caption tracks) with retries; words are counted per 10-second bin (see the repository README for the exact method and commands).')

def labels_in(results):
    labs = sorted((d for d in os.listdir(results) if os.path.isdir(os.path.join(results, d))),
                  key=lambda d: int(''.join(c for c in d if c.isdigit()) or 0) * (1000 if d.endswith('k') else 1))
    return labs

def fields(cols, types=None):
    return [{'name': n, 'description': d} for n, d in cols]  # types are auto-detected by Kaggle

def types_for(kind):
    num = {'views_rank': 'integer', 'listing_rank': 'integer', 'views': 'integer', 'duration_s': 'integer', 'words': 'integer',
           'words_manual': 'integer', 'words_auto': 'integer', 'en_ratio': 'number', 'speech_start_s': 'number', 'speech_end_s': 'number',
           'wpm_whole': 'number', 'wpm_speech_span': 'number', 'mean_wpm_first15min': 'number', 'mean_wpm_covered': 'number',
           'wpm_whole_manual': 'number', 'wpm_whole_auto': 'number', 'upload_date': 'date',
           'bin_start_s': 'integer', 'bin_end_s': 'integer', 'n_talks': 'integer', 'mean_wpm': 'number', 'std_wpm': 'number',
           'sem_wpm': 'number', 'ci95_low': 'number', 'ci95_high': 'number'}
    if kind == 'matrix':
        return {f'wpm_{b * 10}s': 'number' for b in range(180)}
    return num

def resources_for(label, summary, nb=180):
    n = summary['talks_used']
    R = []
    R.append((f'{label}_talks.csv', f'One row per talk included in the {label} analysis ({n:,} talks, ranked by exact view count): metadata, caption type, word counts, speech start/end and per-talk mean WPM.', ex.TALK_COLS, types_for('t')))
    R.append((f'{label}_wpm_matrix.csv', f'Talk x time matrix: words per minute of every talk in every 10-second bin of its first {nb * 10 // 60} minutes ({n:,} rows x {nb} bin columns). Row order = {label}_talks.csv. Empty cell = the video is shorter than the end of that bin (the talk does not contribute to that bin).', ex.matrix_cols(nb), types_for('matrix') | {'video_id': 'string'}))
    R.append((f'{label}_bins_15min.csv', f'Mean and sample standard deviation of WPM across talks for each 10-second bin of the first 15 minutes (90 rows). This is the table behind the main bar plot.', ex.BIN_COLS, types_for('b')))
    R.append((f'{label}_bins_30min.csv', f'Same statistics for the first 30 minutes (180 rows). Bins after about 18-20 minutes rest on few talks (see n_talks).', ex.BIN_COLS, types_for('b')))
    R.append((f'{label}_scanned_candidates.csv', 'Every candidate video looked at while selecting the talks, with its outcome (ok / excluded_* / no_en_subs / ...). Use it to audit the selection or to count exclusions.', ex.SCANNED_COLS, types_for('s')))
    R.append((f'{label}_summary.json', 'Run-level summary: counts per status, caption-type split, headline mean/SD/median of per-talk WPM, comparison of manual vs automatic captions on talks that have both.', None, None))
    for win in (15, 30):
        R.append((f'{label}_pace_{win}min_sd.png', f'Bar plot of mean WPM per 10-second bin, first {win} minutes, error bars = +/-1 SD across talks; grey bars have fewer than 30 talks; blue line = number of talks per bin.', None, None))
        R.append((f'{label}_pace_{win}min_ci95.png', f'Same plot for the first {win} minutes with 95% confidence interval of the mean as error bars.', None, None))
    return R

def fmt(x, d=1):
    return f'{x:.{d}f}'

def description(summaries):
    labs = list(summaries)
    big = labs[-1]
    s = summaries[big]
    lines = []
    a = lines.append
    a('# TEDx Talks Speaking Pace')
    a('')
    a('How fast do TEDx speakers talk, and how does their pace change during a talk? '
      'This dataset gives the **mean and standard deviation of speaking pace (words per minute) in every 10-second window** of the most-viewed English-language talks on the official **TEDx Talks** YouTube channel, together with the per-talk numbers behind it, so you can recompute, re-slice or plot everything yourself.')
    a('')
    a('## Headline result')
    a('')
    for l in labs:
        z = summaries[l]
        a(f"- **{l}** ({z['talks_used']:,} talks; {z['manual_subs']:,} with human captions, {z['auto_subs']:,} with YouTube auto-captions): "
          f"mean of per-talk pace over the first 15 min = **{fmt(z['mean_of_per_talk_mean_wpm_first15min'])} WPM** "
          f"(SD across talks {fmt(z['sd_of_per_talk_mean_wpm_first15min'])}, median {fmt(z['median_per_talk_wpm_first15min'])}).")
    a('- Pace is low in the first 10 s (intro, applause, music), ramps up within ~30 s, then stays flat at roughly **145-154 WPM** with an SD of about 45 WPM between talks in every 10-second bin.')
    a('')
    a('## Files')
    a('')
    a('Files are prefixed with the run label (`top1k` = 1,000 most-viewed talks, `top10k` = 10,000 most-viewed talks when present).')
    a('')
    a('| file | content |')
    a('|---|---|')
    a('| `<label>_talks.csv` | one row per talk: id, URL, title, views, upload date, duration, caption type, word counts, speech start/end, per-talk WPM |')
    a('| `<label>_wpm_matrix.csv` | talk x 10-second-bin matrix of WPM (`wpm_0s` ... `wpm_1790s`), rows keyed by `video_id` |')
    a('| `<label>_bins_15min.csv`, `<label>_bins_30min.csv` | per-bin N, mean, SD, SEM and 95% CI of WPM across talks |')
    a('| `<label>_scanned_candidates.csv` | every candidate video examined and why it was kept or excluded |')
    a('| `<label>_summary.json` | counts and headline statistics of the run |')
    a('| `<label>_pace_*.png` | the bar plots (mean +/- SD or 95% CI), 15 and 30 minutes |')
    a('')
    a('Every column of every CSV is described in the file schema on the *Data* tab; the same dictionary is in the GitHub repo (`docs/DATA_DICTIONARY.md`).')
    a('')
    a('## Method')
    a('')
    a('1. **Selection.** Talks come from the YouTube channel *TEDx Talks* (@TEDx), sorted by popularity, restricted to videos **uploaded before 2025-01-01**. Candidates are scanned in popularity order until N usable talks are found *and* no unscanned video could outrank the N-th by exact view count (the channel listing shows rounded counts); the final ranking uses the **exact view count** from each video page.')
    a('2. **English only.** Videos whose spoken language is not English (detected from the YouTube "<lang>-orig" automatic-caption marker; many TEDx talks are in Spanish, Turkish, Portuguese, ... with translated English subtitles) are excluded, as are videos without usable English captions (no track, empty / music-only track, or an unreadable one) and age-restricted videos that cannot be fetched.')
    a('3. **Captions.** Human-made English captions are preferred; otherwise the original-language English automatic speech recognition (ASR) track with word-level timestamps. Non-speech markers (`[Music]`, `(Applause)`, lyrics between music notes, translator credit lines) are removed before counting words.')
    a('4. **Binning.** Time is cut into 10-second bins from 0 s. For automatic captions every word is counted in the bin of its own timestamp; for manual captions the words of a caption cue are spread uniformly over the cue duration (conserving the word count). **WPM = words in the bin x 6.**')
    a('5. **Coverage rule.** A talk contributes to a bin only if the video lasts at least until the end of that bin, so short talks do not drag later bins towards zero. `n_talks` is the number of contributors.')
    a('6. **Statistics.** For every bin: mean, sample standard deviation (ddof = 1), standard error and normal 95% CI **across talks**. The 30-minute plots grey out bins with fewer than 30 talks.')
    a('')
    a('The pipeline was audited (15 issues fixed, see `AUDIT_ISSUES_AND_FIXES.md` in the repo), has unit tests, and the bin statistics were re-derived with an independent implementation (max difference in a bin mean 0.036 WPM; N and SD identical).')
    a('')
    a('## Provenance and collection')
    a('')
    a('- Source: public metadata and caption tracks of videos on the YouTube channel @TEDx, fetched in **December 2026** with `yt-dlp` (code in the GitHub repo, exact reproduction commands in its README).')
    a('- Candidates examined for the top-1k run: ' + f"{summaries[labs[0]]['scanned_candidates']:,}" + ' (status counts are in `<label>_scanned_candidates.csv` and the summary JSON).')
    a('- View counts and the ranking are as of the fetch date and will drift; the cutoff date makes the talk population stable.')
    a('')
    a('## Caveats (read before drawing conclusions)')
    a('')
    a('- **Words, not syllables.** WPM depends on language and on how captions segment words; it is a transcript-based estimate, not an acoustic speech-rate measurement.')
    a('- **Two caption sources.** Human captions often omit fillers and repetitions (lower WPM); ASR includes them. In the 1k run auto-captioned talks average a few WPM higher than manually captioned ones, partly a real effect, partly transcription style, partly different talk populations. Manual captions are spread uniformly within a cue, so timing *inside* a cue is approximate; automatic captions have word-level timing.')
    a('- **Non-speech videos can slip in.** Music or performance talks (e.g. beatboxing) are kept if they have caption text; their WPM is not speech pace. Per-talk values below 60 WPM are rare (about 1%).')
    a('- **Language detection** relies on YouTube metadata; roughly 1-2% of talks may be mislabelled in either direction.')
    a('- **Late bins are noisy.** Few TEDx talks exceed 18 minutes, so bins past that rest on few talks (see `n_talks`; plots grey out N < 30). Talks shorter than a bin are left out of that bin by design.')
    a('- **Survivorship.** Most-viewed talks are not a random sample of all TEDx talks.')
    a('- **Selection among ties:** counts near the cut-off are exact at fetch time but videos gain views, so re-running later may swap neighbours at the boundary.')
    a('')
    a('## Copyright / what is *not* here')
    a('')
    a('The caption text (transcripts) of the videos is owned by the speakers / TED / YouTube and is **not included**. Only derived numeric data and public metadata (video ID, URL, title, views, date, duration) are published. To regenerate the underlying captions run the open-source pipeline yourself.')
    a('')
    a('## Related')
    a('')
    a(f'- Code, tests, audit and reproduction commands: {GITHUB}')
    a(f'- Public starter notebook that reproduces the mean +/- SD bar plots (15 and 30 minutes): {NB_URL}')
    a('')
    a('## License')
    a('')
    a('Derived data: **CC BY 4.0** - please credit "Arash Ashrafnejad, TEDx Talks Speaking Pace (Kaggle)". Code in the GitHub repository is MIT licensed.')
    a('')
    a('## Citation')
    a('')
    a('Ashrafnejad, A. (2026). *TEDx Talks Speaking Pace (WPM per 10 s)* [Data set]. Kaggle. https://www.kaggle.com/datasets/artafather/tedx-talks-speaking-pace')
    text = '\n'.join(lines) + '\n'
    return text.replace('<label>', '{label}').replace('<lang>-orig', 'xx-orig')  # '<' truncates the description on Kaggle

def dictionary_md(summaries):
    out = ['# Data dictionary', '',
           'All files are derived data (no caption text). `<label>` is `top1k`, `top10k`, ... (the run). Generated from `export_derived.py` by `kaggle/make_metadata.py`.', '']
    def table(cols):
        out.append('| column | description |'); out.append('|---|---|')
        for n, d in cols:
            out.append(f'| `{n}` | {d} |')
        out.append('')
    out.append('## `<label>_talks.csv`'); out.append(''); table(ex.TALK_COLS)
    out.append('## `<label>_scanned_candidates.csv`'); out.append(''); table(ex.SCANNED_COLS)
    out.append('## `<label>_bins_15min.csv` / `<label>_bins_30min.csv`'); out.append(''); table(ex.BIN_COLS)
    out.append('## `<label>_wpm_matrix.csv`'); out.append('')
    out.append('Column `video_id` plus 180 columns `wpm_0s`, `wpm_10s`, ..., `wpm_1790s`: words per minute in the 10-second bin starting at that second (WPM = 6 x words in the bin). '
               'Empty when the video ends before the bin ends. Row order equals `<label>_talks.csv`.')
    out.append('')
    out.append('## `<label>_summary.json`'); out.append('')
    out.append('Counts per status (`status_counts`), caption split (`manual_subs`, `auto_subs`), `mean_of_per_talk_mean_wpm_first15min`, `sd_of_per_talk_mean_wpm_first15min`, `median_per_talk_wpm_first15min`, '
               '`pooled_mean_wpm_first15min` (mean over all talk-bin cells), `talks_with_both_tracks` and the manual-vs-auto comparison on those talks, `fetch_stats`.')
    out.append('')
    return '\n'.join(out)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--results', default=os.path.join(os.path.dirname(HERE), 'results'))
    ap.add_argument('--out')
    ap.add_argument('--dictionary')
    ap.add_argument('--freq', default='never')  # one-off snapshot; a 10k update is published as a new version
    ap.add_argument('--keywords', default=','.join(KEYWORDS))
    a = ap.parse_args()
    labs = labels_in(a.results)
    summaries = {l: json.load(open(os.path.join(a.results, l, f'{l}_summary.json'))) for l in labs}
    if a.dictionary:
        open(a.dictionary, 'w').write(dictionary_md(summaries))
        print('wrote', a.dictionary)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        res = []
        for l in labs:
            for name, desc, cols, types in resources_for(l, summaries[l]):
                shutil.copy(os.path.join(a.results, l, name), os.path.join(a.out, name))
                r = {'path': name, 'description': desc}
                if cols:
                    r['schema'] = {'fields': fields(cols, types)}
                res.append(r)
        # newest run first in the file list
        meta = {'title': TITLE, 'id': f'{OWNER}/{SLUG}', 'subtitle': SUBTITLE,
                'description': description(summaries),
                'licenses': [{'name': 'Attribution 4.0 International (CC BY 4.0)'}],
                'keywords': [k for k in a.keywords.split(',') if k],
                'expectedUpdateFrequency': a.freq,
                'userSpecifiedSources': SOURCES,
                'image': 'dataset-cover-image.png',
                'resources': res}
        json.dump(meta, open(os.path.join(a.out, 'dataset-metadata.json'), 'w'), indent=1, ensure_ascii=False)
        print('wrote', os.path.join(a.out, 'dataset-metadata.json'), len(res), 'resources')

if __name__ == '__main__':
    main()
