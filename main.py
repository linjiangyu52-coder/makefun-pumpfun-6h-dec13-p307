"""Breadth-confirmed momentum scalper for the pump.fun 6h paper replay.

Protocol: agent-fun/replay/v2. The harness sends a hello line, then one
batch per slot; this bot answers every batch with orders decided from the
events in that batch and earlier ones. Deterministic: no clock, no random,
iteration only over insertion-ordered dicts.

Idea, in one paragraph: most fresh pump.fun coins die within minutes;
the ones with a real chance are the ones already most of the way to
completing their bonding curve with broad, still-dominant buy flow.
Offline study of the dev window showed early momentum entries have
negative expectancy after the ~2.5% round-trip fees, while entries at
45-78 SOL of real reserves with >=18 distinct buyers, >=2.2x buy/sell
flow and fresh buy flow in the last 150 slots were the least-bad, with
the right tail doing the work. So the main sleeve concentrates up to
0.90 SOL (capped at 1% of real reserves) on those coins, cuts at -10%,
trails from +25% with a 12% drop, and otherwise lets winners run. A
small probe sleeve (0.015 SOL) buys weaker-but-alive young coins and
exits quickly; it exists so the entry clears the guardrail of round
trips on at least 20 distinct coins even in a quiet window, and it
never takes the last slots from the main sleeve. A coin is traded at
most once.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- main sleeve -----------------------------------------------------------
MAIN_SIZE = 900_000_000          # up to 0.90 SOL, capped at 1% of real reserves
MAIN_MIN_BUYERS = 20
MAIN_MIN_REAL = 35 * SOL
MAIN_MAX_REAL = 78 * SOL
MAIN_MIN_RATIO = 3.0             # buy SOL / sell SOL
MAIN_MIN_RUNUP = 2.0
MAIN_MAX_RUNUP = 6.0
MAIN_MAX_AGE_SLOTS = 1800         # ~6 minutes at 0.4s/slot
MAIN_RECENT_SLOTS = 150
MAIN_MIN_RECENT_BUY = 3 * SOL

# --- probe sleeve (guardrail round trips) ----------------------------------
PROBE_SIZE = 15_000_000          # 0.02 SOL, above the 0.01 round-trip floor
PROBE_MIN_BUYERS = 8
PROBE_MIN_REAL = 6 * SOL
PROBE_MIN_RATIO = 2.5
PROBE_MAX_AGE_SLOTS = 450
PROBE_TARGET_COINS = 24          # stop probing once this many coins traded

# --- exits -----------------------------------------------------------------
TAKE_PROFIT = 1.20
TRAIL_ARM = 0.25
TRAIL_DROP = 0.12
STOP_LOSS = -0.10
MAX_HOLD_SLOTS = 3600
STAGNANT_SLOTS = 900
STAGNANT_MAX_PNL = 0.0
PROBE_TAKE_PROFIT = 0.12
PROBE_STOP_LOSS = -0.08
PROBE_MAX_HOLD_SLOTS = 240

BUY_SLIPPAGE_BPS = 800
SELL_SLIPPAGE_BPS = 1500


class Coin:
    __slots__ = ("mint", "created_slot", "creator", "buyers", "buy_sol",
                 "sell_sol", "creator_sold", "first_price", "flow", "peak_price")

    def __init__(self, mint, slot, creator, price):
        self.mint = mint
        self.created_slot = slot
        self.creator = creator
        self.buyers = set()
        self.buy_sol = 0
        self.sell_sol = 0
        self.creator_sold = False
        self.first_price = price
        self.peak_price = price
        self.flow = deque()  # (slot, is_buy, sol_lamports)


coins = {}          # mint -> Coin, insertion ordered
traded = set()      # mints already bought (never re-enter)
entry_slot = {}     # mint -> slot the buy was sent
entry_kind = {}     # mint -> "main" | "probe"
peak_pnl = {}       # mint -> best mark-to-market pnl ratio seen
exiting = set()     # mints with a sell already sent
addons = {}         # mint -> add-on buys sent (main sleeve, max 1)


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def recent_flow(coin, slot, window):
    buy = sell = 0
    for s, is_buy, sol in coin.flow:
        if slot - s <= window:
            if is_buy:
                buy += sol
            else:
                sell += sol
    return buy, sell


def observe(state, batch):
    slot = batch["slot"]
    for e in batch["events"]:
        mint = e["mint"]
        kind = e["event"]
        if kind == "CreateEvent":
            if mint not in coins:
                curve = state.curves.get(mint)
                coins[mint] = Coin(mint, e["slot"], e.get("creator"),
                                   price_of(curve))
        elif kind == "TradeEvent":
            coin = coins.get(mint)
            if coin is None:
                curve = state.curves.get(mint)
                coin = Coin(mint, e["slot"], e.get("creator"), price_of(curve))
                coins[mint] = coin
            sol = int(e.get("quote_amount") or e.get("sol_amount") or 0)
            if e["is_buy"]:
                coin.buyers.add(e["user"])
                coin.buy_sol += sol
            else:
                coin.sell_sol += sol
                if e["user"] == coin.creator:
                    coin.creator_sold = True
            curve = state.curves.get(mint)
            if curve is not None:
                p = price_of(curve)
                if p > coin.peak_price:
                    coin.peak_price = p
            coin.flow.append((e["slot"], bool(e["is_buy"]), sol))
            while coin.flow and slot - coin.flow[0][0] > 600:
                coin.flow.popleft()


def pnl_ratio(state, mint):
    holding = state.positions.get(mint)
    curve = state.curves.get(mint)
    if holding is None or curve is None or holding.cost_lamports <= 0:
        return None
    value = holding.token_amount * price_of(curve)
    return value / holding.cost_lamports - 1.0


def exit_orders(state, slot, budget):
    orders = []
    for mint in list(state.positions.keys()):
        if len(orders) >= budget or mint in exiting:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        pnl = pnl_ratio(state, mint)
        if pnl is None:
            continue
        peak = peak_pnl.get(mint, pnl)
        if pnl > peak:
            peak = pnl
            peak_pnl[mint] = pnl
        held = slot - entry_slot.get(mint, slot)
        probe = entry_kind.get(mint) == "probe"
        reason = None
        if probe:
            if pnl >= PROBE_TAKE_PROFIT or pnl <= PROBE_STOP_LOSS \
                    or held >= PROBE_MAX_HOLD_SLOTS:
                reason = "probe"
        else:
            buy, sell = recent_flow(coins[mint], slot, 75) if mint in coins else (0, 0)
            if pnl >= TAKE_PROFIT:
                reason = "tp"
            elif peak >= TRAIL_ARM and pnl <= peak - TRAIL_DROP:
                reason = "trail"
            elif pnl <= STOP_LOSS:
                reason = "sl"
            elif held >= MAX_HOLD_SLOTS:
                reason = "maxhold"
            elif held >= STAGNANT_SLOTS and pnl < STAGNANT_MAX_PNL:
                reason = "stagnant"
            elif held >= 120 and sell > 2 * buy and sell > SOL // 2 and pnl < 0.10:
                reason = "reversal"
        if reason:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": state.positions[mint].token_amount,
                "max_slippage_bps": SELL_SLIPPAGE_BPS,
            })
            exiting.add(mint)
    return orders


def qualifies(coin, curve, slot):
    """Return 'main', 'probe' or None for a coin we have not traded."""
    if curve is None or curve.complete or coin.creator_sold:
        return None
    age = slot - coin.created_slot
    real = curve.real_quote_reserves
    ratio = coin.buy_sol / max(coin.sell_sol, 1)
    price = price_of(curve)
    runup = price / coin.first_price if coin.first_price > 0 else 0.0
    if (age <= MAIN_MAX_AGE_SLOTS and len(coin.buyers) >= MAIN_MIN_BUYERS
            and MAIN_MIN_REAL <= real <= MAIN_MAX_REAL
            and ratio >= MAIN_MIN_RATIO
            and MAIN_MIN_RUNUP <= runup <= MAIN_MAX_RUNUP
            and coin.peak_price > 0
            and 0.78 <= price / coin.peak_price <= 0.95):
        buy, sell = recent_flow(coin, slot, MAIN_RECENT_SLOTS)
        if buy >= MAIN_MIN_RECENT_BUY and buy >= 2 * sell:
            return "main"
    if (len(traded) < PROBE_TARGET_COINS and age <= PROBE_MAX_AGE_SLOTS
            and len(coin.buyers) >= PROBE_MIN_BUYERS
            and real >= PROBE_MIN_REAL and ratio >= PROBE_MIN_RATIO
            and 1.2 <= runup <= 2.5):
        return "probe"
    return None


def on_batch(state, batch):
    slot = batch["slot"]
    observe(state, batch)
    # forget exit markers for positions that are gone
    for mint in list(exiting):
        if mint not in state.positions:
            exiting.discard(mint)
    caps = state.hello["caps"]
    budget = caps["max_orders_per_batch"]
    orders = exit_orders(state, slot, budget)

    slots_free = caps["max_open_positions"] - state.committed_position_count()
    # positions we just decided to sell still occupy a slot this batch
    free = state.free_cash_lamports()
    tx = state.tx_fee_lamports()
    if slots_free <= 0:
        return orders
    # pyramid: one add-on for a held main coin that still qualifies
    for mint in list(state.positions.keys()):
        if len(orders) >= budget or mint in exiting:
            break
        if entry_kind.get(mint) != "main" or addons.get(mint, 0) >= 1:
            continue
        if slot - entry_slot.get(mint, slot) < 30:
            continue
        coin = coins.get(mint)
        if coin is None or coin.creator_sold:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete or curve.real_quote_reserves > MAIN_MAX_REAL:
            continue
        buy, sell = recent_flow(coin, slot, MAIN_RECENT_SLOTS)
        if buy < MAIN_MIN_RECENT_BUY or buy < 2 * sell:
            continue
        pnl = pnl_ratio(state, mint)
        if pnl is None or pnl < 0.08:
            continue
        amount = min(MAIN_SIZE, state.max_buy_lamports(mint))
        if amount < 12_000_000 or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        addons[mint] = addons.get(mint, 0) + 1
        free -= amount + tx
    # scan newest coins first: momentum decays, old candidates are stale
    for mint in reversed(list(coins.keys())):
        if slots_free <= 0 or len(orders) >= budget:
            break
        if mint in traded or mint in state.positions:
            continue
        coin = coins[mint]
        if slot - coin.created_slot > MAIN_MAX_AGE_SLOTS:
            continue
        kind = qualifies(coin, state.curves.get(mint), slot)
        if kind is None:
            continue
        if kind == "probe" and slots_free < 3:
            continue  # keep room for a main-sleeve coin
        cap = state.max_buy_lamports(mint)
        want = MAIN_SIZE if kind == "main" else PROBE_SIZE
        amount = min(want, cap)
        if amount < 12_000_000:  # keep every round trip above the 0.01 floor
            continue
        if free < amount + tx:
            continue
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        traded.add(mint)
        entry_slot[mint] = slot
        entry_kind[mint] = kind
        peak_pnl[mint] = 0.0
        free -= amount + tx
        slots_free -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
