"""墨菲单均线趋势跟踪策略（第九章 / 第四章趋势）。

墨菲理念：移动平均线是动态支撑/阻力，价格相对均线的位置指示趋势方向。
价格自下向上穿越均线买入（转多），自上向下穿越均线卖出（转空）；
价格持续位于均线上方持有多头、下方持有空头。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class MurphyMATrendStrategy(BaseStrategy):
    """基于价格与单条移动平均线相对位置的趋势跟踪策略。"""

    def __init__(self, period: int = 20, ma_type: str = "ema", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.period = period
        self.ma_type = ma_type

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        close = data["Close"]
        if self.ma_type == "ema":
            ma = ind.ema(close, self.period)
        else:
            ma = ind.sma(close, self.period)

        prev_close, prev_ma = close.shift(1), ma.shift(1)
        # 上穿：前收低于均线，当收高于均线 -> 买入
        cross_up = (prev_close < prev_ma) & (close > ma)
        # 下穿：前收高于均线，当收低于均线 -> 卖出
        cross_dn = (prev_close > prev_ma) & (close < ma)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[cross_up.fillna(False)] = 1
        signals[cross_dn.fillna(False)] = -1
        return signals
