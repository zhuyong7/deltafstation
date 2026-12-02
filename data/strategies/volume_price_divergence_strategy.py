"""量价背离策略。

价格创新高/新低但成交量未跟上（背离）时发出反转信号：
- 顶部背离：价格创近 N 日新高，但成交量低于前一个高点的成交量（量跟不上价）
  -> 上涨动能衰竭，看跌，卖出。
- 底部背离：价格创近 N 日新低，但成交量低于前一个低点的成交量（缩量探底）
  -> 下跌动能衰竭，看涨，买入。

价格区域用前高/前低（摆动高低点），量用成交量（Volume，衡量资金参与度，
不受价格本身影响）。对比对象：当前极值的成交量 vs 上一段极值的成交量。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class VolumePriceDivergenceStrategy(BaseStrategy):
    """基于成交额与价格高低点背离的反转策略。"""

    def __init__(self, pivot_period: int = 20, vol_ma: int = 20, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.pivot_period = pivot_period  # 摆动高低点回看周期
        self.vol_ma = vol_ma

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        high = data["High"].astype(float)
        low = data["Low"].astype(float)
        close = data["Close"].astype(float)
        volume = data["Volume"].astype(float)

        n = len(data)
        signals = np.zeros(n, dtype=int)

        # 滚动窗口内的极值及其对应成交量（用成交量衡量资金参与度）
        win = self.pivot_period
        for i in range(2 * win, n):
            # 当前窗口最高/最低
            win_high = high[i - win:i]
            win_low = low[i - win:i]
            cur_high_i = int(win_high.values.argmax())
            cur_low_i = int(win_low.values.argmin())
            cur_high = high[cur_high_i]
            cur_low = low[cur_low_i]
            # 前一个窗口（i-win 之前的 win 根）
            prev_high = high[i - 2 * win:i - win]
            prev_low = low[i - 2 * win:i - win]
            if prev_high.empty or prev_low.empty:
                continue
            prev_high_i = int(prev_high.values.argmax())
            prev_low_i = int(prev_low.values.argmin())
            prev_high = prev_high.values[prev_high_i]
            prev_low = prev_low.values[prev_low_i]
            # 前一段极值处的成交量
            prev_vol_h = volume[i - 2 * win + prev_high_i]
            prev_vol_l = volume[i - 2 * win + prev_low_i]

            # 当前极值处的成交量
            cur_vol_h = volume[cur_high_i]
            cur_vol_l = volume[cur_low_i]

            # 顶部背离：价格新高但成交量萎缩 -> 卖出
            if cur_high > prev_high and cur_vol_h < prev_vol_h * 0.9:
                signals[i] = -1
            # 底部背离：价格新低但成交量萎缩 -> 买入
            elif cur_low < prev_low and cur_vol_l < prev_vol_l * 0.9:
                signals[i] = 1

        return pd.Series(signals, index=data.index)
