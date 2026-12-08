# TEDx speaking pace

**How fast do TEDx speakers talk, and how does the pace change during a talk?**
This project measures the speaking pace (words per minute, WPM) in every **10-second window** of the most-viewed English-language talks on the official [TEDx Talks YouTube channel](https://www.youtube.com/@TEDx) (uploaded before 2025), and reports the **mean and standard deviation across talks** for each bin of the first 15 and 30 minutes.

* 📊 Dataset (derived data, CC BY 4.0): <https://www.kaggle.com/datasets/artafather/tedx-talks-speaking-pace>
* 📓 Public Kaggle notebook that reproduces the bar plots: <https://www.kaggle.com/code/artafather/tedx-speaking-pace-bar-plot>
* 🧪 Audit of the pipeline (15 issues found and fixed): [AUDIT_ISSUES_AND_FIXES.md](AUDIT_ISSUES_AND_FIXES.md)

## Motivation

TED-style talks are often said to be delivered at "about 150 words per minute", but I could not find a measurement that looks inside the talk. Where does the pace ramp up? Is the second half faster than the first? How much do speakers differ at a given moment? Captions give word timestamps for free, so I built a parallel, resumable pipeline that turns YouTube captions into a **talk × time matrix of WPM** and its per-bin statistics.

## Results (top 1,000 most-viewed talks)

1,000 talks (653 with human-made captions, 347 with YouTube automatic captions), uploaded 2009-09 to 2024-12, ranked by exact view count (the 1,000th has 1,094,006 views); 1,650 candidates were examined.

| | value |
|---|---|
| mean of per-talk pace, first 15 min | **148.0 WPM** (SD between talks 27.6, median 149.0) |
| pooled mean over all talk-bin cells, first 15 min | 148.5 WPM |
| first 10 s (intro, applause) | 22.7 WPM (SD 36.6) |
| 10-20 s | 104.3 WPM |
| from ~30 s to ~14 min | flat, 145-154 WPM, SD across talks 41-50 WPM per bin |
| manual vs auto captions (per-talk mean) | 145.7 vs 152.2 WPM (different talks and transcription style, see caveats) |

Mean ± SD per 10-second bin, **first 15 minutes** (error bars = ±1 SD across talks; blue = number of talks per bin):

![mean ± SD, 15 min](results/top1k/top1k_pace_15min_sd.png)

**First 30 minutes** (grey bars: fewer than 30 talks, i.e. unreliable; few TEDx talks run past ~18 min):

![mean ± SD, 30 min](results/top1k/top1k_pace_30min_sd.png)

The same plots with 95% confidence intervals of the mean are in [`results/top1k/`](results/top1k/) (`*_ci95.png`).

### Top 10,000

<!-- TOP10K:START -->
A top-10,000 run is in progress. It will be added here (and as a new version of the Kaggle dataset) with the maintainer script `publish_update.sh` described below; until then only the 1k results are published. Provisional snapshots of the unfinished run are *not* published.
<!-- TOP10K:END -->

## Method

1. **Listing.** The channel's "Popular" sort is paged through YouTube's InnerTube browse API (cached, resumable by continuation token).
2. **Candidates are scanned in popularity order** with `yt-dlp` (metadata + caption tracks as `json3`). Because the listing shows rounded view counts ("5.4M"), scanning continues until no unscanned video could outrank the N-th by *exact* views; the final top N is sorted by exact view count taken from each video page.
3. **Filters.** Uploaded before `2025-01-01` (`--before`); **English audio only** (the spoken language comes from the `xx-orig` automatic-caption marker; talks in Spanish/Turkish/Portuguese/... with translated English subtitles are excluded); a usable English track (manual `en*` preferred, else original-language auto `en-orig`/`en`; machine-translated tracks are never used; tracks with fewer than 30 + 20 words per minute of video, or < 15% common English words, are rejected).
4. **Word counting.** `[Music]`, `(Applause)`, `<...>`, `{...}`, lyrics between `♪`, and translator credit lines are stripped. Automatic captions: each word is binned at its own word-level timestamp. Manual captions: the words of a cue are spread uniformly over the cue (word count conserved).
5. **Bins.** 10 s bins from 0 s; **WPM = 6 × words in the bin.**
6. **Coverage rule.** A talk contributes to bin *b* only if the video lasts at least until the end of that bin, so short talks do not pull late bins to zero.
7. **Statistics.** Per bin: N, mean, **sample SD (ddof = 1)**, SEM, 95% CI across talks. Plots grey out bins with N < 30.
8. **Validation.** `test_tedx_pace.py` (14 unit tests: bin math, word conservation, edge cases, filters); `verify_bins.py` re-implements the per-bin statistics independently from the raw captions (max |Δ mean| 0.036 WPM, N and SD identical); `spotcheck.py` re-downloads random talks as WebVTT and compares word counts/timings (manual 8/8 exact; auto 8/8 within 0.2-2%).

## Reproduction

```bash
git clone https://github.com/artafather/tedx-speaking-pace && cd tedx-speaking-pace
python -m venv venv && . venv/bin/activate
pip install -r requirements.txt            # pinned; Python 3.13; Node.js is needed by yt-dlp for YouTube
python -m pytest -q                        # unit tests

# top 1,000 (hours when starting cold; minutes with a warm cache). Downloads are parallel and resumable:
python tedx_pace.py --top 1000 --workers 6 --max-min 15,30

# top 10,000 (hours; YouTube may rate-limit - just re-run, it resumes where it stopped)
python tedx_pace.py --top 10000 --workers 4 --gap 1.0 --player-clients rotate --max-min 15,30 --tag _top10k

# derived-only tables for publishing (no caption text) -> results/<label>/
python export_derived.py --src . --out results/top1k                       # for the 1k run
python export_derived.py --src . --tag _top10k --out results/top10k        # for the 10k run

# independent checks (need the raw captions in data/ from the run above)
python verify_bins.py talks.csv bins.csv 0,10,300,600
python spotcheck.py talks.csv 16
```

`tedx_pace.py --help` lists all options (`--top N`, `--workers`, `--parse-workers`, `--max-min 15,30`, `--before`, `--gap`, `--tag`, ...). Raw captions are cached under `data/` (git-ignored, never published).

### Maintainer: publishing a 10k update

`publish_update.sh` (kept next to a checkout of this repo and the Kaggle package folder, see [docs/MAINTAINING.md](docs/MAINTAINING.md)) regenerates the derived files from the finished `*_top10k` outputs, commits and pushes them to GitHub and creates a new version of the Kaggle dataset and notebook.

## Files

| path | content |
|---|---|
| `tedx_pace.py` | the pipeline (list → fetch → select → parse → stats → plots) |
| `snapshot.py` | side process that builds provisional plots every 1,000 usable talks of a running job |
| `export_derived.py` | turns pipeline outputs into the published derived-only tables |
| `kaggle/` | scripts that build the Kaggle package (metadata, cover image, starter notebook) |
| `test_tedx_pace.py`, `verify_bins.py`, `spotcheck.py` | unit tests and independent checks |
| `results/top1k/` | derived data of the 1k run (CSV, JSON, PNG), identical to the Kaggle files |
| `docs/DATA_DICTIONARY.md` | description of every column |
| `AUDIT_ISSUES_AND_FIXES.md` | audit of v1 → v2 |

## Data dictionary

Full dictionary for every column of every file: [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md). Files in `results/<label>/` (label = `top1k`, `top10k`):

| file | rows | content |
|---|---|---|
| `<label>_talks.csv` | one per talk | `video_id`, `url`, `views_rank`, `listing_rank`, `title`, `views`, `upload_date`, `duration_s`, `caption_type` (manual/auto), `manual_track`, `auto_track`, `words`, `words_manual`, `words_auto`, `en_ratio`, `speech_start_s`, `speech_end_s`, `wpm_whole`, `wpm_speech_span`, `mean_wpm_first15min`, `mean_wpm_covered`, `wpm_whole_manual`, `wpm_whole_auto` |
| `<label>_wpm_matrix.csv` | one per talk | `video_id` + `wpm_0s` … `wpm_1790s` (180 bins; empty = video shorter than the bin) |
| `<label>_bins_15min.csv`, `<label>_bins_30min.csv` | 90 / 180 bins | `bin_start_s`, `bin_end_s`, `n_talks`, `mean_wpm`, `std_wpm`, `sem_wpm`, `ci95_low`, `ci95_high` |
| `<label>_scanned_candidates.csv` | one per candidate video | `video_id`, `url`, `listing_rank`, `title`, `status` (ok / excluded_non_english_audio / excluded_after_cutoff / no_en_subs / no_usable_en_subs / unavailable), `views`, `upload_date`, `duration_s`, `audio_lang`, `orig_tracks`, `manual_track`, `auto_track`, `words_manual`, `words_auto`, `en_ratio`, `note` |
| `<label>_summary.json` | 1 | counts per status, caption split, headline mean/SD/median, manual-vs-auto comparison |
| `<label>_pace_{15,30}min_{sd,ci95}.png` | | the bar plots |

## Caveats

* **Transcript-based.** WPM counts caption words, not syllables or acoustic speech rate. Human captions often drop fillers/repetitions; ASR keeps them (in the 1k run auto-captioned talks average ~6 WPM higher; that mixes transcription style, real differences and different talk populations). Manual cues are spread uniformly, so timing inside one cue is approximate.
* **Non-speech content.** Music/performance talks (e.g. beatboxing) are kept if they have caption text; their WPM is not speech pace (9 of 1,000 talks have a per-talk mean below 60 WPM).
* **Language detection** relies on YouTube's `-orig` marker; about 1-2% of talks may be mislabelled in either direction. Videos that are age-restricted (7 in the 1k scan) cannot be fetched without cookies and are skipped.
* **Late bins are noisy.** N falls from 583 talks at 15 min to 133 at 19 min and 86 at 20 min; bins with N < 30 (from about 24 min) are greyed out.
* **Most-viewed ≠ typical.** Popular talks are a biased sample of all TEDx talks. View counts drift over time, so ranks near the cut-off can change on re-runs.
* **Channel scope.** Only talks on the main *TEDx Talks* channel are included (not livestreams/Shorts or other TED channels). The popular listing is exhausted at ~21.7k videos, so top-N beyond that is not possible.

## Copyright and data licence

The captions are the property of the speakers/TED/YouTube. **This repository and the Kaggle dataset contain no caption text**: only video IDs/titles/URLs, numeric word counts, timings, per-bin statistics and plots. Running the pipeline downloads captions locally into `data/` for your own analysis; please respect YouTube's terms and rate limits.

* Code: [MIT](LICENSE). Derived data (`results/`, Kaggle dataset): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) - credit "Arash Ashrafnejad, TEDx speaking pace".

## Citation

See [CITATION.cff](CITATION.cff) (GitHub's "Cite this repository" button):

> Ashrafnejad, A. (2026). *TEDx speaking pace: words per minute in 10-second bins across the most-viewed TEDx talks.* https://github.com/artafather/tedx-speaking-pace
