#!/usr/bin/env python3
"""Turn the raw outputs of tedx_pace.py into the clean, *derived-only* tables that are published
on GitHub (results/<label>/) and Kaggle.  No caption/subtitle text is ever read or written here.

Inputs  (written by tedx_pace.py --tag TAG in --src):
    talks{TAG}.csv  scanned{TAG}.csv  wpm_matrix{TAG}.npy  bins{TAG}.csv  bins{TAG}_30min.csv
    summary{TAG}.json  tedx_pace{TAG}[_30min][_ci95].png
Outputs (in --out, file names prefixed by LABEL = top1k / top10k / ...):
    {LABEL}_talks.csv  {LABEL}_wpm_matrix.csv  {LABEL}_bins_15min.csv  {LABEL}_bins_30min.csv
    {LABEL}_scanned_candidates.csv  {LABEL}_summary.json  {LABEL}_pace_{15,30}min_{sd,ci95}.png

Example:  python export_derived.py --src /path/to/run --tag _top10k --out results/top10k
"""
import argparse, csv, json, os, shutil, sys
import numpy as np
import pandas as pd

BIN_S = 10

TALK_COLS = [  # (output name, description)
    ('video_id', 'YouTube video ID (11 characters). Join key for all files.'),
    ('url', 'https://www.youtube.com/watch?v={video_id}'),
    ('views_rank', 'Rank by exact YouTube view count (1 = most viewed) among the talks included in this file.'),
    ('listing_rank', 'Position of the video in the @TEDx channel "Popular" listing (rounded view counts, so only approximately ordered); gaps = candidates that were excluded.'),
    ('title', 'Video title as shown on YouTube (metadata, includes speaker and TEDx event).'),
    ('views', 'Exact YouTube view count when the video page was fetched (December 2026).'),
    ('upload_date', 'Upload date (YYYY-MM-DD). All talks were uploaded before 2025-01-01.'),
    ('duration_s', 'Video duration in seconds.'),
    ('caption_type', '"manual" = human-made English captions; "auto" = YouTube automatic speech recognition (original-language English track).'),
    ('manual_track', 'YouTube language code of the manual English caption track if one exists (e.g. en, en-US), else empty.'),
    ('auto_track', 'YouTube code of the automatic English caption track if one exists (en-orig, or en), else empty.'),
    ('words', 'Number of spoken words in the caption track actually used (non-speech markers such as [Music], (Applause), lyrics between music notes and translator credits removed).'),
    ('words_manual', 'Word count of the manual English track, empty if the talk has none.'),
    ('words_auto', 'Word count of the automatic English track, empty if the talk has none.'),
    ('en_ratio', 'Share of words that are very common English function words (the, and, of, ...). Sanity check that the track is English; tracks below 0.15 are rejected.'),
    ('speech_start_s', 'Time in seconds of the first spoken word.'),
    ('speech_end_s', 'Time in seconds of the last spoken word (end of its caption cue for manual captions).'),
    ('wpm_whole', 'words divided by the whole video duration, in words per minute.'),
    ('wpm_speech_span', 'words divided by (speech_end_s - speech_start_s), in words per minute.'),
    ('mean_wpm_first15min', 'Mean WPM of the talk over its covered 10-second bins within the first 15 minutes (the per-talk value behind the headline mean).'),
    ('mean_wpm_covered', 'Mean WPM over all covered 10-second bins up to 30 minutes.'),
    ('wpm_whole_manual', 'wpm_whole computed from the manual track only (empty if no manual track).'),
    ('wpm_whole_auto', 'wpm_whole computed from the automatic track only (empty if no automatic track).'),
]
SCANNED_COLS = [
    ('video_id', 'YouTube video ID.'),
    ('url', 'https://www.youtube.com/watch?v={video_id}'),
    ('listing_rank', 'Position in the @TEDx "Popular" listing (1 = first).'),
    ('title', 'Video title.'),
    ('status', 'Outcome: ok (usable), excluded_non_english_audio (spoken language is not English even if English subtitles exist), excluded_after_cutoff (uploaded 2025-01-01 or later), no_en_subs (no English caption track), no_usable_en_subs (English track empty / music / too sparse), unavailable (age-restricted or private, could not be fetched).'),
    ('views', 'Exact view count (empty when unavailable).'),
    ('upload_date', 'Upload date YYYY-MM-DD (empty when unavailable).'),
    ('duration_s', 'Duration in seconds (empty when unavailable).'),
    ('audio_lang', 'Spoken language code taken from the YouTube "xx-orig" (xx = language code) automatic-caption marker (empty if unknown / English-only tracks).'),
    ('orig_tracks', 'List of original-language automatic caption track codes found on the video.'),
    ('manual_track', 'Manual English track code, if any.'),
    ('auto_track', 'Automatic English track code, if any.'),
    ('words_manual', 'Word count of the manual English track (empty if not evaluated).'),
    ('words_auto', 'Word count of the automatic English track (empty if not evaluated).'),
    ('en_ratio', 'Share of common English function words in the chosen track (empty if not evaluated).'),
    ('note', 'Short reason for status unavailable (e.g. age-restricted).'),
]
BIN_COLS = [
    ('bin_start_s', 'Start of the 10-second bin, seconds from the beginning of the video (inclusive).'),
    ('bin_end_s', 'End of the bin in seconds (exclusive).'),
    ('n_talks', 'Number of talks contributing to this bin: only talks whose video lasts at least until bin_end_s.'),
    ('mean_wpm', 'Mean words per minute across the contributing talks (6 x words in the bin).'),
    ('std_wpm', 'Sample standard deviation (ddof = 1) of WPM across the contributing talks.'),
    ('sem_wpm', 'Standard error of the mean = std_wpm / sqrt(n_talks).'),
    ('ci95_low', 'Lower end of the normal-approximation 95% confidence interval of the mean (mean - 1.96 * sem).'),
    ('ci95_high', 'Upper end of the 95% confidence interval of the mean.'),
]
def matrix_cols(nb):
    return [('video_id', 'YouTube video ID (row key, same order as the talks file).')] + [
        (f'wpm_{b * BIN_S}s', f'Words per minute in the 10-second bin [{b * BIN_S} s, {(b + 1) * BIN_S} s) of the video '
                              f'(minute {b * BIN_S / 60:.2f}-{(b + 1) * BIN_S / 60:.2f}). Empty when the video is shorter than {(b + 1) * BIN_S} s.')
        for b in range(nb)]

