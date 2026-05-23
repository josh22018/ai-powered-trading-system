"""
Strategist agent — async coroutine that converts Oracle signals and 
Reinforcement Learning (RL) inferences into position actions.

Neuro-Symbolic Architecture:
  1. Neuro Layer (PPO/ONNX): Decides optimal Buy/Sell/Hold based on LOB state.
  2. Symbolic Layer (Rules): Enforces stop-loss, emergency halts, and oracle exit confirmations.
"""

import asyncio
import logging
import os
import onnxruntime as ort
import numpy as np

from agents.strategist.position import (
    POSITION_SIZE_SHARES,
    close_position,
    mark_to_market,
    open_position,
)
from agents.guardian.risk import MIN_CONFIDENCE
from agents.execution.upstox_executor import UpstoxExecutor
from shared.state import EngineState

log = logging.getLogger(__name__)


class StrategistAgent:
    def __init__(
        self,
        state: EngineState,
        poll_interval: float = 0.7,
    ) -> None:
        self._state         = state
        self._poll_interval = poll_interval

        # Live Execution hook
        self.live_executor = UpstoxExecutor()

        # RL Model Hook (Neuro Layer)
        onnx_path = "models/strategist.onnx"
        if os.path.exists(onnx_path):
            self._ort_session = ort.InferenceSession(onnx_path)
            log.info(f"Strategist loaded ONNX model from {onnx_path}")
        else:
            self._ort_session = None
            log.warning(f"No ONNX model found at {onnx_path}, falling back to rule-based.")

    def _kelly_shares(self) -> int:
        """
        Half-Kelly position sizing based on recent trade history.
        Falls back to POSITION_SIZE_SHARES until 10+ trades are logged.
        """
        trades = list(self._state.trade_log)[-50:]
        if len(trades) < 10:
            return POSITION_SIZE_SHARES
        pnls   = [t['pnl'] for t in trades]
        wins   = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        if not wins or not losses:
            return POSITION_SIZE_SHARES
        p       = len(wins) / len(pnls)
        avg_win = sum(wins) / len(wins)
        avg_loss = abs(sum(losses) / len(losses))
        b       = avg_win / avg_loss
        kelly   = (p * b - (1 - p)) / b
        half_k  = max(0.25, min(2.0, kelly / 2))
        return max(10, int(POSITION_SIZE_SHARES * half_k))

    async def run(self) -> None:
        log.info('Strategist agent started.')
        self._state.emit('strategist', 'Agent started.')

        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                log.info('Strategist agent cancelled.')
                self._state.emit('strategist', 'Agent stopped.')
                return
            except Exception as exc:
                log.warning('Strategist tick error: %s', exc)
            await asyncio.sleep(self._poll_interval)

    async def _tick(self) -> None:
        """Evaluate all tickers using the Neuro-Symbolic blend."""
        async with self._state.lock_signals:
            signals = dict(self._state.signals)

        async with self._state.lock_indicators:
            indicators = dict(self._state.indicators)

        if not signals:
            return

        async with self._state.lock_positions:
            for ticker, sig in signals.items():
                ind = indicators.get(ticker)
                if ind is None:
                    continue

                mid   = ind.mid_price
                pos   = self._state.positions.get(ticker)
                risk  = self._state.risk.get(ticker)
                halted = risk.halted if risk else False

                # Mark-to-market all open positions
                mark_to_market(self._state, ticker, mid)
                pos = self._state.positions.get(ticker)

                # 1. Neuro Layer: RL Inference
                rl_action = 0 # Default HOLD
                if self._ort_session and ind:
                    sent = self._state.sentiment.get(ticker, 0.0)
                    mom_norm = (ind.momentum / mid) * 100 if mid > 0 else 0
                    obs = np.array([[ind.order_imbalance, mom_norm, sent, ind.spread_pct or 0]], dtype=np.float32)
                    
                    outputs = self._ort_session.run(None, {'input': obs})
                    rl_action = int(np.argmax(outputs[0])) # 0=HOLD, 1=BUY, 2=SELL

                # 2. Symbolic Layer: Safety & Execution Rules

                # Emergency halt — Guardian ordered liquidation
                if halted and pos:
                    side_closed = pos.side
                    _, summary = close_position(self._state, ticker, mid, reason='EMERGENCY_HALT')
                    self._state.emit('strategist', f'EMERGENCY HALT: {summary}')
                    exec_side = "SELL" if side_closed == "LONG" else "BUY"
                    self.live_executor.place_order(ticker, exec_side, quantity=1, price=mid)
                    continue

                # Per-position SL / TP / trailing-stop checks
                if pos:
                    exit_reason = None
                    if pos.stop_loss and (
                        (pos.side == 'LONG'  and mid <= pos.stop_loss) or
                        (pos.side == 'SHORT' and mid >= pos.stop_loss)
                    ):
                        exit_reason = 'STOP_LOSS'
                    elif pos.take_profit and (
                        (pos.side == 'LONG'  and mid >= pos.take_profit) or
                        (pos.side == 'SHORT' and mid <= pos.take_profit)
                    ):
                        exit_reason = 'TAKE_PROFIT'
                    elif pos.trailing_stop_distance:
                        td = pos.trailing_stop_distance
                        trail_level = (
                            pos.peak_favorable_price - td if pos.side == 'LONG'
                            else pos.peak_favorable_price + td
                        )
                        if (
                            (pos.side == 'LONG'  and mid <= trail_level) or
                            (pos.side == 'SHORT' and mid >= trail_level)
                        ):
                            exit_reason = 'TRAILING_STOP'

                    if exit_reason:
                        side_closed = pos.side
                        _, summary = close_position(self._state, ticker, mid, reason=exit_reason)
                        self._state.emit('strategist', f'{exit_reason}: {summary}')
                        exec_side = "SELL" if side_closed == "LONG" else "BUY"
                        self.live_executor.place_order(ticker, exec_side, quantity=1, price=mid)
                        continue

                if halted:
                    continue

                # Entry logic (Neuro RL)
                if not pos:
                    shares = self._kelly_shares()
                    if rl_action == 1:   # RL says BUY
                        open_position(self._state, ticker, 'LONG', mid, shares=shares)
                        self._state.emit('strategist', f'RL-ENTER LONG {ticker} @ ₹{mid:.2f} x{shares}')
                        self.live_executor.place_order(ticker, "BUY", quantity=1, price=mid)
                    elif rl_action == 2: # RL says SELL
                        open_position(self._state, ticker, 'SHORT', mid, shares=shares)
                        self._state.emit('strategist', f'RL-ENTER SHORT {ticker} @ ₹{mid:.2f} x{shares}')
                        self.live_executor.place_order(ticker, "SELL", quantity=1, price=mid)

                # Exit logic (Neuro-Symbolic blend)
                else:
                    should_exit = (
                        (pos.side == 'LONG'  and (rl_action == 2 or sig.direction == 'SELL')) or
                        (pos.side == 'SHORT' and (rl_action == 1 or sig.direction == 'BUY'))
                    )
                    if should_exit:
                        side_closed = pos.side
                        _, summary = close_position(self._state, ticker, mid, reason='SIGNAL')
                        self._state.emit('strategist', f'RL/ORACLE EXIT: {summary}')
                        exec_side = "SELL" if side_closed == "LONG" else "BUY"
                        self.live_executor.place_order(ticker, exec_side, quantity=1, price=mid)

        self._state.record_equity()
        self._state.agent_ticks['strategist'] += 1
