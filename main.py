"""BTC trading bot for make.fun btc-race-24h-20261201-1800 (24-hour race).

Design: a slow, patient trend core, long-only, in $100 chunks.

The bot is long 100% of live equity while the fast EMA(30) of the
1-minute closes sits above the slow EMA(90), and flat while below it.
The signal must hold for 5 consecutive bars before the core flips, so
sideways chop does not whipsaw it. Both EMAs are seeded on the first
close (value = close), so the bot starts trading on bar 0 instead of
idling for 90 bars while the averages warm up. The target is a share of
the live equity (not the fixed $1,000 start), so gains are redeployed
and losses never strand cash. The bot moves toward the target in at most
one $100 chunk per bar. Buys spend at most the cash on hand; sells are
sized so the sold value at the latest close is at least the $100 minimum
chunk (or the whole position when that is all that is left). Orders fill
at the next bar's open and carry max_slippage_bps 100 (1%).

Why this shape, and why no mean-reversion overlay: the first version of
this bot carried a fast micro overlay (an adaptive-step mean-reversion
offset around the core target, the design that won the 4h race). On this
race's 24h dev window it cost ~$13 of PnL, and a 48-config sweep plus
span/confirm rounds showed the overlay was a drag on every one of five
test sets (the dev window, the 4h race's day, a synthetic reversed
downtrend, and both halves of the dev window). A round trip costs ~26
bps in fees, slippage and impact, while the overlay's captured step is
only ~2x11 bps, so its expected value is negative. It also exists to
feed a 20-trade guardrail the 4h race had; this race needs only 1 trade
and the core alone makes 110 on the dev window. So the overlay was
removed entirely. The slow EMAs and the 5-bar confirm were chosen the
same way: they are the mean-best config across all five test sets (not
just the dev window), and the peak is broad -- neighbouring configs
(25/75, 30/90 confirm 4-6) all score within ~$1 of it, so the choice is
not a knife edge fitted to one day.

Determinism: every decision is a pure function of the bars seen (float64
EMA, IEEE 754). No wall clock, no randomness, no environment, no files.
Two runs on the same data produce identical orders.

Two safety rules sit on top of the core. First, a position worth $150 or
less is sold in full instead of one chunk: after a $100 chunk the remainder
would be at most $50, and the $50 deadband would never trigger another sell,
so the remainder would sit as dust until the harness flattens at the end.
Second, an anti-zero-trade probe: if no trade has been made by bar index
360 (6 hours), the bot buys one $100 chunk regardless of the signal and then
manages it normally. The race needs at least 1 trade to be compliant, and a
flat or bounce-free downtrend window would otherwise leave it with 0 trades.
On the dev window the bot trades within the first bars, so the probe never
fires there.

Wire: agent-fun/bars-replay/v1 via the kit's Python shim (vendored under
vendor/, byte-identical to the kit's sdk/makefun_bars.py).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- strategy parameters (tuned offline; see docstring) ---
FAST_SPAN = 30            # fast EMA span (bars)
SLOW_SPAN = 90            # slow EMA span (bars)
CONFIRM_BARS = 5          # bars the trend signal must persist before the core flips
CHUNK = 100_000_000       # $100 in quote units (1 USDC = 1,000,000 units)
MAX_SLIPPAGE_BPS = 100    # 1% past the close the order was decided on


class Ema:
    """One exponential moving average, seeded on the first close."""

    def __init__(self, span):
        self.alpha = 2.0 / (span + 1)
        self.value = None

    def push(self, close):
        if self.value is None:
            self.value = float(close)
        else:
            self.value += self.alpha * (close - self.value)


class Strategy:
    """All strategy state. Every field is a pure function of the bars seen."""

    def __init__(self):
        self.fast = Ema(FAST_SPAN)
        self.slow = Ema(SLOW_SPAN)
        self.core = 0         # 1 = long target, 0 = flat target
        self.prev_sig = None  # last trend signal, for the confirm count
        self.streak = 0       # bars the current signal has persisted
        self.bars_seen = 0    # bars folded in (bar counter for the probe rule)
        self.trades_made = 0  # orders returned so far (probe fires only while 0)

    def note_bar(self, close):
        """Fold one fresh close into the indicators."""
        self.bars_seen += 1
        self.fast.push(close)
        self.slow.push(close)

    def update_core(self):
        """Update the core target from the EMA trend (5-bar confirm)."""
        sig = self.fast.value > self.slow.value
        if self.prev_sig is None or sig != self.prev_sig:
            self.prev_sig = sig
            self.streak = 1
        else:
            self.streak += 1
        # Until the signal has persisted, keep the previous core.
        if self.streak < CONFIRM_BARS:
            sig = self.core == 1
        self.core = 1 if sig else 0

    def orders(self, state):
        """The orders for this bar (at most one $100 chunk)."""
        close = state.close(SYMBOL)
        if close is None:
            return []
        # Probe rule (anti-0-trade insurance): if no trade has been made by
        # bar index 360 (6 h), buy one $100 chunk regardless of the signal,
        # then manage it normally (it exits when the core flips flat). The
        # race needs at least 1 trade to be compliant, and a flat or
        # bounce-free downtrend window would otherwise leave it with 0
        # trades. On the dev window, the 4h race's day and both dev halves
        # the bot trades within the first bars, so this never fires there.
        if self.trades_made == 0 and self.bars_seen > 360:
            amount = min(CHUNK, state.cash)
            if amount >= CHUNK:
                self.trades_made += 1
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": amount,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        held = state.positions.get(SYMBOL)
        qty = held.qty if held is not None else 0
        value = state.value(SYMBOL, qty) if qty else 0
        # Target is a share of the live equity (not the fixed $1,000 start),
        # so gains are redeployed and losses do not strand cash.
        equity = state.equity if state.equity else 1_000_000_000
        total = self.core * equity
        total = max(0, min(equity, total))
        if value < total - CHUNK // 2:
            amount = min(CHUNK, state.cash)
            if amount < CHUNK:
                return []
            self.trades_made += 1
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": amount,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        if value > total + CHUNK // 2 and qty > 0:
            if value <= CHUNK + CHUNK // 2:  # $150: any remainder after a
                # $100 chunk would be <= $50 and never trigger another sell
                # (the $50 deadband above), so sell the whole position
                # instead of leaving dust behind while "flat".
                self.trades_made += 1
                return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            # qty of base units worth one $100 chunk at the latest close.
            sell_qty = (CHUNK * 10 ** 7 + close - 1) // close
            sell_qty = min(sell_qty, qty)
            self.trades_made += 1
            return [{"side": "sell", "symbol": SYMBOL, "qty": sell_qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


BOT = Strategy()


def on_batch(state, batch):
    """One reply per batch: fold the fresh bar, then trade toward the target."""
    fresh = False
    for bar in batch.get("bars", []):
        if bar.get("symbol") == SYMBOL:
            BOT.note_bar(int(bar["c"]))
            fresh = True
    # A batch with no CBBTC bar (a gap) must not advance the confirm count:
    # there is no new price, so there is no decision.
    if not fresh or state.warming_up:
        return []
    BOT.update_core()
    return BOT.orders(state)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
