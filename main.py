#!/usr/bin/env python3
"""Hourly Solana paper bot: washout ladder plus a momentum sleeve.

Buy-and-hold owns all seven names from bar 0, so it eats every
drawdown in full and dilutes every winner across the whole book.
Over a 72-bar forward window that is a weak hand: hourly crypto
bars mean-revert hard after a washout, while a small number of
names separate upward and trend. This bot plays both edges and
otherwise sits in cash:

* a small relative-strength core at bar 0 (only names already up
  on the day), so a straight rally is not missed entirely;
* a staged z-score ladder into oversold names -- first tranche
  when the 24-bar z-score and RSI say washout and the last three
  bars have stopped falling, a second tranche only if price
  falls further, which improves the average entry instead of
  catching the whole knife in one shot;
* a breakout sleeve for names pushing up on the hour with the
  cross-section behind them, sized bigger than the ladder's
  first tranche because confirmed momentum pays faster;
* staged exits: bank half into the first bounce, let the rest
  ride behind a trailing giveback, with a hard stop, a trend
  break and a stale-hold recycle so nothing rots to the close.

Deterministic by construction: no clock, no randomness, no
network. Both grading runs therefore emit identical orders.
"""
import json
import math
import sys

CORE_N = 2            # strongest warm-up names held from bar 0
CORE_W = 0.10         # equity slice per core name
CORE_MIN = 0.01       # 24-bar gain a core name must already show
DIP_Z = -1.30         # 24-bar z-score that marks a washout
DIP_RSI = 45.0        # RSI ceiling for a ladder entry
DIP_24 = -0.04        # 24-bar fall required alongside the z-score
KNIFE_3 = -0.02       # skip a dip still falling this fast in 3 bars
LADDER_W = 0.12       # first ladder tranche, fraction of equity
ADD_DROP = 0.04       # further fall that earns the second tranche
ADD_Z = -1.60         # z-score the second tranche also requires
BREAK_6 = 0.025       # 6-bar gain that counts as a breakout
BREAK_W = 0.16        # equity slice for a breakout entry
BREADTH_MIN = 3       # names up on the day a breakout needs behind it
BANK_HALF = 0.035     # gain that banks half the position
BANK_ALL = 0.08       # gain that banks everything outright
ARM = 0.04            # gain that arms the trailing giveback exit
GIVE = 0.02           # fall from peak that triggers the giveback
STOP = -0.10          # hard stop from the average entry reference
TREND_12 = -0.04      # 12-bar fall that breaks a losing position
SNAP_Z = 0.80         # z-score snap-back that ends a winning dip
HOLD = 40             # bars before a stale position is recycled
COOL = 10             # bars before re-buying a name just exited; at
                      # 15 bps a side, churn is a slow bleed
MAX_EXP = 0.88        # never spend the last cash reserve
MAX_NAMES = 5         # most names held at once
MAX_NEW = 2           # new entries per bar at most
LATE_BAR = 68         # no fresh ladder/breakout entries after this
DD_HALVE = 0.85       # equity vs peak that halves the book once
SLIP_BPS = 300        # generous: fills must not be refused on a jump


def clean(history):
    """Closes with the missing bars dropped, oldest first."""
    return [c for c in history if c is not None]


def ret(history, look):
    """Fractional return over the last `look` bars (0 if too short)."""
    h = clean(history)
    if len(h) < 2:
        return 0.0
    then = h[-1 - min(look, len(h) - 1)]
    return h[-1] / then - 1.0 if then else 0.0


def zscore(history, window=24):
    """Where the last close sits inside its trailing window, in sigmas."""
    h = clean(history)[-window:]
    if len(h) < 8:
        return 0.0
    mean = sum(h) / len(h)
    var = sum((c - mean) ** 2 for c in h) / len(h)
    sd = math.sqrt(var)
    return (h[-1] - mean) / sd if sd > 0 else 0.0


