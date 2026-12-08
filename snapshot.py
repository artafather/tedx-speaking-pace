#!/usr/bin/env python3
"""Side process: every time the number of usable English talks among fetched candidates crosses a multiple
of 1000, build provisional 15-min and 30-min plots from the top K*1000 usable talks (ranked by exact views).
Reads the cache read-only; never touches the main run. Files written atomically into --snap-dir."""
import argparse, collections, concurrent.futures as cf, csv, json, os, time
import numpy as np
import tedx_pace as t

DATA = os.path.join(t.HERE, 'data')

def load_candidates(cutoff):
    lst = json.load(open(os.path.join(DATA, 'listing.json')))['entries']
    cands = []   # (rank, listing entry, meta)
    for i, e in enumerate(lst):
        p = os.path.join(DATA, 'meta', e['id'] + '.json')
        try:
            m = json.load(open(p))
        except Exception:
            continue
        if m.get('v') == t.META_VERSION:
            cands.append((i + 1, e, m))
    return cands

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--snap-dir', default=os.path.join(t.HERE, 'snapshots'))
    ap.add_argument('--step', type=int, default=1000)
    ap.add_argument('--max-k', type=int, default=10)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--before', default='2025-01-01')
    ap.add_argument('--parse-workers', type=int, default=4)
    a = ap.parse_args()
    cutoff = a.before.replace('-', '')
    os.makedirs(a.snap_dir, exist_ok=True)
    nbins = 180
    cache = {}
    while True:
        cands = load_candidates(cutoff)
        jobs = [(m['id'], m['duration'], DATA, nbins, 20) for _, _, m in cands if m['status'] == 'fetched' and m['id'] not in cache]
        if jobs:
            with cf.ProcessPoolExecutor(a.parse_workers) as ex:
                for p in ex.map(t.parse_talk, jobs, chunksize=16):
                    cache[p['id']] = p
        rows = []
        for rank, e, m in cands:
            st = m['status']
            if st == 'fetched':
                st = cache[m['id']]['status']
            rows.append((rank, e, m, st))
        usable = sorted([(rank, e, m) for rank, e, m, st in rows if st == 'ok'], key=lambda x: -x[2]['views'])
        stc = collections.Counter(st for *_, st in rows)
        t.log(f'snapshot: scanned {len(rows)} fetched candidates; usable {len(usable)}; {dict(stc)}')
        for K in range(1, a.max_k + 1):
            n = K * a.step
            if len(usable) < n:
                break
            done = os.path.join(a.snap_dir, f'top{K}k_summary.json')
            if os.path.exists(done):
                continue
            grp = usable[:n]
            # provisional validity: every unfetched listing entry ranked above the lowest listed rank among grp?
            # Listing order ~ views; check via upper bound of displayed views of unfetched entries before the max listed rank.
            maxrank = max(r for r, _, _ in grp)
            lst = json.load(open(os.path.join(DATA, 'listing.json')))['entries']
            fetched_ids = set(m['id'] for _, _, m in cands)
            nth = grp[-1][2]['views']
            uncertain = 0
            for i in range(maxrank - 1):
                if lst[i]['id'] not in fetched_ids:
                    if t.views_upper_bound(lst[i].get('views_text') or '') >= nth:
                        uncertain += 1
            W = np.full((n, nbins), np.nan); nm = 0; per = []
            for j, (rank, e, m) in enumerate(grp):
                p = cache[m['id']]; c = p['covered']
                W[j, :c] = np.array(p['bins'][:c]) * 60.0 / t.BIN_S
                nm += p['sub_kind'] == 'manual'
                n15 = min(c, 90); per.append(float(np.mean(W[j, :n15])) if n15 else np.nan)
            files = []
            for win in (15, 30):
                nb = win * 6
                N, mean, std, sem = t.bin_stats(W, nb)
                bp = os.path.join(a.snap_dir, f'top{K}k_{win}min_bins.csv')
                tmp = bp + '.tmp'
                with open(tmp, 'w', newline='') as f:
                    w = csv.writer(f); w.writerow(['bin_start_s', 'bin_end_s', 'n_talks', 'mean_wpm', 'std_wpm', 'sem_wpm', 'ci95_low', 'ci95_high'])
                    for b in range(nb):
                        ci = 1.96 * sem[b]
                        w.writerow([b * t.BIN_S, (b + 1) * t.BIN_S, int(N[b])] + [('' if np.isnan(v) else round(float(v), 3)) for v in (mean[b], std[b], sem[b], mean[b] - ci, mean[b] + ci)])
                os.replace(tmp, bp); files.append(bp)
                name = f'the top {n:,} usable English-captioned TEDx Talks among {len(rows):,} fetched candidates [PROVISIONAL, first {n:,} usable]'
                p1 = os.path.join(a.snap_dir, f'top{K}k_{win}min.png')
                t.plot(p1, nb, N, mean, std, n, nm, a.before, '±1 SD across talks', name=name); files.append(p1)
                p2 = os.path.join(a.snap_dir, f'top{K}k_{win}min_ci95.png')
                t.plot(p2, nb, N, mean, 1.96 * sem, n, nm, a.before, '95% CI of the mean', ' — 95% CI', name=name); files.append(p2)
            summ = {'provisional': True, 'threshold_usable': n, 'talks_in_snapshot': n, 'manual_subs': nm, 'auto_subs': n - nm,
                    'fetched_candidates_scanned': len(rows), 'usable_among_fetched': len(usable), 'status_counts': dict(stc),
                    'lowest_listed_rank_in_snapshot': maxrank, 'views_of_last_included': int(nth),
                    'unfetched_earlier_listed_entries_that_could_outrank_last': uncertain,
                    'mean_of_per_talk_mean_wpm_first15min': float(np.nanmean(per)),
                    'sd_of_per_talk_mean_wpm_first15min': float(np.nanstd(per, ddof=1)),
                    'pooled_mean_wpm_first15min': float(np.nanmean(W[:, :90])),
                    'created': time.strftime('%Y-%m-%d %H:%M:%S %z'), 'files': files}
            tmp = done + '.tmp'; json.dump(summ, open(tmp, 'w'), indent=1); os.replace(tmp, done)
            t.log(f'snapshot top{K}k written: N={n}, mean15={summ["mean_of_per_talk_mean_wpm_first15min"]:.1f}, uncertain={uncertain}')
        if a.once:
            break
        time.sleep(a.interval)

if __name__ == '__main__':
    main()
