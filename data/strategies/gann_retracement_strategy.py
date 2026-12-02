"""威廉·江恩百分比回撤策略（基于《江恩股市定律》百分比回撤理论）。

江恩核心理念：价格的回调/反弹常在特定的百分比位置停止，这些位置
（1/8、2/8、3/8、4/8(50%)、5/8、6/8、7/8）构成关键支撑与阻力。
其中 3/8(37.5%)、5/8(62.5%) 与 50% 是最重要的回撤位。

价格时序落地：
- 以近期一段上涨的高点为基准，价格向下回撤到关键回撤位（如 50%）
  获得支撑后反弹 -> 买入（回撤到位、趋势有望延续）；
- 以近期一段下跌的低点为基准，价格向上反弹到关键回撤位受阻回落
  -> 卖出；
- 价格跌破/升破关键回撤位则趋势延续，反向操作。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy

# 江恩关键回撤位（百分比，0~100）
_GANN_RETRACEMENTS = [37.5, 50.0, 62.5]


class GannRetracementStrategy(BaseStrategy):
    """基于江恩百分比回撤位的支撑阻力策略。"""

    def __init__(self, window: int = 60, key_level: float = 50.0, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.window = window            # 回撤基准的滚动窗口
        self.key_level = key_level      # 关键回撤位（默认 50%）

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        high = data["High"]
        low = data["Low"]
        close = data["Close"]
        n = len(data)
        signals = np.zeros(n, dtype=int)

        # 滚动窗口的高点（上涨段终点，回撤基准）与低点（下跌段终点，反弹基准）
        win_high = high.rolling(self.window).max()
        win_low = low.rolling(self.window).min()
        close_v = close.values

        prev_buy = False
        for i in range(n):
            wh = win_high.iloc[i]
            wl = win_low.iloc[i]
            c = close_v[i]
            if not (pd.notna(wh) and pd.notna(wl) and wh > wl):
                continue

            rng = wh - wl
            # 从高点回撤到关键位，获得支撑后反弹 -> 买入
            retrace_from_high = (wh - c) / rng * 100
            # 从低点反弹到关键位，受阻回落 -> 卖出
            retrace_from_low = (c - wl) / rng * 100

            prev_c = close_v[i - 1] if i > 0 else c

            # 买入：价格回撤到关键回撤位附近，且当根收盘回升（获得支撑）
            near_support = abs(retrace_from_high - self.key_level) <= 5.0
            if near_support and prev_c < c:
                if not prev_buy:
                    signals[i] = 1
                    prev_buy = True
            # 卖出：价格反弹到关键回撤位附近，且当根收盘回落（受阻）
            near_resist = abs(retrace_from_low - (100 - self.key_level)) <= 5.0
            if near_resist and prev_c > c:
                signals[i] = -1
                prev_buy = False

        return pd.Series(signals, index=data.index)
