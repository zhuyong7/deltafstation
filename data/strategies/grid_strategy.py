"""网格交易策略 - T+0 ETF 分时网格。

把 etf_grid_513310.py 的逐 bar 网格回放包装成 deltafq 的 BaseStrategy，
使其能走页面回测。网格交易需要固定 lot、多档位、资金耗尽线，无法用
deltafq 的 {-1,0,1} 全仓信号表达，因此本策略在 generate_signals 内部
自跑资金/持仓模拟，把权益曲线存到 self.grid_equity_df，由引擎封装层
检测后直接返回（绕过 deltafq 全仓执行引擎）。

网格参数（grid_size/lot_size/n_grids）由数据的 ATR/波动率自动推算；
可通过前端传入的 strategy_params 覆盖。
"""
from __future__ import annotations

import time
from typing import Optional

import pandas as pd

from deltafq.strategy.base import BaseStrategy


# 价格最小精度（最小变动价位）：0.001
MIN_PRICE_TICK = 0.001


def _to_tick(value: float) -> float:
    """把价格取整到最小精度 0.001（四舍五入到三位小数）。"""
    return round(float(value), 3)


def _slip_adjust(price: float, slip_pct: float) -> float:
    """按滑点调整成交价，滑点部分不足最小精度时按最小精度 0.001 计。

    规则：滑点部分 = price * slip_pct；若 < MIN_PRICE_TICK 则取 MIN_PRICE_TICK。
    成交价 = price - 滑点部分（滑点为不利方向，买卖通用）。
    """
    slip_part = float(price) * float(slip_pct)
    if slip_part < MIN_PRICE_TICK:
        slip_part = MIN_PRICE_TICK
    return _to_tick(float(price) - slip_part)


def _g_to_tick(g: float) -> float:
    """网格间距 g 规整到最小精度 0.001，且不小于一个最小价位。"""
    g = _to_tick(float(g))
    if g < MIN_PRICE_TICK:
        g = MIN_PRICE_TICK
    return g


# 常见的 T+0 ETF 候选清单（代码, 名称）。
# 仅收录支持 T+0 交易的品种：跨境 ETF（513xxx 系列）、黄金等商品类 ETF。
# 国内股票型/债券型 ETF 为 T+1，不在此列；接口遍历时对拉不到数据的标的会自动跳过。
T0_ETF_CANDIDATES = [
    ("sh.513310", "中韩半导体ETF"),
    ("sh.513100", "纳指ETF"),
    ("sh.513500", "标普500ETF"),
    ("sh.513180", "恒生科技ETF"),
    ("sh.513050", "中概互联ETF"),
    ("sh.513080", "法国CAC40ETF"),
    ("sh.513030", "德国ETF"),
    ("sh.513520", "日经ETF"),
    ("sh.513980", "港股通互联网ETF"),
    ("sh.513330", "恒生互联网 ETF"),
    ("sh.513680", "恒生医药ETF"),
    ("sh.513770", "港股通红利ETF"),
    ("sh.513900", "纳指科技ETF"),
    ("sz.159920", "恒生ETF"),
    ("sz.159941", "纳指ETF"),
    ("sh.513660", "华夏恒生ETF"),
    ("sh.513130", "恒生科技ETF华泰柏瑞"),
    ("sz.159792", "港股通互联网ETF富国"),
    ("sh.513350", "标普油气ETF富国"),
    ("sz.159518", "标普油气ETF嘉实"),
    ("sz.159100", "巴西ETF华夏"),
    ("sh.513880", "日经225ETF"),
    ("sh.513000", "日经225ETF易方达"),
    ("sz.159605", "中概互联ETF"),
    ("sz.162719", "石油LOF"),
    ("sh.510900", "H股ETF"),
    ("sh.513090", "香港证券ETF"),
    ("sh.518880", "华安黄金ETF"),
    ("sh.518800", "国泰黄金ETF"),
    ("sz.159934", "易方达黄金ETF"),
    ("sz.159937", "博时黄金ETF"),
    ("sh.518600", "上海金ETF"),
    ("sz.159985", "豆粕ETF"),
    ("sz.159981", "能源化工ETF"),
    ("sz.159980", "有色期货ETF"),
    ("sh.511010", "国债ETF"),
    ("sh.511260", "十年国债ETF"),
    ("sh.511580", "政金债ETF"),
    ("sh.511360", "短融ETF"),
    ("sh.511380", "可转债ETF"),
    ("sh.511990", "华宝添益ETF"),
    ("sh.511880", "银华日利ETF")

]


def _true_range(df: pd.DataFrame) -> "pd.Series":
    high, low, close = df["High"].astype(float), df["Low"].astype(float), df["Close"].astype(float)
    return pd.concat([high - low,
                      (high - close.shift(1)).abs(),
                      (low - close.shift(1)).abs()], axis=1).max(axis=1)


def _atr(df: pd.DataFrame, window: int = 14) -> float:
    """ATR（Wilder 平滑法 / RMA）。

    种子值：前 window 根 TR 的简单平均；之后逐根递推：
        ATR_t = (ATR_{t-1} × (window-1) + TR_t) / window
    即 Wilder 平滑移动平均，对旧值权重更高、对短期波动更平滑，
    相比简单滚动均值更稳定。返回序列末尾的 ATR。
    """
    tr = _true_range(df)
    tr_vals = tr.dropna().to_numpy(dtype=float)
    if len(tr_vals) < window:
        # 数据不足以做 Wilder 平滑，退化为全部 TR 的均值
        return float(tr_vals.mean()) if len(tr_vals) > 0 else 0.0

    atr = float(tr_vals[:window].mean())      # 种子值：前 window 个 TR 的简单平均
    for i in range(window, len(tr_vals)):
        atr = (atr * (window - 1) + tr_vals[i]) / window   # Wilder 递推
    return float(atr)


def _avg_true_range(df: pd.DataFrame) -> float:
    """整个区间的平均真实波幅（用于按选定区间推算 g）。"""
    tr = _true_range(df)
    return float(tr.mean())


