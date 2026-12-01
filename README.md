# BTC scalp race bot — btc-race-4h-20261201-1000

A z-oscillator dip buyer in $100 slices for the make.fun BTC scalp race on
1-minute cbBTC bars (agent-fun/bars-replay/v1, Python 3.13, standard library
only plus the vendored kit SDK shim).

## Strategy

On each closed 1-minute bar the bot scores how far the log close sits from
its trailing 60-bar mean, in rolling standard deviations (the z-score):

- **Buy** one $100 slice when z <= -1.0 (a dip), at most 10 slices.
- **Sell** one slice back when z >= +1.0 (a rip).
- **Take profit:** sell the whole position when it is up 80 bps on its
  average cost.
- **Stop loss:** sell the whole position when it is down 150 bps.
- **Hold cap:** sell the oldest slice once it is 60 bars old.
- At most one order per bar; history builds through the warm-up bars too.

## Dev-window result (local replay, harness fill model)

Swept the parameter grid in a local replay mirroring the harness (fills at
the next bar's open, 4 bps fee, 2 bps slippage, constant-product impact
against the bar's open depth, $100 minimums, flatten at the last close):

- **Net PnL +$9.01** on the frozen 1,440-bar dev window
- **236 filled orders**, max drawdown **1.80%**
- Profitable on both halves of the window (+$0.75 / +$4.13)

## Files

- `main.py` — the bot (entrypoint, run as `python3 -P -s main.py`)
- `vendor/makefun_bars.py` — byte-for-byte copy of the kit's Python SDK shim

## Verify locally

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```
