"""墨菲唐奇安通道突破策略（第九章 四周规则 / 唐奇安通道）。

墨菲介绍的唐奇安通道：以最近 N 根 K 线的最高价（上轨）和最低价（下轨）
构成通道。价格创 N 日新高突破上轨买入（趋势启动），创 N 日新低跌破下轨卖出。
这是最经典的趋势跟踪突破法（海龟交易法则的源头）。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class MurphyDonchianStrategy(BaseStrategy):
    """基于唐奇安通道突破的趋势跟踪策略。"""

    def __init__(self, period: int = 20, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.period = period

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        high = data["High"]
        low = data["Low"]
        # 不含当日的 N 日最高/最低（前 N 根）
        upper = high.shift(1).rolling(self.period).max()
        lower = low.shift(1).rolling(self.period).min()

        close = data["Close"]
        # 突破上轨：收盘创 N 日新高
        break_up = close > upper
        # 跌破下轨：收盘创 N 日新低
        break_dn = close < lower

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[break_up.fillna(False)] = 1
        signals[break_dn.fillna(False)] = -1
        return signals
