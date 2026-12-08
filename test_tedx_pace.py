import math, random
import tedx_pace as t

def close(a, b, tol=1e-9):
    return abs(a - b) <= tol

def test_spread_single_bin():
    b = t.bin_spread([(2.0, 8.0, 6)], 3)
    assert b == [6.0, 0.0, 0.0]

def test_spread_across_edge():
    # 5..15 s, 10 words -> 5 in bin0, 5 in bin1
    b = t.bin_spread([(5.0, 15.0, 10)], 3)
    assert close(b[0], 5) and close(b[1], 5) and b[2] == 0

def test_spread_three_bins_uneven():
    # 8..23 s (15 s), 30 words: bin0 2 s ->4, bin1 10 s ->20, bin2 3 s ->6
    b = t.bin_spread([(8.0, 23.0, 30)], 4)
    assert [round(x, 9) for x in b] == [4, 20, 6, 0]

def test_spread_exact_edges_and_window_clip():
    b = t.bin_spread([(10.0, 20.0, 7)], 3)
    assert b == [0.0, 7.0, 0.0]
    b = t.bin_spread([(25.0, 35.0, 10)], 3)   # half outside 30 s window -> only 5 kept
    assert close(sum(b), 5) and close(b[2], 5)
    assert t.bin_spread([(31, 40, 5)], 3) == [0, 0, 0]

def test_spread_conserves_words():
    random.seed(1)
    segs = []
    for _ in range(500):
        s = random.uniform(0, 800); segs.append((s, s + random.uniform(0.2, 9), random.randint(1, 20)))
    assert close(sum(t.bin_spread(segs, 90)), sum(n for *_, n in segs), 1e-6)

def test_points():
    assert t.bin_points([0, 9.999, 10, 19.5, 29.99, 30, -1], 3) == [2, 2, 1]

def test_coverage():
    assert t.covered_bins(9.9, 90) == 0
    assert t.covered_bins(10, 90) == 1
    assert t.covered_bins(605, 90) == 60
    assert t.covered_bins(2000, 90) == 90
    assert t.covered_bins(None, 90) == 0

def test_upper_bound():
    assert t.views_upper_bound('5.4M views') == 5.5e6
    assert t.views_upper_bound('54M views') == 55e6
    assert t.views_upper_bound('950 views') == 951
    assert t.views_upper_bound('1.2K views') == 1300
    assert t.parse_views('1.2K views') == 1200

def test_clean_and_credits():
    assert t.word_list('Transcriber: Bob\nReviewer: Ann') == []
    assert t.word_list('[Music] (Laughter) ♪ la ♪ hello world >> - yes') == ['hello', 'world', 'yes']

def test_auto_json3_no_double_count():
    d = {'events': [
        {'tStartMs': 0, 'dDurationMs': 99999, 'id': 1},
        {'tStartMs': 1000, 'dDurationMs': 5000, 'segs': [{'utf8': 'okay'}, {'utf8': ' so', 'tOffsetMs': 240}]},
        {'tStartMs': 5990, 'aAppend': 1, 'segs': [{'utf8': '\n'}]},
        {'tStartMs': 6000, 'dDurationMs': 4000, 'segs': [{'utf8': 'just'}, {'utf8': ' turned', 'tOffsetMs': 5000}]},
        {'tStartMs': 12000, 'dDurationMs': 3000, 'segs': [{'utf8': '[Music]'}]},
    ]}
    w = t.json3_auto_words(d)
    assert [x for _, x in w] == ['okay', 'so', 'just', 'turned']
    assert [round(x, 3) for x, _ in w] == [1.0, 1.24, 6.0, 11.0]
    assert t.bin_points([x for x, _ in w], 3) == [3, 1, 0]

def test_manual_json3():
    d = {'events': [{'tStartMs': 0, 'dDurationMs': 7000, 'segs': [{'utf8': 'Transcriber: X\nReviewer: Y'}]},
                    {'tStartMs': 8000, 'dDurationMs': 4000, 'segs': [{'utf8': 'Hello there,\nmy friends.'}]}]}
    s = t.json3_manual_segments(d)
    assert len(s) == 1 and s[0][:3] == (8.0, 12.0, 4)
    b = t.bin_spread(s, 2)
    assert b == [2.0, 2.0]

def test_en_tracks():
    J = [{'ext': 'json3'}]
    info = {'subtitles': {'en-GB': J, 'fr': J}, 'automatic_captions': {'en': J, 'en-orig': J, 'en-fr': J}}
    assert t.en_tracks(info)[:2] == ('en-GB', 'en-orig')
    info = {'subtitles': {'en': J}, 'automatic_captions': {'en': [{'ext': 'vtt'}]}}
    assert t.en_tracks(info)[:2] == ('en', None)
    info = {'subtitles': {'en': J}, 'automatic_captions': {'es-orig': J, 'en': J, 'es': J}}
    man, auto, origs = t.en_tracks(info)
    assert auto is None and t.audio_language(info, origs) == 'es'

def test_english_ratio():
    assert t.english_ratio('so this is the thing that I want to tell you about'.split()) > 0.4
    assert t.english_ratio('esto es lo que quiero decir sobre la vida y el amor'.split()) < 0.15

def test_stats_std_and_n():
    import numpy as np
    W = np.array([[100, 120, np.nan], [140, np.nan, np.nan], [120, 160, 90]], float)
    N, mean, std, sem = t.bin_stats(W, 3)
    assert list(N) == [3, 2, 1]
    assert close(mean[0], 120) and close(std[0], 20) and close(mean[1], 140) and close(std[1], math.sqrt(800))
    assert close(sem[0], 20 / math.sqrt(3))
