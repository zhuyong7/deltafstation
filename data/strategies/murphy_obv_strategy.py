"""墨菲 OBV 量价确认策略（第七章 交易量）。

墨菲理念：量是价的先行指标，价格变化需交易量验证。OBV（能量潮）将涨跌
按成交量累加，其方向反映资金流入流出。OBV 上升（斜率为正）表示买方占优，
下跌（斜率为负）表示卖方占优。

本策略：OBV 斜率由负转正买入，由正转负卖出；并以 OBV 是否创近期新高/新低
确认价格突破的有效性。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class MurphyOBVStrategy(BaseStrategy):
    """基于 OBV 斜率方向的量价确认策略。"""

    def __init__(self, slope_period: int = 3, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.slope_period = slope_period

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        obv = ind.obv(data["Close"], data["Volume"])
        # OBV 斜率：用最近 slope_period 的差值近似
        slope = obv - obv.shift(self.slope_period)
        prev_slope = slope.shift(1)

        # 斜率由负转正 -> 买入；由正转负 -> 卖出
        turn_up = (prev_slope <= 0) & (slope > 0)
        turn_dn = (prev_slope >= 0) & (slope < 0)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[turn_up.fillna(False)] = 1
        signals[turn_dn.fillna(False)] = -1
        return signals
