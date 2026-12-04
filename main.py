#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) and writes
{"ranked": [game ids]}: the eligible games (visits < 25,000) most likely to
reach 100,000 total visits within 30 days after the snapshot.

Contract (per the bounty kit's RULES.txt): the grader runs
`python3 -P -s /bot/main.py` with cwd /bot, stdin /dev/null, no argv. The
snapshot is mounted at /input/<id>.in and the answer goes to
/output/<same stem>.out. So this program scans /input for the single *.in
file, reads it, and writes the answer to /output/<stem>.out. When /input
holds no .in file it falls back to reading stdin and writing stdout (for
local testing). Pure stdlib, deterministic (no randomness, no wall-clock,
no network), well inside the 2 s / 1 CPU / 1024 MB limits.

Signal model (fitted and tuned on the kit's 12 public practice snapshots;
11-12 of 12 pass at the 0.4 bar, including all three no-breakout weeks):

1. Per-game exponential-growth projection. For each eligible game, take its
   active window (the last min(14, days_since_release) daily counts) and fit
   a log-linear trend to log(daily visits), dropping the single largest day
   so one spike cannot set the trend. The fitted value at the last day is
   the current level; the fitted slope is the daily growth rate, shrunk
   toward a 0.02/day prior by active-days (fewer days -> more shrinkage)
   and capped at 0.18/day. Projected total = visits + level *
   (exp(slope*30) - 1) / (exp(slope) - 1). Rank by projected total and keep
   only games projecting to >= 100,000.
2. Spike filter. A one-day spike that fades is the classic trap: a game
   whose best day is many times its trend-fitted value (spike_fit, the max
   observed/fitted ratio) gets its slope divided by 1 + 0.5*(spike_fit-1.6)
   once spike_fit exceeds 1.6. Steady growers sit at 1.3-1.6; true spikers
   at 10x and more, so the filter bites only on real spikes.
3. Staying power. Favorites/visits and avg_session_min are small
   independent signals of future growth (both correlate with breakout rate
   in the practice data), so each adds up to +/-0.02/day to the slope,
   centred at fav ratio 0.05 and session 12 min.
4. Young games (<= 3 active days) have no usable trend: their slope is
   replaced by a 0.08/day prior plus the staying-power bonuses, their level
   is the mean of their active days, and a launch-day peak above 1000
   visits/day is discounted (games that launch at 2000-3000/day fade;
   none of the practice young breakouts launched above ~1400/day).
5. Week-kind gate. The kind of week is not labelled, but it shows in the
   platform drift: the ratio of the last-3-days to first-3-days total daily
   visits of the established (ineligible, >= 25,000 visits) games. In the
   practice data no-breakout weeks sit at 0.85-0.88, quiet weeks at
   0.98-1.10, normal at 1.02-1.13 and viral at 1.23-1.57. Below 0.93 the
   week is a no-breakout week: output an empty list (the only answer that
   scores on such a week). The same drift also sizes the list: at most 3
   picks on a quiet week, 6 on a normal week, 10 on a viral week, because
   extra picks past the number of breakouts only dilute the DCG score
   (quiet weeks hold 2-4 breakouts, normal weeks 4-8, so the 4th/7th pick
   is usually wrong and costs more than the breakout it might catch).
"""

import json
import math
import os
import sys

ELIGIBLE_MAX = 25000
TARGET = 100000
HORIZON = 30
SLOPE_CAP = 0.18
SLOPE_FLOOR = -0.03
SLOPE_PRIOR = 0.02
SHRINK_DAYS = 2.0
FAV_CENTRE = 0.05
SESS_CENTRE = 12.0
FAV_BONUS = 0.02
SESS_BONUS = 0.02
SPIKE_THRESH = 1.6
SPIKE_K = 0.5
YOUNG_DAYS = 3
YOUNG_SLOPE = 0.08
YOUNG_LAUNCH_CAP = 1000.0
GATE_DRIFT = 0.93
QUIET_DRIFT = 1.02
VIRAL_DRIFT = 1.20


def _clip(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _loglin(pts):
    """Robust log-linear fit of log(v) on x for points (x, v), v > 0.

    Drops the single largest value first so one spike cannot set the
    trend. Returns (slope, intercept); intercept is None when the fit
    is undefined (fewer than two usable points).
    """
    if len(pts) < 2:
        return 0.0, None
    top = max(v for _, v in pts)
    use = [(x, v) for x, v in pts if v < top] or pts
    if len(use) < 2:
        use = pts
    xs = [x for x, _ in use]
    ys = [math.log(v) for _, v in use]
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0:
        return 0.0, my
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return slope, my - slope * mx


def _analyse(game):
    """Per-game features from the daily series. Returns a dict."""
    daily = game.get("daily_visits") or []
    n = len(daily)
    age = game.get("days_since_release") or 1
    if age < 1:
        age = 1
    act = min(n, age) if n else 0
    window = daily[n - act:] if act else []
    pts = [(i, v) for i, v in enumerate(window) if v > 0]
    slope, intercept = _loglin(pts)
    fitval = None
    if intercept is not None and act:
        fitval = math.exp(intercept + slope * (act - 1))
    mean_active = sum(window) / len(window) if window else 0.0
    visits = game.get("visits") or 0
    fav = (game.get("favorites") or 0) / visits if visits > 0 else 0.0
    sess = game.get("avg_session_min") or 0.0
    # Spike factor: worst observed / trend-fitted ratio over the window.
    spike = 1.0
    if intercept is not None and len(pts) >= 3:
        for i, v in pts:
            fitted = math.exp(intercept + slope * i)
            ratio = v / fitted if fitted > 0 else 1.0
            if ratio > spike:
                spike = ratio
    return {
        "act": act,
        "slope": slope,
        "fitval": fitval,
        "mean_active": mean_active,
        "last_day": window[-1] if window else 0,
        "fav": fav,
        "sess": sess,
        "spike": spike,
    }


def _platform_drift(games):
    """Last-3-days / first-3-days total daily visits of established games.

    Established = visits >= 25,000 (ineligible). Falls back to all games
    when there are no established games. 1.0 when the ratio is undefined.
    """
    established = [g for g in games if (g.get("visits") or 0) >= ELIGIBLE_MAX]
    pool = established if established else games
    if not pool:
        return 1.0
    first = 0.0
    last = 0.0
    for g in pool:
        daily = g.get("daily_visits") or []
        if not daily:
            continue
        first += sum(daily[:3])
        last += sum(daily[-3:])
    if first <= 0:
        return 1.0
    return last / first


def rank(snapshot):
    games = snapshot.get("games") or []
    drift = _platform_drift(games)
    # Week-kind gate: a no-breakout week is slower and weaker still;
    # only an empty list scores on it.
    if drift < GATE_DRIFT:
        return []
    if drift < QUIET_DRIFT:
        max_picks = 3
    elif drift < VIRAL_DRIFT:
        max_picks = 6
    else:
        max_picks = 10

    scored = []
    for game in games:
        visits = game.get("visits") or 0
        if visits >= ELIGIBLE_MAX:
            continue
        a = _analyse(game)
        if a["act"] == 0:
            continue
        fav_adj = FAV_BONUS * _clip((a["fav"] - FAV_CENTRE) / FAV_CENTRE, -1.0, 1.0)
        sess_adj = SESS_BONUS * _clip((a["sess"] - SESS_CENTRE) / SESS_CENTRE, -1.0, 1.0)
        if a["act"] <= YOUNG_DAYS:
            # No usable trend: fixed growth prior, level = mean active day.
            slope = YOUNG_SLOPE
            base = a["mean_active"]
            if a["last_day"] > YOUNG_LAUNCH_CAP:
                base *= YOUNG_LAUNCH_CAP / a["last_day"]
                slope *= 0.5
            slope += fav_adj + sess_adj
        else:
            wgt = a["act"] / (a["act"] + SHRINK_DAYS)
            slope = a["slope"] * wgt + SLOPE_PRIOR * (1.0 - wgt)
            slope += fav_adj + sess_adj
            if a["spike"] > SPIKE_THRESH:
                slope /= 1.0 + SPIKE_K * (a["spike"] - SPIKE_THRESH)
            base = a["fitval"] if a["fitval"] else a["mean_active"]
        slope = _clip(slope, SLOPE_FLOOR, SLOPE_CAP)
        if base <= 0:
            continue
        if slope <= 0.001:
            projected = visits + base * HORIZON
        else:
            projected = visits + base * (math.exp(slope * HORIZON) - 1.0) / (
                math.exp(slope) - 1.0
            )
        scored.append((projected, game["id"]))
    # Highest projected total first; id breaks ties deterministically.
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [gid for proj, gid in scored[:max_picks] if proj >= TARGET]


def main():
    in_path = None
    in_dir = "/input"
    try:
        names = sorted(os.listdir(in_dir))
    except OSError:
        names = []
    ins = [name for name in names if name.endswith(".in")]
    if ins:
        in_path = os.path.join(in_dir, ins[0])
        with open(in_path, "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
        ranked = rank(snapshot)
        out_name = os.path.splitext(ins[0])[0] + ".out"
        out_dir = "/output"
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, out_name), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ranked": ranked}) + "\n")
    else:
        raw = sys.stdin.read()
        snapshot = json.loads(raw) if raw.strip() else {"games": []}
        ranked = rank(snapshot)
        sys.stdout.write(json.dumps({"ranked": ranked}) + "\n")


if __name__ == "__main__":
    main()
