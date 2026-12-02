"""AmazingData CLI demo: 验证行情 / 信息 / 因子 链路。

运行:
    python run_amazingdata_demo.py
可选:
    python run_amazingdata_demo.py --kline 600519.SH --begin 20261101 --end 20261201
"""
from __future__ import annotations

import argparse
import sys

from backend.core.amazingdata import AD
from backend.core.amazingdata.factor import Factor


def demo_kline(ad: AD, codes, begin, end) -> None:
    print(f"\n=== K线 {codes} [{begin}~{end}] ===")
    kl = ad.get_kline(codes, begin, end)
    for c, df in kl.items():
        print(f"{c}: {df.shape}  rows, last close = {df['close'].iloc[-1]:.2f}")
        print(df.tail(3).to_string(index=False))


def demo_code_list(ad: AD) -> None:
    codes = ad.get_code_list("EXTRA_STOCK_A_SH_SZ")
    print(f"\n=== A股代码列表: 共 {len(codes)} 只 ===")
    print("前5:", codes[:5])


def demo_ic(ad: AD, codes, begin, end) -> None:
    # IC 需要足够多股票与足够长周期, 取沪深若干只做示例
    if len(codes) < 8:
        codes = ["600519.SH", "000001.SZ", "601318.SH", "000002.SZ",
                 "000333.SZ", "600036.SH", "601166.SH", "600030.SH",
                 "000858.SZ", "600276.SH", "000651.SZ", "601888.SH"]
    print(f"\n=== IC 分析 ({len(codes)} 只) ===")
    f = Factor(ad)
    close = f.close_df(codes, 20250601, 20261201)
    # 构造一个简单因子: 过去 5 日涨跌幅
    ret5 = close.pct_change(5)
    ic_df, ic_ind = f.ic(ret5, "ret5", close)
    ic_ind = ic_ind.dropna(how="all")
    print(ic_ind.head(5).to_string() if ic_ind is not None else "IC indicator empty")


def demo_trade() -> None:
    """交易时段(9:30-15:00)验证: 资金/持仓/委托/成交/可买数量。
    只读, 不下单。 详见 docs/amazingdata-features.md 第 4 节。
    """
    from backend.core.amazingdata.trade import Trade
    from AmazingData import trade_center as tc

    t = Trade()
    today = "20261203"
    print(f"\n=== 交易验证 account_id={t.account_id} ===")
    res, code = tc.query_asset(t.account_id)
    print(f"[query_asset]    code={code}  res={'(None)' if res is None else res}")
    res, code = tc.query_position(t.account_id)
    print(f"[query_position] code={code}  rows={(len(res) if res is not None else 0)}")
    res, code = tc.query_order(t.account_id, today, today)
    print(f"[query_order]    code={code}  rows={(len(res) if res is not None else 0)}")
    res, code = tc.query_trade(t.account_id, today)
    print(f"[query_trade]    code={code}  rows={(len(res) if res is not None else 0)}")
    try:
        from AmazingData.trade_center.interface.tgid_enum import SideType
        res, code = tc.query_max_qty(t.account_id, "600519.SH", SideType.Buy, 1500.0)
        print(f"[max_qty 茅台1500买] = res={res} code={code}")
    except Exception as e:
        print(f"[max_qty] FAIL: {type(e).__name__} {e}")

    ok = "全部 code=='00000' 或 None"
    print("\n[交易链路] 见上; 若仍 30001 见 docs/amazingdata-features.md 4.4")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--kline", nargs="*", default=["600519.SH", "000001.SZ"], help="K线代码")
    p.add_argument("--begin", type=int, default=20261101)
    p.add_argument("--end", type=int, default=20261201)
    p.add_argument("--skip-code-list", action="store_true")
    p.add_argument("--trade", action="store_true", help="交易时段跑资金/持仓/委托/成交验证(只读)")
    args = p.parse_args()

    ad = AD()
    print("已登录 AmazingData")

    if args.trade:
        demo_trade()
        return 0

    if not args.skip_code_list:
        demo_code_list(ad)
    demo_kline(ad, args.kline, args.begin, args.end)
    demo_ic(ad, args.kline, args.begin, args.end)
    print("\n[OK] 行情/数据/因子 链路验证完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
