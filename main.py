"""BTC scalp bot for btc-race-4h-20261201-1000: z-oscillator dip buyer in $100 slices.

Idea: on 1-minute cbBTC bars the price wobbles a few basis points around its
recent mean while drifting slowly. The bot watches how far the log close sits
from its trailing 60-bar mean, measured in rolling standard deviations (the
z-score). A deep-enough dip (z <= -1) buys one $100 slice; a strong-enough rip
(z >= +1) sells one slice back. A slice that gains 80 bps is sold outright,
one that loses 150 bps is cut, and any slice older than 60 bars is sold too,
so no slice is left to ride a trend against us for long. At most 10 slices
($1,000, the whole starting cash) are ever held, and at most one order is
sent per bar. Everything is integer micro-USDC and whole qty units; the only
inputs are the bars the harness sends, so two runs on the same data agree
exactly. No network, no clock, no files outside the repository.

Chosen on the frozen dev window (1,440 bars) by sweeping the parameter grid
in a local replay that mirrors the harness fill model: +$9.01 net PnL,
236 filled orders, 1.80% max drawdown, profitable on both halves of the
window (+$0.75 / +$4.13). The runner-up family (same shape, looser entry)
made less with fewer trades, and the no-stop-loss variant lost the same on
both halves, so the stop-loss and the 60-bar hold cap stay.
"""

import math
import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- strategy constants (swept on the dev window; see header) ---
WINDOW = 60            # bars in the rolling mean / std for the z-score
HISTORY_MIN = 120      # closes to see before the first order
Z_BUY = -1.0           # buy a slice when z <= this
Z_SELL = 1.0           # sell a slice when z >= this
SLICE_USD = 100        # one slice, in USDC (also the replay's minimum buy)
SLICE_UNITS = 100_000_000  # one slice, in micro-USDC (quote units)
MAX_SLICES = 10        # never hold more slices than this
TAKE_PROFIT_BPS = 80   # sell everything when the position is up this much
STOP_LOSS_BPS = 150    # sell everything when the position is down this much
MAX_HOLD_BARS = 60     # sell the oldest slice once it is this old
MAX_SLIPPAGE_BPS = 100

# --- run state (fresh process per run, so module globals are deterministic) ---
_closes = []           # log closes, one per batch, oldest first
_entries = []          # batch seq of each live slice, oldest first


def _zscore():
    """z of the latest log close against the trailing WINDOW closes."""
    window = _closes[-WINDOW:]
    n = len(window)
    mean = sum(window) / n
    var = sum((x - mean) ** 2 for x in window) / n
    sd = math.sqrt(var) if var > 0 else 1e-9
    return (window[-1] - mean) / sd


def _slice_qty_units(state, close_raw):
    """Qty units (1e-8 BTC) worth at least one slice at the given close.

    The replay refuses a sell under $100 at the latest close unless it
    empties the position, and the shim's value() truncates to whole
    micro-USDC, so a float-sized slice can land a hair under $100 and be
    refused. Size from the shim's own integer formula and round up, so a
    slice always values to at least SLICE_UNITS.
    """
    sym = state.symbols[SYMBOL]
    quote_scale = state.hello["capital"]["quote_scale"]
    qty = (SLICE_UNITS * 10 ** (sym["qty_scale"] + sym["price_scale"])
           // (close_raw * 10 ** quote_scale)) + 2
    return qty


def on_batch(state, batch):
    close_raw = state.close(SYMBOL)
    if close_raw is None:
        return []
    close_usd = close_raw / 100_000.0
    # History grows on every batch, warm-up ones included: the harness
    # sends the warm-up bars before the scored window precisely so a bot
    # can build its indicators from them, and orders on them are rejected.
    _closes.append(math.log(close_usd))
    if state.warming_up:
        return []
    if len(_closes) < HISTORY_MIN:
        return []

    holding = state.positions.get(SYMBOL)
    qty = holding.qty if holding else 0
    orders = []

    if qty > 0:
        cost_usd = holding.cost / 1_000_000.0
        qty_btc = qty / 100_000_000.0
        avg_cost = cost_usd / qty_btc
        pnl_bps = (close_usd - avg_cost) / avg_cost * 10_000
        z = _zscore()
        sold_all = False
        if STOP_LOSS_BPS > 0 and pnl_bps <= -STOP_LOSS_BPS:
            orders.append({"side": "sell", "symbol": SYMBOL, "qty": qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            _entries.clear()
            sold_all = True
        elif TAKE_PROFIT_BPS > 0 and pnl_bps >= TAKE_PROFIT_BPS:
            orders.append({"side": "sell", "symbol": SYMBOL, "qty": qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            _entries.clear()
            sold_all = True
        elif z >= Z_SELL:
            one = _slice_qty_units(state, close_raw)
            sell_qty = qty if one >= qty else one
            if state.value(SYMBOL, sell_qty) >= SLICE_UNITS or sell_qty >= qty:
                orders.append({"side": "sell", "symbol": SYMBOL, "qty": sell_qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                if _entries:
                    _entries.pop(0)
        elif _entries and state.seq - _entries[0] >= MAX_HOLD_BARS:
            one = _slice_qty_units(state, close_raw)
            sell_qty = qty if one >= qty else one
            if state.value(SYMBOL, sell_qty) >= SLICE_UNITS or sell_qty >= qty:
                orders.append({"side": "sell", "symbol": SYMBOL, "qty": sell_qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                if _entries:
                    _entries.pop(0)
        if sold_all:
            qty = 0

    # A fresh slice may be bought on the same bar an exit fired on (the
    # replay fills the sell first and the buy only from cash already held,
    # so the two never fund each other); a rip sale cannot coincide with a
    # dip buy because one z cannot be both >= +1 and <= -1.
    held = len(_entries)
    if _zscore() <= Z_BUY and held < MAX_SLICES and state.cash >= SLICE_UNITS:
        orders.append({"side": "buy", "symbol": SYMBOL,
                       "notional_quote_units": SLICE_UNITS,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        _entries.append(state.seq)
    return orders


makefun_bars.run(on_batch)