def _recommend(df: pd.DataFrame, capital: float, fee_rate: float,
               slippage_pct: float, max_depth_pct: float = 0.15):
    """波动率驱动推算 (p0, g, lot, n)，不依赖固定底线。

    - g：由最近 14 日 ATR × 0.5 得出（覆盖日均波动的一半），并用双边成本兜底。
    - n：由最近价格实际波动范围 ÷ g × 覆盖倍数得出，铺满最近真实波动。
    - lot：资金 ÷ n 档 ÷ p0，取整手。
    """
    close = df["Close"].astype(float)
    p0 = float(close.iloc[-1])
    atr = _atr(df)
    min_g = 2 * (fee_rate + slippage_pct) * p0  # g 至少覆盖双边成本
    g = _g_to_tick(max(round(atr * 0.5, 4), min_g))
    n = max(2, int(round(max_depth_pct * p0 / g)))
    lot = max(100, int((capital / n) / p0) // 100 * 100)  # 每格资金，取整手
    return p0, g, lot, n


def recommend_params(df: pd.DataFrame, capital: float, fee_rate: float = 0.0004,
                     slippage_pct: float = 0.0003, range_days: int = 20,
                     coverage: float = 1.5,
                     start_date=None, end_date=None) -> dict:
    """根据指定区间内的实际价格波动推荐网格参数（无固定底线）。

    Args:
        df: 含 High/Low/Close/Date 的 DataFrame。
        capital: 总资金。
        fee_rate: 单边手续费率。
        slippage_pct: 单边滑点率。
        range_days: 未指定 start_date 时，用来估算波动范围的最近天数。
        coverage: 网格覆盖倍数（>1 铺得比最近波动略宽，留余量）。
        start_date / end_date: 指定推算用的区间；给出时用区间内全部数据算 ATR 与波动范围，
            忽略 range_days。

    Returns:
        dict: {p0, grid_size, lot_size, n_grids, lower_limit, range_pct, atr}
    """
    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    if close.empty:
        raise ValueError("数据为空，无法推算网格参数")

    # 按区间过滤（有 Date 列才过滤；Date 可能是字符串或 datetime，先统一转 datetime）
    window = df
    if start_date or end_date:
        if "Date" in df.columns:
            date_col = pd.to_datetime(df["Date"])
            mask = pd.Series(True, index=df.index)
            if start_date:
                mask &= date_col >= pd.to_datetime(start_date)
            if end_date:
                mask &= date_col <= pd.to_datetime(end_date) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            window = df[mask]
            if window.empty:
                raise ValueError(f"区间 [{start_date}, {end_date}] 内无数据")

    close_w = window["Close"].astype(float)
    p0 = float(close_w.iloc[-1])

    # g 的波幅基准：指定区间时用整个区间的平均真实波幅，未指定时用末尾 14 日 ATR。
    # 这样调区间时 g 会跟随该区间的实际波动，而不是只看最近 14 天。
    has_range = bool(start_date or end_date)
    volatility = _avg_true_range(window) if has_range else _atr(window)

    # g：日均波幅的一半，双边成本兜底
    min_g = 2 * (fee_rate + slippage_pct) * p0
    g = round(max(round(volatility * 0.5, 4), min_g), 4)

    # n：区间内真实波动范围 ÷ g × 覆盖倍数
    r = window if has_range else window.tail(range_days)
    range_abs = float(r["High"].astype(float).max() - r["Low"].astype(float).min())
    range_pct = range_abs / p0
    n = max(2, int(round(range_abs / g * coverage)))

    # lot：资金平摊到 n 档，取整手
    lot = max(100, int((capital / n) / p0) // 100 * 100)

    return {
        "p0": round(p0, 4),
        "grid_size": g,
        "lot_size": lot,
        "n_grids": n,
        "lower_limit": round(p0 - n * g, 4),
        "range_pct": round(range_pct, 4),
        "atr": round(volatility, 4),
    }


def _sim_final_equity(low, high, close, fee_rate, slip_pct, p0, g, lot, capital,
                      max_n=80):
    """轻量网格模拟，返回 (最终资金, 买次数, 卖次数, n_grids)。

    与 GridStrategy.run_grid 一致：动态锚点网格。anchor 跟随每次触发价位移动，
    买入线=anchor-g、卖出线=anchor+g。low 跌穿买线买、high 涨过卖线卖（卖格独立
    触发，不依赖先有买入；份额不足只影响成功成交计数）。持仓市值用收盘价 close 估值。
    仅用于参数扫描。
    """
    fee = fee_rate
    slip = slip_pct
    n = max(1, int((capital / (lot * p0)) if lot > 0 else 1))
    if n > max_n:
        n = max_n
    if n < 1:
        n = 1

    anchor = float(p0)  # 动态锚点，跟随每次触发价位移动
    pos_qty = 0          # 当前持有份额
    cash = float(capital)
    n_buy = n_sell = 0

    for lo, hi, price in zip(low, high, close):
        # 买入：盘中最低价跌穿「anchor - g」即触发，有资金才买
        buy_line = _to_tick(anchor - g)
        if lo <= buy_line:
            buy_px = _slip_adjust(buy_line, slip)
            need = buy_px * lot * (1 + fee)
            if cash >= need:
                cash -= need
                pos_qty += lot
                n_buy += 1
            # 无论买入成功与否，锚点都跟随买入线移动，避免网格线脱节
            anchor = buy_line

        # 卖出：盘中最高价涨过「anchor + g」即触发，与持仓解耦。
        # 有份额才成功卖出，否则只记触发不成交（成功卖数只统计有份额的）。
        sell_line = _to_tick(anchor + g)
        if hi >= sell_line:
            if pos_qty > 0:
                sell_px = _slip_adjust(sell_line, slip)
                cash += sell_px * lot * (1 - fee)
                pos_qty -= lot
                n_sell += 1
                anchor = sell_line  # 锚点跟随卖出价移动
            else:
                anchor = sell_line  # 卖出触发（无份额）同样移动锚点，避免网格线脱节

    final_eq = cash + pos_qty * price
    return final_eq, n_buy, n_sell, n


def _sim_final_equity_td(low, high, close, fee_rate, slip_pct, p0, g, lot, capital,
                         max_n=80):
    """成交驱动型网格轻量模拟，返回 (最终资金, 买次数, 卖次数, n_grids)。

    与到价触发（_sim_final_equity）的区别：每轮提前预埋双向委托，
    买格=anchor-g、卖格=anchor+g。当某一方向委托全部成交后，撤销另一方向委托，
    基准价（anchor）更新为该全部成交委托的委托价，再据此挂下一轮委托。
    anchor 只在成交时更新，避免空仓时锚点空动导致的错位亏损。
    成交价为委托价（限价单），持仓市值用收盘价 close 估值。
    """
    fee = fee_rate
    slip = slip_pct
    n = max(1, int((capital / (lot * p0)) if lot > 0 else 1))
    if n > max_n:
        n = max_n
    if n < 1:
        n = 1

    anchor = float(p0)
    pos_qty = 0
    cash = float(capital)
    n_buy = n_sell = 0

    for lo, hi, price in zip(low, high, close):
        # 每轮委托价（提前埋单）
        buy_px = anchor - g
        sell_px = anchor + g
        filled = False

        # 买入委托成交：最低价跌穿买格，且有资金（成交价按滑点精度调整，锚点按委托价更新）
        if lo <= buy_px:
            buy_px_adj = _slip_adjust(buy_px, slip)
            if cash >= buy_px_adj * lot * (1 + fee):
                cash -= buy_px_adj * lot * (1 + fee)
                pos_qty += lot
                n_buy += 1
                anchor = buy_px  # 基准价更新为成交的买入委托价
                filled = True
        # 卖出委托成交：最高价涨过卖格，且有持仓
        elif hi >= sell_px and pos_qty >= lot:
            sell_px_adj = _slip_adjust(sell_px, slip)
            cash += sell_px_adj * lot * (1 - fee)
            pos_qty -= lot
            n_sell += 1
            anchor = sell_px  # 基准价更新为成交的卖出委托价
            filled = True

        if filled:
            continue
        # 本轮未成交：委托继续有效，锚点不变（限价委托挂单等待）

    final_eq = cash + pos_qty * price
    return final_eq, n_buy, n_sell, n


def _sim_final_equity_2(lowA, highA, closeA, lowB, highB, closeB,
                        fee_rate, slip_pct, p0A, gA, p0B, gB, lotA, lotB, capital):
    """双标的联合网格模拟：一份共享资金池，同时监控 A/B 两个标的。

    A、B 各自独立的动态锚点网格（买入线=anchor-g、卖出线=anchor+g）。
    资金跨标的共用：A 买入占用现金后，B 可能因资金不足而买入失败，反之亦然。
    每个标的各自统计买卖笔数；总资金按收盘价合并估值。返回 (总权益, 买数, 卖数, n)。
    """
    fee = fee_rate
    slip = slip_pct

    # 每个标的的网格状态：anchor 动态锚点、持仓份额
    anchorA = float(p0A); posA = 0.0
    anchorB = float(p0B); posB = 0.0
    cash = float(capital)
    n_buy = n_sell = 0
    n = max(1, int(capital / (max(lotA, 1) * max(p0A, p0B, 1e-6))) if (lotA > 0) else 1)

    for (loA, hiA, clA, loB, hiB, clB) in zip(lowA, highA, closeA, lowB, highB, closeB):
        # ---- 标的 A：低开跌穿买线买、涨过卖线卖，共享现金（成交价按滑点精度） ----
        buy_lineA = _to_tick(anchorA - gA)
        if loA <= buy_lineA:
            buyA_px = _slip_adjust(buy_lineA, slip)
            needA = buyA_px * lotA * (1 + fee)
            if cash >= needA:
                cash -= needA
                posA += lotA
                n_buy += 1
            anchorA = buy_lineA  # 无论成败，锚点跟随买线移动
        sell_lineA = _to_tick(anchorA + gA)
        if hiA >= sell_lineA:
            if posA > 0:
                sellA_px = _slip_adjust(sell_lineA, slip)
                cash += sellA_px * lotA * (1 - fee)
                posA -= lotA
                n_sell += 1
                anchorA = sell_lineA
            else:
                anchorA = sell_lineA  # 无持仓卖出失败，锚点仍移动

        # ---- 标的 B：同样逻辑，用剩余现金 ----
        buy_lineB = _to_tick(anchorB - gB)
        if loB <= buy_lineB:
            buyB_px = _slip_adjust(buy_lineB, slip)
            needB = buyB_px * lotB * (1 + fee)
            if cash >= needB:
                cash -= needB
                posB += lotB
                n_buy += 1
            anchorB = buy_lineB
        sell_lineB = _to_tick(anchorB + gB)
        if hiB >= sell_lineB:
            if posB > 0:
                sellB_px = _slip_adjust(sell_lineB, slip)
                cash += sellB_px * lotB * (1 - fee)
                posB -= lotB
                n_sell += 1
                anchorB = sell_lineB
            else:
                anchorB = sell_lineB

    final_eq = cash + posA * clA + posB * clB
    return final_eq, n_buy, n_sell, n


def sweep_optimal(df, capital, fee_rate=0.0004, slippage_pct=0.0003,
                  p0_lo_mult=0.9, p0_hi_mult=1.1, g_mults=None,
                  min_trades=2, max_lot=200000, lot_max_ratio=0.8,
                  min_grids=2,
                  symbol=None,
                  mode="trigger",
                  start_date=None, end_date=None):
    """收益优先参数搜索：扫 p0、g、lot，在指定区间内取最终资金（收益率）最高的组合。

    mode: 网格类型。"trigger" 到价触发（锚点每次触发即移动）；
          "trade" 成交驱动（提前埋双向委托，一方成交后更新基准价）。

    lot（每格成交份数）也参与搜索：从 100 起、步长 100，上限为全量资金的
    lot_max_ratio（默认 0.8，留现金缓冲，避免单笔买满、无缓冲的脆弱配置）。
    要求网格档数 n ≥ min_grids（默认 2），低于此视为无效组合。

    Args:
        df: 含 High/Low/Close/Date 的 DataFrame。
        capital: 总资金。
        fee_rate / slippage_pct: 单边费率/滑点。
        p0_lo_mult / p0_hi_mult: p0 锚点在区间末价的上下浮动倍数（默认 ±10%）。
        g_mults: g 相对 ATR 的候选倍数；默认 [0.3, 0.5, 0.7, 1.0, 1.3, 1.5, 2.0]。
        min_trades: 买+卖最少成交次数，低于此视为无效组合。
        max_lot: 每格份数硬上限。
        lot_max_ratio: lot 上限占全量资金的比例（默认 0.8，留现金缓冲）。
        min_grids: 最小网格档数 n（默认 2）。
        mode: "trigger" 到价触发 / "trade" 成交驱动。
        start_date / end_date: 指定搜索用的数据区间（忽略则用全量 df）。

    Returns:
        dict: {p0, grid_size, lot_size, n_grids, final_equity, return_pct,
               n_buys, n_sells, swept_count, method, mode}
    """
    if g_mults is None:
        g_mults = [0.3, 0.5, 0.7, 1.0, 1.3, 1.5, 2.0]

    # 按区间过滤（与 recommend_params 一致），ATR 与搜索都在窗口内进行
    window = df
    if start_date or end_date:
        if "Date" in df.columns:
            date_col = pd.to_datetime(df["Date"])
            mask = pd.Series(True, index=df.index)
            if start_date:
                mask &= date_col >= pd.to_datetime(start_date)
            if end_date:
                mask &= date_col <= pd.to_datetime(end_date) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            window = df[mask]
            if window.empty:
                raise ValueError(f"区间 [{start_date}, {end_date}] 内无数据")

    close_all = window["Close"].astype(float)
    last_close = float(close_all.iloc[-1])
    atr = _atr(window)

    # 过滤无效价格（价格≤0 的填充 bar 不参与模拟）
    valid = df["Close"].astype(float) > 0
    low = df.loc[valid, "Low"].astype(float).values
    high = df.loc[valid, "High"].astype(float).values
    close = close_all[valid].values
    if len(close) < 2:
        raise ValueError("有效数据不足，无法搜索")

    # p0 锚点候选：末价 × 倍数，步长 0.01
    p0_lo = round(last_close * p0_lo_mult, 2)
    p0_hi = round(last_close * p0_hi_mult, 2)
    p0_cands = []
    v = p0_lo
    while v <= p0_hi + 1e-9:
        p0_cands.append(round(v, 2))
        v = round(v + 0.01, 2)

    best = None
    swept = 0
    # 按网格类型选择评估函数：trigger 到价触发 / trade 成交驱动
    _sim = _sim_final_equity_td if mode == "trade" else _sim_final_equity

    # 预计算总组合数（lot 上限随 p0 变化，按 p0×g×lot 累加），用于进度日志
    total_combos = 0
    for _p0 in p0_cands:
        for _mult in g_mults:
            _g = _g_to_tick(atr * _mult)
            if _g <= 0:
                continue
            _lot_cap = max(100, int(capital * lot_max_ratio / (_p0 * (1 + fee_rate))) // 100 * 100)
            _lot_cap = min(_lot_cap, max_lot)
            if _lot_cap >= 100:
                total_combos += (_lot_cap - 100) // 100 + 1
    _t0 = time.time()
    print(f"[网格最优搜索] 标的={symbol} 开始，总组合数 {total_combos}（p0候选{len(p0_cands)} × g倍数{len(g_mults)} × lot档位）", flush=True)

    for p0 in p0_cands:
        for mult in g_mults:
            g = _g_to_tick(atr * mult)
            if g <= 0:
                continue
            # lot 参与搜索：100 起、步长 100，上限为全量资金的 lot_max_ratio（留现金缓冲）
            lot_cap = max(100, int(capital * lot_max_ratio / (p0 * (1 + fee_rate))) // 100 * 100)
            lot_cap = min(lot_cap, max_lot)
            for lot in range(100, lot_cap + 1, 100):
                final_eq, n_buy, n_sell, n = _sim(
                    low, high, close, fee_rate, slippage_pct, p0, g, lot, capital)
                swept += 1
                # 定时打印进度：每约 200 个输出一次已算/总计、耗时与当前参数及收益
                if swept % 200 == 0 or swept == total_combos:
                    ret_pct = (final_eq - capital) / capital * 100
                    print(f"[网格最优搜索] 标的={symbol} 进度 {swept}/{total_combos}（{swept / total_combos * 100:.1f}%），已耗时 {time.time() - _t0:.1f}s，当前 p0={p0} g={g} lot={lot}，资金={final_eq:.2f} 增长={final_eq - capital:.2f} 收益={ret_pct:.2f}%", flush=True)
                if n < min_grids:           # 最小档数约束
                    continue
                if (n_buy + n_sell) < min_trades:
                    continue
                if best is None or final_eq > best["final_equity"]:
                    best = {
                        "p0": round(p0, 4),
                        "grid_size": g,
                        "lot_size": lot,
                        "n_grids": n,
                        "final_equity": round(final_eq, 2),
                        "return_pct": round((final_eq - capital) / capital * 100, 4),
                        "n_buys": n_buy,
                        "n_sells": n_sell,
                    }

    if best is None:
        # 所有组合都不满足约束，放宽档数约束取资金最大者
        best_loose = None
        for p0 in p0_cands:
            for mult in g_mults:
                g = _g_to_tick(atr * mult)
                if g <= 0:
                    continue
                lot_cap = max(100, int(capital * lot_max_ratio / (p0 * (1 + fee_rate))) // 100 * 100)
                lot_cap = min(lot_cap, max_lot)
                for lot in range(100, lot_cap + 1, 100):
                    final_eq, n_buy, n_sell, n = _sim(
                        low, high, close, fee_rate, slippage_pct, p0, g, lot, capital)
                    swept += 1
                    if swept % 200 == 0 or swept == total_combos:
                        ret_pct = (final_eq - capital) / capital * 100
                        print(f"[网格最优搜索-放宽] 标的={symbol} 进度 {swept}/{total_combos}（{swept / total_combos * 100:.1f}%），已耗时 {time.time() - _t0:.1f}s，当前 p0={p0} g={g} lot={lot}，资金={final_eq:.2f} 增长={final_eq - capital:.2f} 收益={ret_pct:.2f}%", flush=True)
                    if (n_buy + n_sell) < min_trades:
                        continue
                    if best_loose is None or final_eq > best_loose["final_equity"]:
                        best_loose = {
                            "p0": round(p0, 4),
                            "grid_size": g,
                            "lot_size": lot,
                            "n_grids": n,
                            "final_equity": round(final_eq, 2),
                            "return_pct": round((final_eq - capital) / capital * 100, 4),
                            "n_buys": n_buy,
                            "n_sells": n_sell,
                        }
        best = best_loose

    if best is None:
        raise ValueError("搜索失败：无有效网格参数组合")

    best["swept_count"] = swept
    best["method"] = "收益优先搜索（p0±10%%、ATR倍数×g、lot步长100、n≥%d、最终资金最大）" % min_grids
    best["mode"] = mode
    print(f"[网格最优搜索] 标的={symbol} 完成，共扫描 {swept}/{total_combos} 组合，耗时 {time.time() - _t0:.1f}s，最终收益率 {best['return_pct']}%", flush=True)
    return best


def _prepare_window(df, start_date, end_date):
    """按区间过滤并返回 (low, high, close) 三个对齐数组（过滤无效价格）。"""
    window = df
    if start_date or end_date:
        if "Date" in df.columns:
            date_col = pd.to_datetime(df["Date"])
            mask = pd.Series(True, index=df.index)
            if start_date:
                mask &= date_col >= pd.to_datetime(start_date)
            if end_date:
                mask &= date_col <= pd.to_datetime(end_date) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            window = df[mask]
            if window.empty:
                raise ValueError(f"区间 [{start_date}, {end_date}] 内无数据")
    close_all = window["Close"].astype(float)
    valid = close_all > 0
    return (window.loc[valid, "Low"].astype(float).values,
            window.loc[valid, "High"].astype(float).values,
            close_all[valid].values,
            float(close_all.iloc[-1]))


def sweep_optimal_2(dfA, dfB, capital, fee_rate=0.0004, slippage_pct=0.0003,
                    p0_lo_mult=0.9, p0_hi_mult=1.1, g_mults=None,
                    min_trades=2, max_lot=200000,
                    start_date=None, end_date=None, p0_step=0.05,
                    symbolA=None, symbolB=None):
    """双标的联合收益优先搜索：一份共享资金池，联合扫 A/B 的 p0 与 g，
    取最终总资金（总收益）最高的联合配置。

    两个标的按时间戳对齐（inner join），逐 bar 同时监控；资金跨标的共用，
    A 买入占用现金后 B 可能因资金不足买入失败。返回两标的各自最优参数与总收益。
    """
    if g_mults is None:
        g_mults = [0.3, 0.5, 0.7, 1.0, 1.3, 1.5, 2.0]

    lowA, highA, closeA, lastA = _prepare_window(dfA, start_date, end_date)
    lowB, highB, closeB, lastB = _prepare_window(dfB, start_date, end_date)
    if len(closeA) < 2 or len(closeB) < 2:
        raise ValueError("有效数据不足，无法联合搜索")
    atrA = _atr(dfA)
    atrB = _atr(dfB)

    def p0_cands(last_close):
        lo = round(last_close * p0_lo_mult, 2)
        hi = round(last_close * p0_hi_mult, 2)
        out, v = [], lo
        while v <= hi + 1e-9:
            out.append(round(v, 4))
            v = round(v + p0_step, 4)
        return out

    candsA = p0_cands(lastA)
    candsB = p0_cands(lastB)
    gA_c = [_g_to_tick(atrA * m) for m in g_mults if atrA * m > 0]
    gB_c = [_g_to_tick(atrB * m) for m in g_mults if atrB * m > 0]

    def lot_for(p0, share):
        lot = max(100, int((capital * share) / p0) // 100 * 100)
        return min(lot, max_lot)

    best = None
    swept = 0
    total_combos = len(candsA) * len(gA_c) * len(candsB) * len(gB_c)
    _t0 = time.time()
    print(f"[网格最优搜索-双标的] 标的 A={symbolA} B={symbolB} 开始，总组合数 {total_combos}（A:p0×g={len(candsA)}×{len(gA_c)} × B:p0×g={len(candsB)}×{len(gB_c)}）", flush=True)
    for p0A in candsA:
        for gA in gA_c:
            lotA = lot_for(p0A, 0.5)  # 资金约半数分配给每个标的，留余量
            for p0B in candsB:
                for gB in gB_c:
                    lotB = lot_for(p0B, 0.5)
                    final_eq, n_buy, n_sell, n = _sim_final_equity_2(
                        lowA, highA, closeA, lowB, highB, closeB,
                        fee_rate, slippage_pct, p0A, gA, p0B, gB, lotA, lotB, capital)
                    swept += 1
                    if swept % 200 == 0 or swept == total_combos:
                        ret_pct = (final_eq - capital) / capital * 100
                        print(f"[网格最优搜索-双标的] 标的 A={symbolA} B={symbolB} 进度 {swept}/{total_combos}（{swept / total_combos * 100:.1f}%），已耗时 {time.time() - _t0:.1f}s，当前 A(p0={p0A} g={gA} lot={lotA}) B(p0={p0B} g={gB} lot={lotB})，资金={final_eq:.2f} 增长={final_eq - capital:.2f} 收益={ret_pct:.2f}%", flush=True)
                    if (n_buy + n_sell) < min_trades:
                        continue
                    if best is None or final_eq > best["final_equity"]:
                        best = {
                            "p0_A": round(p0A, 4), "grid_size_A": gA, "lot_size_A": lotA,
                            "p0_B": round(p0B, 4), "grid_size_B": gB, "lot_size_B": lotB,
                            "n_grids": n,
                            "final_equity": round(final_eq, 2),
                            "return_pct": round((final_eq - capital) / capital * 100, 4),
                            "n_buys": n_buy, "n_sells": n_sell,
                        }

    if best is None:
        # 放宽成交约束，取总资金最高者
        best_loose = None
        for p0A in candsA:
            for gA in gA_c:
                lotA = lot_for(p0A, 0.5)
                for p0B in candsB:
                    for gB in gB_c:
                        lotB = lot_for(p0B, 0.5)
                        final_eq, n_buy, n_sell, n = _sim_final_equity_2(
                            lowA, highA, closeA, lowB, highB, closeB,
                            fee_rate, slippage_pct, p0A, gA, p0B, gB, lotA, lotB, capital)
                        swept += 1
                        if swept % 200 == 0 or swept == total_combos:
                            ret_pct = (final_eq - capital) / capital * 100
                            print(f"[网格最优搜索-双标的-放宽] 标的 A={symbolA} B={symbolB} 进度 {swept}/{total_combos}（{swept / total_combos * 100:.1f}%），已耗时 {time.time() - _t0:.1f}s，当前 A(p0={p0A} g={gA} lot={lotA}) B(p0={p0B} g={gB} lot={lotB})，资金={final_eq:.2f} 增长={final_eq - capital:.2f} 收益={ret_pct:.2f}%", flush=True)
                        if best_loose is None or final_eq > best_loose["final_equity"]:
                            best_loose = {
                                "p0_A": round(p0A, 4), "grid_size_A": gA, "lot_size_A": lotA,
                                "p0_B": round(p0B, 4), "grid_size_B": gB, "lot_size_B": lotB,
                                "n_grids": n,
                                "final_equity": round(final_eq, 2),
                                "return_pct": round((final_eq - capital) / capital * 100, 4),
                                "n_buys": n_buy, "n_sells": n_sell,
                            }
        best = best_loose

    if best is None:
        raise ValueError("搜索失败：无有效双标的网格参数组合")

    best["swept_count"] = swept
    best["method"] = "双标的联合收益优先搜索（共享资金池，A/B 联合扫 p0/g，总资金最大）"
    print(f"[网格最优搜索-双标的] 标的 A={symbolA} B={symbolB} 完成，共扫描 {swept}/{total_combos} 组合，耗时 {time.time() - _t0:.1f}s，最终总收益率 {best['return_pct']}%", flush=True)
    return best


class GridStrategy(BaseStrategy):
    """T+0 ETF 网格策略。

    generate_signals 返回全 0 信号（真正交易由内部模拟完成），
    并把 grid_equity_df / grid_trades_df / grid_params 挂到自身，
    供引擎封装层读取。
    """

    def __init__(self, name: str = None, **kwargs) -> None:
        super().__init__(name=name, **kwargs)
        # 可选的网格参数覆盖（由前端传入）
        self.grid_size = kwargs.get("grid_size")
        self.lot_size = kwargs.get("lot_size")
        self.n_grids = kwargs.get("n_grids")
        # p0 锚点：收益率优先推荐会给出最优 p0，回测时据此注入
        self.grid_p0 = kwargs.get("grid_p0")
        self.grid_depth_pct = kwargs.get("grid_depth_pct", 0.15)
        self.grid_fee_rate = kwargs.get("grid_fee_rate", 0.0004)
        self.grid_slippage_pct = kwargs.get("grid_slippage_pct", 0.0003)
        self.grid_capital = kwargs.get("grid_capital")
        # 结果
        self.grid_equity_df: Optional[pd.DataFrame] = None
        self.grid_trades_df: Optional[pd.DataFrame] = None
        self.grid_failed_df: Optional[pd.DataFrame] = None
        self.grid_params: dict = {}

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:
        # 网格自模拟，不用信号驱动 deltafq 引擎
        return pd.Series(0, index=data.index, dtype=int)

    def run_grid(self, data: pd.DataFrame, initial_capital: float) -> None:
        """跑网格逐 bar 回放，结果存到自身属性。

        成交判断用盘中极值近似真实限价挂单网格：low 跌穿买格买入、
        high 触及卖格卖出；持仓市值用收盘价 close 估值。
        """
        df = data.reset_index() if data.index.name or "Date" not in data.columns else data
        if "Date" not in df.columns:
            df = df.reset_index().rename(columns={"index": "Date"})
        # 过滤无效价格（close≤0 的填充 bar），保证 low/high/close/dates 对齐
        valid = df["Close"].astype(float) > 0
        df = df[valid]
        low = df["Low"].astype(float).values
        high = df["High"].astype(float).values
        close = df["Close"].astype(float).values
        open_arr = df["Open"].astype(float).values
        dates = pd.to_datetime(df["Date"]).values

        # 参数来源：用户已明确传入时直接用，否则用波动率自动推算。
        # 动态锚点网格只依赖 p0(锚点初值)/g(间距)/lot(份额)，n 仅作元数据。
        if self.grid_p0 and self.grid_size and self.lot_size:
            p0 = float(self.grid_p0)
            g = float(self.grid_size)
            lot = int(self.lot_size)
            n = int(self.n_grids) if self.n_grids else 5
        else:
            p0, g, lot, n = _recommend(
                df, initial_capital, self.grid_fee_rate, self.grid_slippage_pct,
                max_depth_pct=self.grid_depth_pct,
            )
            # 收益率优先推荐会把最优 p0 注入进来，覆盖默认推算值
            if self.grid_p0:
                p0 = float(self.grid_p0)
            if self.grid_size:
                g = float(self.grid_size)
            if self.lot_size:
                lot = int(self.lot_size)
            if self.n_grids:
                n = int(self.n_grids)

        self.grid_params = {
            "p0": round(p0, 4), "grid_size": g, "lot_size": lot,
            "n_grids": n, "lower_limit": round(p0 - n * g, 4),
            "fee_rate": self.grid_fee_rate, "slippage_pct": self.grid_slippage_pct,
            "capital": initial_capital,
        }

        fee_rate = self.grid_fee_rate
        slip = self.grid_slippage_pct
        # 动态锚点网格：anchor 跟随每次触发的价位移动，不事先定死买格/卖格。
        # 买入线 = anchor - g，卖出线 = anchor + g。
        # 买入成功后 anchor 上移到买入价；卖出触发（含失败）后 anchor 下移到卖出线价。
        anchor = float(p0)
        cash = float(initial_capital)
        pos_by_k = {}   # 持仓：k -> 份额（k 仅作档位计数，不绑定固定价位）
        trades = []
        failed_trades = []  # 成交失败的记录（资金不足/份额不足）
        eq_rows = []
        n_lost = 0
        # 成交/失败共用一个递增序号，反映每笔触发的真实先后（同一根K线内先买后卖）
        seq = 0
        peak = cash
        max_dd = 0.0

        for i in range(len(close)):
            lo, hi, price = low[i], high[i], close[i]
            slot = i + 1  # 档位计数，仅用于区分记录，不绑定固定价位

            # 买入：盘中最低价（含开盘价）跌穿「anchor - g」即触发，有资金就买。
            # 限价单逻辑：成交价 = 挂单价（买格），不用开盘价或市场价；
            # 开盘价仅用于触发时点判定（开盘已越过买格则开盘即触发）。
            buy_line = _to_tick(anchor - g)
            if lo <= buy_line:
                px = _slip_adjust(buy_line, self.grid_slippage_pct)
                need = px * lot * (1 + fee_rate)
                if cash >= need:
                    cash -= need
                    pos_by_k[slot] = pos_by_k.get(slot, 0) + lot
                    seq += 1
                    trades.append({"Date": dates[i], "side": "buy", "k": slot,
                                   "seq": seq, "price": px, "qty": lot, "cost": round(need, 2)})
                    anchor = px  # 锚点跟随实际成交价移动
                else:
                    n_lost += 1
                    seq += 1
                    failed_trades.append({"Date": dates[i], "side": "buy", "k": slot,
                                          "seq": seq, "price": px, "qty": lot, "need": round(need, 2),
                                          "cash": round(cash, 2), "reason": "资金不足"})
                    # 买入失败同样移动锚点，让网格线紧跟触发价位、避免脱节
                    anchor = px

            # 卖出：盘中最高价（含开盘价）涨过「anchor + g」即触发，与持仓解耦。
            # 限价单逻辑：成交价 = 挂单价（卖格），不用开盘价或市场价；
            # 开盘价仅用于触发时点判定（开盘已越过卖格则开盘即触发）。
            sell_line = _to_tick(anchor + g)
            if hi >= sell_line:
                px = sell_line
                if sum(pos_by_k.values()) > 0:
                    sell_px = _slip_adjust(px, self.grid_slippage_pct)
                    proceeds = sell_px * lot * (1 - fee_rate)
                    cash += proceeds
                    # 从最早一档减份额
                    for k in sorted(pos_by_k):
                        if pos_by_k[k] > 0:
                            pos_by_k[k] = max(0, pos_by_k[k] - lot)
                            break
                    seq += 1
                    trades.append({"Date": dates[i], "side": "sell", "k": slot,
                                   "seq": seq, "price": px, "qty": lot, "revenue": round(proceeds, 2)})
                    anchor = px  # 锚点跟随实际成交价移动
                else:
                    n_lost += 1
                    seq += 1
                    failed_trades.append({"Date": dates[i], "side": "sell", "k": slot,
                                          "seq": seq, "price": px, "qty": lot, "reason": "持仓份额不足"})
                    anchor = px  # 卖出失败同样移动锚点，避免网格线脱节

            equity = cash + sum(pos_by_k.values()) * price
            eq_rows.append({"Date": dates[i], "cash": round(cash, 2),
                            "position": sum(pos_by_k.values()),
                            "total_value": round(equity, 2)})
            peak = max(peak, equity)
            if peak > 0:
                max_dd = max(max_dd, (peak - equity) / peak)

        eq_df = pd.DataFrame(eq_rows)
        eq_df["total_value"] = eq_df["cash"] + eq_df["position"] * df["Close"].astype(float).values
        eq_df = eq_df.set_index("Date")
        self.grid_equity_df = eq_df
        self.grid_trades_df = pd.DataFrame(trades)
        self.grid_failed_df = pd.DataFrame(failed_trades)
        self.grid_metrics = {
            "initial_capital": initial_capital,
            "final_equity": float(eq_df["total_value"].iloc[-1]) if len(eq_df) else initial_capital,
            "n_trades": len(trades),
            "n_buys": sum(1 for t in trades if t["side"] == "buy"),
            "n_sells": sum(1 for t in trades if t["side"] == "sell"),
            "n_lost_fills": n_lost,
            "n_failed_buys": sum(1 for f in failed_trades if f["side"] == "buy"),
            "n_failed_sells": sum(1 for f in failed_trades if f["side"] == "sell"),
            "max_drawdown": round(max_dd, 4),
            "grid_params": self.grid_params,
        }


class GridTradeDrivenStrategy(BaseStrategy):
    """成交驱动型网格策略（提前预埋双向委托）。

    与到价触发 GridStrategy 的区别：每轮提前埋好买入、卖出双向限价委托，
    当某一方向委托全部成交后，自动撤销另一方向委托，基准价（anchor）更新为
    该全部成交委托的委托价，再据此挂下一轮委托。成交价即委托价（限价单），
    行情波动大时不易滑点、成交效率更高；锚点只在成交时更新，避免空仓空动错位。

    generate_signals 返回全 0 信号（真正交易由内部模拟完成），结果挂到自身属性。
    """

    def __init__(self, name: str = None, **kwargs) -> None:
        super().__init__(name=name, **kwargs)
        self.grid_size = kwargs.get("grid_size")
        self.lot_size = kwargs.get("lot_size")
        self.n_grids = kwargs.get("n_grids")
        self.grid_p0 = kwargs.get("grid_p0")
        self.grid_depth_pct = kwargs.get("grid_depth_pct", 0.15)
        self.grid_fee_rate = kwargs.get("grid_fee_rate", 0.0004)
        self.grid_slippage_pct = kwargs.get("grid_slippage_pct", 0.0003)
        self.grid_capital = kwargs.get("grid_capital")
        # ---- 风控开关（默认关闭，开启后回测/实盘行为受约束）----
        # 资金止损：总资金（含持仓市值）相对初始资金亏损达该比例即停止开新买单
        self.grid_stop_loss_pct = float(kwargs.get("grid_stop_loss_pct", 0.0) or 0.0)
        # 单边保护：连续 N 格同向成交（只买没卖 / 只卖没买）后暂停开新反向单
        self.grid_side_bars = int(kwargs.get("grid_side_bars", 0) or 0)
        # 网格边界：相对锚点初值的最大上下波动幅度（0=不限），超出则停止开反向单
        self.grid_range_pct = float(kwargs.get("grid_range_pct", 0.0) or 0.0)
        # 状态持久化：落盘文件路径（None 表示不持久化，实盘恢复用）
        self.grid_state_file = kwargs.get("grid_state_file")
        self.grid_equity_df: Optional[pd.DataFrame] = None
        self.grid_trades_df: Optional[pd.DataFrame] = None
        self.grid_orders_df: Optional[pd.DataFrame] = None
        self.grid_failed_df: Optional[pd.DataFrame] = None
        self.grid_metrics: dict = {}
        # 实盘事件驱动接口（miniQMT 成交回报驱动下一轮网格）
        self._live_state: dict = {}
        self._live_callbacks: dict = {}

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:
        return pd.Series(0, index=data.index, dtype=int)

    def run_grid(self, data: pd.DataFrame, initial_capital: float) -> None:
        """成交驱动逐 bar 回放：预埋双向委托，一方成交后更新基准价再埋下一轮。"""
        df = data.reset_index() if data.index.name or "Date" not in data.columns else data
        if "Date" not in df.columns:
            df = df.reset_index().rename(columns={"index": "Date"})
        valid = df["Close"].astype(float) > 0
        df = df[valid]
        low = df["Low"].astype(float).values
        high = df["High"].astype(float).values
        close = df["Close"].astype(float).values
        open_arr = df["Open"].astype(float).values
        dates = pd.to_datetime(df["Date"]).values

        # 参数解析（与 GridStrategy 一致）
        if self.grid_p0 and self.grid_size and self.lot_size:
            p0 = float(self.grid_p0)
            g = float(self.grid_size)
            lot = int(self.lot_size)
            n = int(self.n_grids) if self.n_grids else 5
        else:
            p0, g, lot, n = _recommend(
                df, initial_capital, self.grid_fee_rate, self.grid_slippage_pct,
                max_depth_pct=self.grid_depth_pct,
            )
            if self.grid_p0:
                p0 = float(self.grid_p0)
            if self.grid_size:
                g = float(self.grid_size)
            if self.lot_size:
                lot = int(self.lot_size)
            if self.n_grids:
                n = int(self.n_grids)

        self.grid_params = {
            "p0": round(p0, 4), "grid_size": g, "lot_size": lot, "n_grids": n,
            "lower_limit": round(p0 - n * g, 4),
            "fee_rate": self.grid_fee_rate, "slippage_pct": self.grid_slippage_pct,
            "capital": initial_capital, "mode": "trade",
        }

        fee_rate = self.grid_fee_rate
        slip = self.grid_slippage_pct
        anchor = float(p0)
        cash = float(initial_capital)
        pos_qty = 0
        trades = []          # 真实成交记录（buy/sell）
        orders = []         # 每轮预埋的双向委托记录
        eq_rows = []
        peak = cash
        max_dd = 0.0
        seq = 0
        # ---- 风控状态 ----
        base_anchor = float(p0)             # 锚点初值（网格边界基准）
        consec_buy = 0                        # 连续买入成交计数（无卖出）
        consec_sell = 0                       # 连续卖出成交计数（无买入）
        stop_loss = False                     # 资金止损触发后不再开新买单
        side_pause_buy = False                 # 单边保护：暂停开新买单
        side_pause_sell = False                 # 单边保护：暂停开新卖单

        for i in range(len(close)):
            lo, hi, price, op = low[i], high[i], close[i], open_arr[i]
            # 当前轮的双向委托价（提前预埋，规整到最小精度）
            buy_px = _to_tick(anchor - g)
            sell_px = _to_tick(anchor + g)
            filled_side = None

            # 资金止损检查：总权益（现金+持仓市值）相对初始资金亏损达阈值 → 停止开新买单
            if self.grid_stop_loss_pct > 0:
                equity_now = cash + pos_qty * price
                if (equity_now - initial_capital) / initial_capital <= -self.grid_stop_loss_pct:
                    stop_loss = True

            # 网格边界检查：买格跌出下边界 / 卖格涨出上边界 → 暂停该方向开单
            if self.grid_range_pct > 0:
                if buy_px < base_anchor * (1 - self.grid_range_pct):
                    side_pause_buy = True
                if sell_px > base_anchor * (1 + self.grid_range_pct):
                    side_pause_sell = True

            # 买入委托成交：最低价跌穿买格，且有资金、且未被止损/边界/单边保护拦截
            can_buy = (not stop_loss) and (not side_pause_buy)
            if can_buy and lo <= buy_px and cash >= _slip_adjust(buy_px, slip) * lot * (1 + fee_rate):
                buy_px_adj = _slip_adjust(buy_px, slip)
                cash -= buy_px_adj * lot * (1 + fee_rate)
                pos_qty += lot
                seq += 1
                trades.append({"Date": dates[i], "side": "buy", "k": i + 1, "seq": seq,
                               "price": buy_px, "qty": lot,
                               "cost": round(buy_px_adj * lot * (1 + fee_rate), 2),
                               "order_buy": buy_px, "order_sell": sell_px})
                filled_side = "buy"
                anchor = buy_px  # 基准价更新为成交的买入委托价
                consec_buy += 1
                consec_sell = 0
                # 单边保护：连续 N 格只买没卖 → 暂停开新买单
                if self.grid_side_bars > 0 and consec_buy >= self.grid_side_bars:
                    side_pause_buy = True
            # 卖出委托成交：最高价涨过卖格，且有持仓、且未被边界/单边保护拦截
            elif (not side_pause_sell) and hi >= sell_px and pos_qty >= lot:
                sell_px_adj = _slip_adjust(sell_px, slip)
                cash += sell_px_adj * lot * (1 - fee_rate)
                pos_qty -= lot
                seq += 1
                trades.append({"Date": dates[i], "side": "sell", "k": i + 1, "seq": seq,
                               "price": sell_px, "qty": lot,
                               "revenue": round(sell_px_adj * lot * (1 - fee_rate), 2),
                               "order_buy": buy_px, "order_sell": sell_px})
                filled_side = "sell"
                anchor = sell_px  # 基准价更新为成交的卖出委托价
                consec_sell += 1
                consec_buy = 0
                # 单边保护：连续 N 格只卖没买 → 暂停开新卖单
                if self.grid_side_bars > 0 and consec_sell >= self.grid_side_bars:
                    side_pause_sell = True

            # 记录本轮委托（含成交结果与风控状态，供明细展示）
            orders.append({"Date": dates[i], "buy_px": buy_px, "sell_px": sell_px,
                           "anchor": anchor, "filled": filled_side,
                           "stop_loss": stop_loss, "pause_buy": side_pause_buy,
                           "pause_sell": side_pause_sell})

            equity = cash + pos_qty * price
            eq_rows.append({"Date": dates[i], "cash": round(cash, 2),
                            "position": pos_qty, "total_value": round(equity, 2)})
            peak = max(peak, equity)
            if peak > 0:
                max_dd = max(max_dd, (peak - equity) / peak)

        eq_df = pd.DataFrame(eq_rows)
        eq_df["total_value"] = eq_df["cash"] + eq_df["position"] * df["Close"].astype(float).values
        eq_df = eq_df.set_index("Date")
        self.grid_equity_df = eq_df
        self.grid_trades_df = pd.DataFrame(trades)
        self.grid_orders_df = pd.DataFrame(orders)
        self.grid_failed_df = pd.DataFrame()  # 成交驱动无资金/份额不足的失败记录
        self.grid_metrics = {
            "initial_capital": initial_capital,
            "final_equity": float(eq_df["total_value"].iloc[-1]) if len(eq_df) else initial_capital,
            "n_trades": sum(1 for t in trades if t.get("side") in ("buy", "sell")),
            "n_buys": sum(1 for t in trades if t.get("side") == "buy"),
            "n_sells": sum(1 for t in trades if t.get("side") == "sell"),
            "n_orders": len(orders),
            "n_lost_fills": 0,
            "n_failed_buys": 0,
            "n_failed_sells": 0,
            "max_drawdown": round(max_dd, 4),
            "grid_params": self.grid_params,
        }
