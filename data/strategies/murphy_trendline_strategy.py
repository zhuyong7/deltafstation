"""墨菲趋势线突破策略（第四章 趋势的基本概念）。

墨菲理念：趋势线连接连续的高点（下降趋势线）或低点（上升趋势线），
是判断趋势方向与支撑阻力的基本功。价格向上突破下降趋势线（下降趋势
被扭转）买入，向下突破上升趋势线（上升趋势被扭转）卖出。

实现：用近期局部极值拟合趋势线，价格收盘穿越趋势线即视为突破。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class MurphyTrendlineStrategy(BaseStrategy):
    """基于趋势线突破的反转确认策略。"""

    def __init__(self, swing_window: int = 5, confirm_period: int = 2, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.swing_window = swing_window   # 局部极值的前后窗口
        self.confirm_period = confirm_period  # 连续确认突破的根数

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        high = data["High"].values
        low = data["Low"].values
        close = data["Close"].values
        n = len(data)
        signals = np.zeros(n, dtype=int)
        w = self.swing_window

        # 预计算每个位置的局部高点（下降趋势线参考点）与局部低点（上升趋势线参考点）
        def is_swing_high(i):
            if i < w or i >= n - w:
                return False
            seg_h = high[i - w:i + w + 1]
            return high[i] >= np.max(seg_h)

        def is_swing_low(i):
            if i < w or i >= n - w:
                return False
            seg_l = low[i - w:i + w + 1]
            return low[i] <= np.min(seg_l)

        swing_highs = [i for i in range(n) if is_swing_high(i)]
        swing_lows = [i for i in range(n) if is_swing_low(i)]

        def line_value(points, x, kind):
            # 用最近的两个同类极值拟合直线，求 x 处的趋势线值
            pts = [(i, high[i] if kind == "h" else low[i]) for i in points if i < x]
            if len(pts) < 2:
                return None
            (x1, y1), (x2, y2) = pts[-2], pts[-1]
            if x2 == x1:
                return y1
            return y1 + (y2 - y1) * (x - x1) / (x2 - x1)

        up_confirm = 0
        dn_confirm = 0
        for i in range(1, n):
            # 下降趋势线：连接近期局部高点。价格上穿 -> 下降趋势扭转 -> 买入
            dh = line_value(swing_highs, i, "h")
            if dh is not None and close[i - 1] <= dh and close[i] > dh:
                up_confirm += 1
            else:
                up_confirm = 0
            # 上升趋势线：连接近期局部低点。价格下穿 -> 上升趋势扭转 -> 卖出
            sl = line_value(swing_lows, i, "l")
            if sl is not None and close[i - 1] >= sl and close[i] < sl:
                dn_confirm += 1
            else:
                dn_confirm = 0

            if up_confirm >= self.confirm_period:
                signals[i] = 1
                up_confirm = 0
            elif dn_confirm >= self.confirm_period:
                signals[i] = -1
                dn_confirm = 0

        return pd.Series(signals, index=data.index)