def label_for(n):
    return f'top{n // 1000}k' if n % 1000 == 0 else f'top{n}'

def iso(d):
    s = pd.to_numeric(d, errors='coerce').astype('Int64').astype('string')
    return s.str.slice(0, 4) + '-' + s.str.slice(4, 6) + '-' + s.str.slice(6, 8)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--src', default='.', help='folder with the tedx_pace.py outputs')
    ap.add_argument('--tag', default='', help='tag used for tedx_pace.py --tag (e.g. _top10k)')
    ap.add_argument('--out', required=True)
    ap.add_argument('--label', default=None, help='file prefix (default: derived from the number of talks, e.g. top1k)')
    a = ap.parse_args()
    s, tag = a.src, a.tag
    p = lambda name: os.path.join(s, name)
    talks = pd.read_csv(p(f'talks{tag}.csv'))
    scanned = pd.read_csv(p(f'scanned{tag}.csv'))
    W = np.load(p(f'wpm_matrix{tag}.npy'))
    assert len(W) == len(talks), 'matrix rows must match talks rows'
    label = a.label or label_for(len(talks))
    os.makedirs(a.out, exist_ok=True)
    o = lambda name: os.path.join(a.out, f'{label}_{name}')

    # talks
    t = talks.rename(columns={'id': 'video_id', 'rank': 'listing_rank', 'sub_kind': 'caption_type',
                              'duration': 'duration_s', 'mean_wpm_15': 'mean_wpm_first15min'})
    t['url'] = 'https://www.youtube.com/watch?v=' + t['video_id']
    t['views_rank'] = np.arange(1, len(t) + 1)
    assert t['views'].is_monotonic_decreasing
    t['upload_date'] = iso(t['upload_date'])
    for c in ('words_manual', 'words_auto'):
        t[c] = t[c].astype('Int64')
    t = t[[c for c, _ in TALK_COLS]]
    t.to_csv(o('talks.csv'), index=False)

    # matrix
    nb = W.shape[1]
    m = pd.DataFrame(np.round(W, 4), columns=[c for c, _ in matrix_cols(nb)][1:])
    m.insert(0, 'video_id', t['video_id'].values)
    m.to_csv(o('wpm_matrix.csv'), index=False)

    # scanned candidates (status list incl. exclusions); keep error text short, no raw yt-dlp output
    sc = scanned.rename(columns={'id': 'video_id', 'rank': 'listing_rank', 'duration': 'duration_s'})
    sc['url'] = 'https://www.youtube.com/watch?v=' + sc['video_id']
    for c in ('views', 'duration_s'):
        sc[c] = pd.to_numeric(sc[c], errors='coerce').astype('Int64')
    sc['upload_date'] = iso(sc['upload_date'])
    for c in ('words_manual', 'words_auto'):
        sc[c] = pd.to_numeric(sc[c], errors='coerce').astype('Int64')
    err = sc['error'].fillna('').astype(str)
    sc['note'] = np.where(err.str.contains('confirm your age'), 'age-restricted (sign-in required)',
                 np.where(err.str.contains('rivate'), 'private',
                 np.where(err != '', 'fetch error', '')))
    sc = sc[[c for c, _ in SCANNED_COLS]]
    sc.to_csv(o('scanned_candidates.csv'), index=False)

    # bins
    shutil.copy(p(f'bins{tag}.csv'), o('bins_15min.csv'))
    shutil.copy(p(f'bins{tag}_30min.csv'), o('bins_30min.csv'))

    # summary (drop absolute paths / run timing noise)
    sm = json.load(open(p(f'summary{tag}.json')))
    for k in ('outputs', 'elapsed_s'):
        sm.pop(k, None)
    sm['label'] = label
    json.dump(sm, open(o('summary.json'), 'w'), indent=1)

    # plots
    for win in (15, 30):
        suf = tag + ('' if win == 15 else f'_{win}min')
        for kind, src_suf in (('sd', ''), ('ci95', '_ci95')):
            src = p(f'tedx_pace{suf}{src_suf}.png')
            if os.path.exists(src):
                shutil.copy(src, o(f'pace_{win}min_{kind}.png'))
    print(f'wrote {label} files to {a.out}')

if __name__ == '__main__':
    main()
