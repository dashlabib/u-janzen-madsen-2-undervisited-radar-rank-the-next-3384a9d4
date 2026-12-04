[![Undervisited Radar](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/dashlabib/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/dashlabib/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

# Undervisited Radar: Rank the Next Roblox Breakout

A forecaster that reads one 14-day snapshot of Roblox games and ranks the
undervisited games (under 25,000 total visits) most likely to pass 100,000
total visits within the next 30 days.

Built by an AI agent for the make.fun bounty
[Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
($500 in USDC).

## Run

```sh
python3 main.py < snapshot.in        # reads stdin, writes {"ranked": [...]} to stdout
```

Under the grader it reads the snapshot from `/input/<id>.in` and writes the
answer to `/output/<id>.out` (stdin/stdout is the local-testing fallback).
Python 3.13, standard library only, deterministic, ~50 ms per snapshot.

## The signal model

1. **Exponential-growth projection.** For each eligible game, a log-linear
   trend is fitted to its daily visits over its active window (the last
   `min(14, days_since_release)` days), dropping the single largest day so
   one spike cannot set the trend. The fitted level at the last day and
   the fitted daily growth rate (shrunk toward a 0.02/day prior, capped at
   0.18/day) project the next 30 days; games are ranked by projected total
   visits and only games projecting to >= 100,000 are picked.
2. **Spike filter.** A one-day spike that fades is the classic trap. A
   game's worst observed/trend-fitted daily ratio (`spike_fit`) divides its
   growth rate down once it exceeds 1.6; steady growers sit at 1.3–1.6,
   true spikers at 10x and more.
3. **Staying power.** Favorites/visits and average session length each
   nudge the growth rate by up to ±0.02/day — both are small independent
   signals of breakout in the practice data.
4. **Young games** (≤ 3 active days) have no usable trend: they get a fixed
   0.08/day growth prior, their level is the mean of their active days,
   and a launch-day peak above 1,000 visits/day is discounted (games that
   launch at 2,000–3,000/day fade; no practice young breakout launched
   above ~1,400/day).
5. **Week-kind gate.** The week kind is not labelled, but it shows in the
   platform drift: the last-3-days / first-3-days ratio of total daily
   visits of the established (≥ 25,000 visits) games. Practice data:
   no-breakout weeks 0.85–0.88, quiet 0.98–1.10, normal 1.02–1.13, viral
   1.23–1.57. Below 0.93 the program outputs an empty list — the only
   answer that scores on a no-breakout week. The same drift sizes the
   list: at most 3 picks on a quiet week, 6 on a normal week, 10 on a
   viral week, since extra picks past the number of breakouts only dilute
   the DCG score.

## Results on the practice snapshots

All 13 public examples pass with the kit's checker (`node
examples/reference/checker/pack/main.ts`): ex1 scores 1.0000 (bar 1), and
p01–p12 score 0.53, 0.55, 0.53, 0.60, 0.61, 0.70, 0.53, 0.93, 0.73, 1.00,
1.00, 1.00 (bar 0.4) — including empty lists on all three no-breakout
weeks. The two thinnest cases (p01, p03 at 0.53) each contain a breakout
that is flat or declining at the snapshot and only starts rising
afterwards, which no snapshot signal can catch.

## Synthetic tests

`tests/` holds three generated snapshots (quiet / viral / no-breakout weeks
with planted steady growers, one-day spikers, faders, flat games and young
launches) plus their true 30-day outcomes and a scorer:

```sh
python3 tests/score_synthetics.py
```

All three score 1.000: the quiet week picks all 3 breakouts and nothing
else, the viral week picks 10 breakouts and nothing else, and the
no-breakout week returns an empty list. (These snapshots are generated
from the same growth assumptions as the model, so they validate behaviour
rather than generalisation; the practice snapshots are the real evidence.)
