"""墨菲 RSI 超买超卖策略（第十章 摆动指数）。

墨菲理念：RSI 在 0~100 间波动，通常以 70 为超买、30 为超卖阈值。
RSI 自下向上穿越超卖线（30）买入，自上向下穿越超买线（70）卖出。
摆动指数用于判断超买超卖与短期时机，结合趋势方向使用更有效。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class MurphyRSIStrategy(BaseStrategy):
    """基于 RSI 超买超卖穿越的摆动指标策略。"""

    def __init__(self, period: int = 14, oversold: float = 30, overbought: float = 70, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.period = period
        self.oversold = oversold
        self.overbought = overbought

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        rsi = ind.rsi(data["Close"], period=self.period)

        prev_rsi = rsi.shift(1)
        # 自下向上穿越超卖线
        buy = (prev_rsi <= self.oversold) & (rsi > self.oversold)
        # 自上向下穿越超买线
        sell = (prev_rsi >= self.overbought) & (rsi < self.overbought)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[buy.fillna(False)] = 1
        signals[sell.fillna(False)] = -1
        return signals
