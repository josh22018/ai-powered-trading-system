"""
Post-run Analytics script for Kairos X.

Calculates key performance metrics (Sharpe ratio, max drawdown, win rate)
from the EngineState's portfolio and positions.

Usage:
  python tools/analytics.py
"""

import sys
from pathlib import Path

# Add project root to path
sys.path.append(str(Path(__file__).resolve().parent.parent))

import requests
from pathlib import Path

def compute_metrics():
    print("\n" + "="*55)
    print("        KAIROS X : POST-RUN ANALYTICS")
    print("="*55)

    try:
        response = requests.get('http://127.0.0.1:5001/api/analytics')
        if response.status_code != 200:
            print(f"Error fetching analytics: {response.text}")
            return

        m = response.json()

        print(f"\n[Portfolio Summary]")
        print(f"  Initial Capital:    ₹{m.get('initial_capital', 0):>12,.2f}")
        print(f"  Current Equity:     ₹{m.get('current_equity', 0):>12,.2f}")
        total_ret = m.get('total_return', 0)
        total_pct = m.get('total_return_pct', 0)
        sign = '+' if total_ret >= 0 else ''
        print(f"  Total Return:       ₹{total_ret:>+12,.2f}  ({sign}{total_pct:.2f}%)")
        print(f"  Max Drawdown:        {m.get('max_drawdown_pct', 0):>+10.2f}%")

        n = m.get('total_trades', 0)
        print(f"\n[Trade Statistics]")
        if n > 0:
            print(f"  Total Trades:       {n:>6}")
            print(f"  Wins / Losses:      {m.get('win_count', 0):>3} / {m.get('loss_count', 0):<3}")
            print(f"  Win Rate:           {m.get('win_rate_pct', 0):>6.1f}%")
            print(f"  Avg P&L per trade:  ₹{m.get('avg_pnl', 0):>+8.2f}")
            print(f"  Avg Win:            ₹{m.get('avg_win', 0):>+8.2f}")
            print(f"  Avg Loss:           ₹{m.get('avg_loss', 0):>+8.2f}")
            print(f"  Gross P&L:          ₹{m.get('gross_pnl', 0):>+10.2f}")
            hold = m.get('avg_hold_seconds', 0)
            if hold >= 60:
                hold_str = f"{hold/60:.1f} min"
            else:
                hold_str = f"{hold:.1f} sec"
            print(f"  Avg Hold Time:      {hold_str:>10}")
        else:
            print("  No closed trades yet.")

        print(f"\n[Risk-Adjusted Returns]")
        if n > 0:
            sharpe  = m.get('sharpe_ratio', 0)
            sortino = m.get('sortino_ratio', 0)
            sortino_str = f"{sortino:.3f}" if sortino < 9 else ">9.99 (no losses)"
            print(f"  Sharpe Ratio:       {sharpe:>8.3f}")
            print(f"  Sortino Ratio:      {sortino_str:>16}")
        else:
            print("  Insufficient data.")

        # Also pull recent trades
        trades_resp = requests.get('http://127.0.0.1:5001/api/trades')
        if trades_resp.status_code == 200:
            trades = trades_resp.json().get('trades', [])
            if trades:
                print(f"\n[Last {min(5, len(trades))} Trades]")
                header = f"  {'Ticker':<10} {'Side':<6} {'Shrs':>4}  {'Entry':>8}  {'Exit':>8}  {'P&L':>8}  Reason"
                print(header)
                print("  " + "-" * (len(header) - 2))
                for t in trades[-5:]:
                    print(
                        f"  {t['ticker']:<10} {t['side']:<6} {t['shares']:>4}"
                        f"  ₹{t['entry_price']:>7.2f}  ₹{t['exit_price']:>7.2f}"
                        f"  ₹{t['pnl']:>+7.2f}  {t.get('reason','')}"
                    )

        print("\n" + "="*55 + "\n")

    except requests.exceptions.ConnectionError:
        print("Error: Could not connect to the engine. Make sure run_all.py is running on port 5001.")

if __name__ == '__main__':
    compute_metrics()
