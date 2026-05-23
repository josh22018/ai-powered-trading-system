"""
Position management utilities for the Strategist agent.

Provides helpers for opening, closing, and marking-to-market virtual
positions without any real order routing.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional, Tuple

from config import get as cfg
from shared.state import EngineState, Position

# Simulated round-trip transaction cost per share (spread approximation)
TRANSACTION_COST_PER_SHARE = 0.01

POSITION_SIZE_SHARES = cfg('position', 'default_shares', 100)
_DEFAULT_SL_PCT      = cfg('position', 'sl_pct',         0.015)
_DEFAULT_TP_PCT      = cfg('position', 'tp_pct',         0.030)
_DEFAULT_TRAIL_PCT   = cfg('position', 'trail_pct',      0.010)

_TRADE_LOG_PATH = Path('trades.jsonl')


def open_position(
    state: EngineState,
    ticker: str,
    side: str,
    price: float,
    shares: int = POSITION_SIZE_SHARES,
    sl_pct: float = _DEFAULT_SL_PCT,
    tp_pct: float = _DEFAULT_TP_PCT,
    trail_pct: float = _DEFAULT_TRAIL_PCT,
) -> Optional[Position]:
    """
    Open a new virtual position with percentage-based SL/TP and a trailing stop.

    sl_pct:    Stop-loss distance as fraction of entry price (default 1.5%).
    tp_pct:    Take-profit distance as fraction of entry price (default 3.0%).
    trail_pct: Trailing-stop distance as fraction of entry price (default 1.0%).
    """
    if state.positions.get(ticker) is not None:
        return None

    cost = shares * price + shares * TRANSACTION_COST_PER_SHARE
    if state.cash < cost and side == 'LONG':
        return None   # insufficient cash

    sl_dist = price * sl_pct
    tp_dist = price * tp_pct
    if side == 'LONG':
        stop_loss   = price - sl_dist
        take_profit = price + tp_dist
    else:
        stop_loss   = price + sl_dist
        take_profit = price - tp_dist

    pos = Position(
        ticker=ticker,
        side=side,
        shares=shares,
        entry_price=price,
        current_price=price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        trailing_stop_distance=price * trail_pct,
        peak_favorable_price=price,
    )
    state.positions[ticker] = pos
    if side == 'LONG':
        state.cash -= cost
    return pos


def close_position(
    state: EngineState,
    ticker: str,
    price: float,
    reason: str = 'SIGNAL',
) -> Tuple[Optional[float], str]:
    """
    Close an existing virtual position, update cash + realized P&L, and
    append a record to the in-memory trade log and trades.jsonl file.
    """
    pos = state.positions.get(ticker)
    if pos is None:
        return None, 'No open position'

    tc   = pos.shares * TRANSACTION_COST_PER_SHARE
    sign = 1 if pos.side == 'LONG' else -1
    pnl  = sign * pos.shares * (price - pos.entry_price) - tc

    pos.realized_pnl += pnl
    state.realized_pnl_total += pnl
    pos.trade_count  += 1

    if pos.side == 'LONG':
        state.cash += pos.shares * price - tc
    else:
        state.cash += sign * pos.shares * (pos.entry_price - price) - tc

    now = time.time()
    record = {
        'ticker':       ticker,
        'side':         pos.side,
        'shares':       pos.shares,
        'entry_price':  round(pos.entry_price, 4),
        'exit_price':   round(price, 4),
        'pnl':          round(pnl, 2),
        'entry_time':   round(pos.open_time, 3),
        'exit_time':    round(now, 3),
        'hold_seconds': round(now - pos.open_time, 1),
        'reason':       reason,
    }
    state.trade_log.append(record)
    try:
        with open(_TRADE_LOG_PATH, 'a') as fh:
            fh.write(json.dumps(record) + '\n')
    except OSError:
        pass  # non-fatal; in-memory log is the source of truth

    state.positions[ticker] = None
    summary = (
        f'{ticker} {pos.side} closed @ ₹{price:.2f}  '
        f'entry=₹{pos.entry_price:.2f}  pnl=₹{pnl:+.2f}  [{reason}]'
    )
    return pnl, summary


def mark_to_market(state: EngineState, ticker: str, price: float) -> None:
    """Update unrealized P&L and trailing-stop peak for an open position."""
    pos = state.positions.get(ticker)
    if pos is None:
        return
    sign               = 1 if pos.side == 'LONG' else -1
    pos.current_price  = price
    pos.unrealized_pnl = sign * pos.shares * (price - pos.entry_price)
    # Advance peak price in the favourable direction for trailing stop
    if pos.side == 'LONG':
        pos.peak_favorable_price = max(pos.peak_favorable_price, price)
    else:
        pos.peak_favorable_price = min(pos.peak_favorable_price, price)
