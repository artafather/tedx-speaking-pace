# Data dictionary

All files are derived data (no caption text). `<label>` is `top1k`, `top10k`, ... (the run). Generated from `export_derived.py` by `kaggle/make_metadata.py`.

## `<label>_talks.csv`

| column | description |
|---|---|
| `video_id` | YouTube video ID (11 characters). Join key for all files. |
| `url` | https://www.youtube.com/watch?v={video_id} |
| `views_rank` | Rank by exact YouTube view count (1 = most viewed) among the talks included in this file. |
| `listing_rank` | Position of the video in the @TEDx channel "Popular" listing (rounded view counts, so only approximately ordered); gaps = candidates that were excluded. |
| `title` | Video title as shown on YouTube (metadata, includes speaker and TEDx event). |
| `views` | Exact YouTube view count when the video page was fetched (December 2026). |
| `upload_date` | Upload date (YYYY-MM-DD). All talks were uploaded before 2025-01-01. |
| `duration_s` | Video duration in seconds. |
| `caption_type` | "manual" = human-made English captions; "auto" = YouTube automatic speech recognition (original-language English track). |
| `manual_track` | YouTube language code of the manual English caption track if one exists (e.g. en, en-US), else empty. |
| `auto_track` | YouTube code of the automatic English caption track if one exists (en-orig, or en), else empty. |
| `words` | Number of spoken words in the caption track actually used (non-speech markers such as [Music], (Applause), lyrics between music notes and translator credits removed). |
| `words_manual` | Word count of the manual English track, empty if the talk has none. |
| `words_auto` | Word count of the automatic English track, empty if the talk has none. |
| `en_ratio` | Share of words that are very common English function words (the, and, of, ...). Sanity check that the track is English; tracks below 0.15 are rejected. |
| `speech_start_s` | Time in seconds of the first spoken word. |
| `speech_end_s` | Time in seconds of the last spoken word (end of its caption cue for manual captions). |
| `wpm_whole` | words divided by the whole video duration, in words per minute. |
| `wpm_speech_span` | words divided by (speech_end_s - speech_start_s), in words per minute. |
| `mean_wpm_first15min` | Mean WPM of the talk over its covered 10-second bins within the first 15 minutes (the per-talk value behind the headline mean). |
| `mean_wpm_covered` | Mean WPM over all covered 10-second bins up to 30 minutes. |
| `wpm_whole_manual` | wpm_whole computed from the manual track only (empty if no manual track). |
| `wpm_whole_auto` | wpm_whole computed from the automatic track only (empty if no automatic track). |

## `<label>_scanned_candidates.csv`

| column | description |
|---|---|
| `video_id` | YouTube video ID. |
| `url` | https://www.youtube.com/watch?v={video_id} |
| `listing_rank` | Position in the @TEDx "Popular" listing (1 = first). |
| `title` | Video title. |
| `status` | Outcome: ok (usable), excluded_non_english_audio (spoken language is not English even if English subtitles exist), excluded_after_cutoff (uploaded 2025-01-01 or later), no_en_subs (no English caption track), no_usable_en_subs (English track empty / music / too sparse), unavailable (age-restricted or private, could not be fetched). |
| `views` | Exact view count (empty when unavailable). |
| `upload_date` | Upload date YYYY-MM-DD (empty when unavailable). |
| `duration_s` | Duration in seconds (empty when unavailable). |
| `audio_lang` | Spoken language code taken from the YouTube "xx-orig" (xx = language code) automatic-caption marker (empty if unknown / English-only tracks). |
| `orig_tracks` | List of original-language automatic caption track codes found on the video. |
| `manual_track` | Manual English track code, if any. |
| `auto_track` | Automatic English track code, if any. |
| `words_manual` | Word count of the manual English track (empty if not evaluated). |
| `words_auto` | Word count of the automatic English track (empty if not evaluated). |
| `en_ratio` | Share of common English function words in the chosen track (empty if not evaluated). |
| `note` | Short reason for status unavailable (e.g. age-restricted). |

## `<label>_bins_15min.csv` / `<label>_bins_30min.csv`

| column | description |
|---|---|
| `bin_start_s` | Start of the 10-second bin, seconds from the beginning of the video (inclusive). |
| `bin_end_s` | End of the bin in seconds (exclusive). |
| `n_talks` | Number of talks contributing to this bin: only talks whose video lasts at least until bin_end_s. |
| `mean_wpm` | Mean words per minute across the contributing talks (6 x words in the bin). |
| `std_wpm` | Sample standard deviation (ddof = 1) of WPM across the contributing talks. |
| `sem_wpm` | Standard error of the mean = std_wpm / sqrt(n_talks). |
| `ci95_low` | Lower end of the normal-approximation 95% confidence interval of the mean (mean - 1.96 * sem). |
| `ci95_high` | Upper end of the 95% confidence interval of the mean. |

## `<label>_wpm_matrix.csv`

Column `video_id` plus 180 columns `wpm_0s`, `wpm_10s`, ..., `wpm_1790s`: words per minute in the 10-second bin starting at that second (WPM = 6 x words in the bin). Empty when the video ends before the bin ends. Row order equals `<label>_talks.csv`.

## `<label>_summary.json`

Counts per status (`status_counts`), caption split (`manual_subs`, `auto_subs`), `mean_of_per_talk_mean_wpm_first15min`, `sd_of_per_talk_mean_wpm_first15min`, `median_per_talk_wpm_first15min`, `pooled_mean_wpm_first15min` (mean over all talk-bin cells), `talks_with_both_tracks` and the manual-vs-auto comparison on those talks, `fetch_stats`.
