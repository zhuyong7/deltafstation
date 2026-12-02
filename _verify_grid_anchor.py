"""临时验证：放宽网格锚点覆盖范围，在 513310 5m 上对比最高收益率。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import importlib.util
import pandas as pd

# 动态加载 grid_strategy 模块以调用 sweep_optimal
strat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "strategies", "grid_strategy.py")
spec = importlib.util.spec_from_file_location("grid_strategy_verify", strat_path)
gs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gs)

from backend.core.data_manager import DataManager

dm = DataManager("data/raw")
fn, df, status, src = dm.fetch_data(
    symbol="sh.513310",
    start_date="2026-01-05",
    end_date="2026-11-24",
    update_existing=True,
    data_source="baostock",
    interval="5m",
    force_refresh=False,
)
df = df.copy()
df["Date"] = pd.to_datetime(df["Date"])
df = df.set_index("Date")
print(f"数据: {fn}  行数={len(df)}  区间={df.index[0]} ~ {df.index[-1]}")
close = df["Close"]
print(f"末价={close.iloc[-1]:.4f}  最高={df['High'].max():.4f}  最低={df['Low'].min():.4f}")
print("=" * 70)

CAPITAL = 100000.0
CASES = [
    ("默认 ±10%", 0.9, 1.1),
    ("放宽 ±30%", 0.7, 1.3),
    ("放宽 ±50%", 0.5, 1.5),
]

for label, lo, hi in CASES:
    t0 = time.time()
    best = gs.sweep_optimal(
        df, CAPITAL,
        p0_lo_mult=lo, p0_hi_mult=hi,
        fee_rate=0.0004, slippage_pct=0.0003,
    )
    dt = time.time() - t0
    print(f"[{label}] p0={best['p0']:.4f} g={best['grid_size']:.4f} lot={best['lot_size']} "
          f"n={best['n_grids']} 买={best['n_buys']} 卖={best['n_sells']}")
    print(f"    收益率={best['return_pct']:.4f}%  扫描={best['swept_count']} 耗时={dt:.1f}s")
    print("-" * 70)

print("验证完成")
