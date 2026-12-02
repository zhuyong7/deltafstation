"""探测：排行候选 ETF 在 trigger/trade 模式下的成功失败分布。"""
import os
import sys
import importlib.util

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backend.core.data_manager import DataManager

spec = importlib.util.spec_from_file_location(
    'gs_diag2', os.path.join(os.getcwd(), 'data/strategies/grid_strategy.py'))
gs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gs)

dm = DataManager(os.path.join(os.getcwd(), 'data'))
cands = gs.T0_ETF_CANDIDATES
interval = '5m'
print(f'候选 {len(cands)} 个，interval={interval}')
print('-' * 78)

ok_tr = ok_td = 0
fail_td = []
for symbol, name in cands:
    try:
        _, df, _, _ = dm.fetch_data(
            symbol=symbol, start_date=None, end_date=None,
            update_existing=True, data_source='baostock',
            force_refresh=False, interval=interval)
        if not all(c in df.columns for c in ('High', 'Low', 'Close')) or len(df) < 5:
            fail_td.append((symbol, name, '无有效数据'))
            continue
        try:
            gs.sweep_optimal(df, 100000.0, mode='trigger', symbol=symbol,
                             p0_lo_mult=0.95, p0_hi_mult=1.05)
            ok_tr += 1
        except Exception:
            pass
        try:
            r = gs.sweep_optimal(df, 100000.0, mode='trade', symbol=symbol,
                                 p0_lo_mult=0.95, p0_hi_mult=1.05)
            ok_td += 1
        except Exception as e:
            fail_td.append((symbol, name, str(e)[:40]))
    except Exception as e:
        fail_td.append((symbol, name, '拉数失败'))

print(f'trigger 成功 {ok_tr} 个；trade 成功 {ok_td} 个；trade 失败 {len(fail_td)} 个')
print('-' * 78)
print('trade 模式失败的标的：')
for sym, nm, why in fail_td:
    print(f'  {sym} {nm}: {why}')
print('探测完成')