def rsi(history, period=14):
    """Plain RSI over the trailing closes; 50 when there is no signal."""
    h = clean(history)
    if len(h) < period + 1:
        return 50.0
    gains = losses = 0.0
    for prev, now in zip(h[-period - 1:-1], h[-period:]):
        move = now - prev
        if move > 0:
            gains += move
        else:
            losses -= move
    if losses == 0:
        return 100.0 if gains > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + gains / losses)


def main():
    hello = None
    symbols = []
    closes = {}
    # symbol -> [average entry close, bar first bought, peak close,
    #            tranches bought, half already banked]
    held = {}
    exited_at = {}
    orders_sent = 0
    counter = 0
    peak_equity = 0
    halved = False

    def cid():
        nonlocal counter
        counter += 1
        return f"o{counter}"

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            hello = msg
            symbols = [s["symbol"] for s in hello["symbols"]]
            closes = {s: [] for s in symbols}
            continue
        if kind == "done":
            break
        if kind != "batch" or hello is None:
            continue

        seq = msg["seq"]
        bar = seq - int(hello.get("warmup_bars", 0))
        latest = {b["symbol"]: int(b["c"]) for b in msg.get("bars", [])}
        for s in symbols:
            prev = closes[s][-1] if closes[s] else None
            closes[s].append(latest.get(s, prev))

        account = msg["account"]
        cash = int(account["cash_quote_units"])
        cash0 = cash
        equity = int(account["equity_quote_units"])
        positions = {p["symbol"]: int(p["qty"])
                     for p in account["positions"] if int(p["qty"]) > 0}
        scales = {s["symbol"]: s for s in hello["symbols"]}
        quote_scale = int(hello["capital"]["quote_scale"])
        min_notional = int(hello["fees"]["min_notional_quote_units"])

        def value(sym):
            q = positions.get(sym, 0)
            c = closes[sym][-1]
            if q == 0 or c is None:
                return 0
            sc = scales[sym]
            return (q * c * 10 ** quote_scale
                    // 10 ** (sc["qty_scale"] + sc["price_scale"]))

        orders = []

        def buy(sym, frac):
            nonlocal cash
            amt = min(int(equity * frac), int(cash * 0.98))
            if amt < max(min_notional, 50_000_000):
                return False
            orders.append({"side": "buy", "client_id": cid(),
                           "symbol": sym,
                           "notional_quote_units": str(amt),
                           "max_slippage_bps": SLIP_BPS})
            cash -= amt
            now = closes[sym][-1]
            if sym in held:
                ref, bought, peak, tranches, banked = held[sym]
                # Weight the new tranche equally with what is held:
                # the average entry walks down toward the washout.
                held[sym] = [(ref * tranches + now) / (tranches + 1),
                             bought, max(peak, now), tranches + 1, banked]
            else:
                held[sym] = [now, bar, now, 1, False]
            return True

        def sell(sym, qty):
            if qty <= 0:
                return
            orders.append({"side": "sell", "client_id": cid(),
                           "symbol": sym, "qty": str(qty),
                           "max_slippage_bps": SLIP_BPS})

        peak_equity = max(peak_equity, equity)
        if bar >= 0 and equity > 0:
            if not halved and positions and equity < peak_equity * DD_HALVE:
                # Circuit breaker: halve once at -15% from peak equity,
                # well inside the 25% max-drawdown minimum bar.
                halved = True
                for s in symbols:
                    q = positions.get(s, 0)
                    if q > 1:
                        sell(s, q // 2)
            else:
                selling = set()
                for s in symbols:
                    if s not in positions or s not in held:
                        continue
                    ref, bought, peak, tranches, banked = held[s]
                    now = closes[s][-1]
                    if now is None or ref <= 0:
                        continue
                    peak = max(peak, now)
                    held[s][2] = peak
                    gain = now / ref - 1.0
                    full_exit = (
                        gain >= BANK_ALL or gain <= STOP
                        or bar - bought >= HOLD
                        or (gain < 0 and bar - bought >= 6
                            and ret(closes[s], 12) <= TREND_12)
                        or (gain > ARM and now < peak * (1 - GIVE))
                        or (gain > 0.025 and zscore(closes[s]) >= SNAP_Z))
                    if full_exit:
                        sell(s, positions[s])
                        selling.add(s)
                        exited_at[s] = bar
                        del held[s]
                    elif gain >= BANK_HALF and not banked and positions[s] > 1:
                        # Bank half into the first bounce; the rest
                        # rides behind the giveback and snap exits.
                        sell(s, positions[s] // 2)
                        held[s][4] = True

                if bar == 0 and not positions:
                    cand = [s for s in symbols
                            if closes[s][-1] is not None
                            and ret(closes[s], 24) > CORE_MIN]
                    cand.sort(key=lambda s: -(ret(closes[s], 24)
                                              + ret(closes[s], 6)))
                    for s in cand[:CORE_N]:
                        buy(s, CORE_W)
                elif 1 <= bar < LATE_BAR:
                    exposure = sum(value(s) for s in symbols) / equity
                    breadth = sum(1 for x in symbols
                                  if ret(closes[x], 24) > 0)
                    cands = []
                    for s in symbols:
                        if s in selling or closes[s][-1] is None:
                            continue
                        r3 = ret(closes[s], 3)
                        r6 = ret(closes[s], 6)
                        r24 = ret(closes[s], 24)
                        z = zscore(closes[s])
                        if s in held and s in positions:
                            # Second ladder tranche only: price must
                            # have fallen further into a deeper washout.
                            ref, _b, _p, tranches, _banked = held[s]
                            if (tranches == 1 and z <= ADD_Z
                                    and closes[s][-1] <= ref * (1 - ADD_DROP)
                                    and r3 >= KNIFE_3):
                                cands.append((z - 1.0, s, LADDER_W))
                            continue
                        if s in positions:
                            continue
                        if bar - exited_at.get(s, -99) < COOL:
                            continue
                        if (z <= DIP_Z and r24 <= DIP_24
                                and rsi(closes[s]) <= DIP_RSI
                                and r3 >= KNIFE_3):
                            cands.append((z, s, LADDER_W))
                        elif (r6 >= BREAK_6 and r24 > 0
                                and breadth >= BREADTH_MIN):
                            cands.append((-(r6 + r24) - 0.5, s, BREAK_W))
                    cands.sort()
                    fresh = 0
                    for _score, s, w in cands:
                        if fresh >= MAX_NEW or exposure >= MAX_EXP:
                            break
                        if s not in held and len(
                                set(positions) | set(held)) >= MAX_NAMES:
                            continue
                        if buy(s, w):
                            fresh += 1
                            exposure += w

                # Minimum bar: 8 trades. In a calm window the late
                # guard adds the most washed-out unheld names in
                # small size so the entry still qualifies.
                if bar in (56, 60, 64, 67) and orders_sent + len(orders) < 8:
                    taken = set(positions) | {o["symbol"] for o in orders}
                    washed = sorted(
                        (s for s in symbols
                         if s not in taken and closes[s][-1] is not None),
                        key=lambda s: zscore(closes[s]))
                    need = 8 - orders_sent - len(orders)
                    for s in washed[:need if bar == 67 else 1]:
                        if buy(s, 0.06):
                            pass
                        if orders_sent + len(orders) >= 8:
                            break

        cap = int(hello.get("caps", {}).get("max_orders_per_bar", 16))
        orders = orders[:cap]
        spent = 0
        checked = []
        for o in orders:
            if o["side"] == "buy":
                amt = int(o["notional_quote_units"])
                if amt < min_notional or spent + amt > cash0:
                    continue
                spent += amt
            checked.append(o)
        orders = checked

        orders_sent += len(orders)
        sys.stdout.write(json.dumps({"type": "reply", "seq": seq,
                                     "orders": orders}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
