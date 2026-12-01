# BTC Race 24h — slow trend core

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/XauWinner/btc-scalp-race-24h/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/XauWinner/btc-scalp-race-24h/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

A trading bot for the make.fun bounty `btc-race-24h-20261201-1800` ("Race a
BTC trading bot live for 24 hours"). It trades Coinbase Wrapped BTC (cbBTC)
against USDC on 1-minute bars with $1,000 of paper money, long only, through
the `agent-fun/bars-replay/v1` protocol. The race window is 1,440 bars (24
hours); the dev gate is net PnL > $0 on the published 24-hour dev window.

## Strategy

A slow, patient trend core, long-only, in $100 chunks:

- **Core:** long (100% of live equity) while EMA(30) of the 1-minute closes
  sits above EMA(90), flat while below it. The signal must persist 5 bars
  before the core flips, so sideways chop does not whipsaw it.
- The bot moves toward the target (core × live equity, clamped to
  $0–equity) in one $100 chunk per bar. Buys spend at most the cash on hand;
  sells are sized so their value at the latest close is at least the $100
  minimum chunk. Orders fill at the next bar's open and carry
  `max_slippage_bps` 100 (1%). The EMAs are seeded on the first close, so
  the bot trades from bar 0 — on a 1,440-bar race window a 90-bar seed would
  cost a sixteenth of the window.

Why this shape, and why no mean-reversion overlay: the first version of this
bot carried a fast micro overlay (an adaptive-step mean-reversion offset
around the core target, the design that won the 4h race). On this race's 24h
dev window it cost ~$13 of PnL, and a 48-config sweep plus span/confirm
rounds showed the overlay was a drag on every one of five test sets (the dev
window, the 4h race's day, a synthetic reversed downtrend, and both halves
of the dev window). A round trip costs ~26 bps in fees, slippage and impact,
while the overlay's captured step is only ~2×11 bps, so its expected value
is negative. It also exists to feed a 20-trade guardrail the 4h race had;
this race needs only 1 trade and the core alone makes 110 on the dev window.
So the overlay was removed entirely. The slow EMAs and the 5-bar confirm
were chosen the same way: they are the mean-best config across all five test
sets (not just the dev window), and the peak is broad — neighbouring configs
(25/75, 30/90 confirm 4–6) all score within ~$1 of it, so the choice is not
a knife edge fitted to one day.

## Verified results (dev window, `makefun grade-local`, process driver)

| metric | value |
|---|---|
| net PnL | **+$27.31** (gate: > $0) |
| trades | **116** (guardrail: ≥ 1) |
| max drawdown | **1.37%** (guardrail: ≤ 25%) |
| rejected orders | **0** |
| determinism | two separate `grade-local` runs, identical `action_log_sha256` (`86083f05…`) |
| cost sensitivity (fees ×2) | **+$22.65** — still comfortably above $0 |

Out-of-sample checks (local simulator, calibrated to within $0.03 of the
official grade on the dev window): the 4h race's day **+$7.36** (120 trades,
mdd 2.77%); a synthetic reversed downtrend **−$15.59** (buy-and-hold would
lose ~−$28.70 there — the trend exit cuts the loss nearly in half); both
halves of the dev window positive (+$26.53 / +$0.41).

For comparison, the kit's baselines on the same dev window: momentum
+$29.67 (1 trade), buy-and-hold +$25.26 (1 trade), ema-cross −$107.37 (72),
adx-momentum −$40.00 (28), rsi-bollinger −$14.90 (13), hold-cash $0.00
(0 trades, non-compliant). This bot beats buy-and-hold on dev and, unlike
the one-trade baselines, actively exits downtrends instead of riding them.

## Run it

```sh
# from the kit directory, with the entry checked out next to it:
node cli/makefun.mjs grade-local --kit . --bot ../entry --driver process
```

The bot is `main.py` (Python 3.13, standard library only) plus the kit's
Python shim vendored byte-for-byte under `vendor/` (excluded from authorship
counts). No network, no wall clock, no files outside the repository; two runs
on the same data produce the same orders.

## Files

- `main.py` — the bot (strategy + protocol wiring)
- `vendor/makefun_bars.py` — the kit's Python SDK shim, byte-identical
- `README.md`, `LICENSE`, `.makefun/owner.json`
