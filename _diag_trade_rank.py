"""诊断：成交驱动模式 sweep 为何全部失败。"""
import os
import sys
import importlib.util

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backend.core.backtest_engine import BacktestEngine

spec = importlib.util.spec_from_file_location(
    'gs_diag', os.path.join(os.getcwd(), 'data/strategies/grid_strategy.py'))
gs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gs)

engine = BacktestEngine(initial_capital=100000, commission=0.001, slippage=0.0005)
df, symbol = engine.load_and_prepare_data('sh.513310_5m.csv')
last = float(df['Close'].iloc[-1])
atr = gs._atr(df)
print(f'数据 {symbol} 行数={len(df)} 末价={last} 低={df["Low"].min()} 高={df["High"].max()} ATR={atr}')
print('-' * 70)

for mode in ['trigger', 'trade']:
    try:
        r = gs.sweep_optimal(df, 100000, mode=mode, symbol=symbol,
                             p0_lo_mult=0.95, p0_hi_mult=1.05)
        print(f'[{mode}] 收益率={r["return_pct"]}% 买={r["n_buys"]} 卖={r["n_sells"]} p0={r["p0"]} g={r["grid_size"]}')
    except Exception as e:
        print(f'[{mode}] 失败: {type(e).__name__}: {e}')

print('-' * 70)
print('成交驱动手动模拟（lot=1000，看成交数）：')
low = df['Low'].astype(float).values
high = df['High'].astype(float).values
close = df['Close'].astype(float).values
for mult in [0.3, 0.7, 1.0, 1.5, 2.0]:
    g = round(atr * mult, 4)
    if g <= 0:
        continue
    for m2 in [0.97, 1.0, 1.03]:
        p0 = round(last * m2, 2)
        eq, nb, ns, n = gs._sim_final_equity_td(low, high, close, 0.0004, 0.0003, p0, g, 1000, 100000)
        print(f'  p0={p0} g={g}: 买={nb} 卖={ns} 收益={(eq / 100000 - 1) * 100:.2f}%')
print('诊断完成')
