"""彼得·林奇成长股趋势跟随策略（基于《彼得·林奇的成功投资》）。

林奇理念：挑选持续增长的成长股并长期持有，让复利发挥作用；买入后
不因短期波动轻易卖出，只在增长逻辑破坏（趋势转弱）时退出。

价格时序落地：
- 长期趋势向上（价格在中长期均线上方）且短期动量向上 -> 持有/买入成长股；
- 价格跌破长期均线（趋势破坏，增长逻辑不再成立）-> 卖出。
用双均线确认趋势，动量过滤假信号，体现"长期持有、顺势而为"。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class LynchGrowthTrendStrategy(BaseStrategy):
    """基于林奇成长股长期持有理念的趋势跟随策略。"""

    def __init__(self, long_ma: int = 60, short_ma: int = 20, momentum_period: int = 10, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.long_ma = long_ma
        self.short_ma = short_ma
        self.momentum_period = momentum_period

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        close = data["Close"]
        long_ma = ind.sma(close, self.long_ma)
        short_ma = ind.sma(close, self.short_ma)
        # 动量向上：短期涨幅为正
        momentum = (close / close.shift(self.momentum_period) - 1)

        # 趋势多头：价格在长期均线上方，且短期均线在长期均线上方（均线多头排列）
        trend_up = (close > long_ma) & (short_ma > long_ma) & (momentum > 0)
        # 趋势破坏：价格跌破长期均线
        trend_down = close < long_ma

        prev_up = trend_up.shift(1).fillna(False)
        # 从非多头转为多头 -> 买入
        buy = (~prev_up) & trend_up
        # 跌破长期均线 -> 卖出
        sell = trend_down.fillna(False)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[buy] = 1
        signals[sell] = -1
        return signals
