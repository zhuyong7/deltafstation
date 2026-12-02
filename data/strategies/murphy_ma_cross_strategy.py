"""墨菲双移动平均线交叉策略（第九章）。

墨菲核心方法：两条移动平均线，短期线在长期线上方为多头、下方为空头。
金叉（短期线自下向上穿越长期线）买入，死叉（自上向下穿越）卖出。
快线取较敏感的短期均线，慢线取较稳健的长期均线。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class MurphyMACrossStrategy(BaseStrategy):
    """基于快慢两条移动平均线交叉的趋势跟踪策略。"""

    def __init__(self, fast: int = 10, slow: int = 30, ma_type: str = "sma", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.fast = fast
        self.slow = slow
        self.ma_type = ma_type  # sma 或 ema

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        close = data["Close"]
        if self.ma_type == "ema":
            fast_ma = ind.ema(close, self.fast)
            slow_ma = ind.ema(close, self.slow)
        else:
            fast_ma = ind.sma(close, self.fast)
            slow_ma = ind.sma(close, self.slow)

        prev_fast, prev_slow = fast_ma.shift(1), slow_ma.shift(1)
        # 金叉：前一日快线低于慢线，当日快线高于慢线
        golden = (prev_fast <= prev_slow) & (fast_ma > slow_ma)
        # 死叉：前一日快线高于慢线，当日快线低于慢线
        dead = (prev_fast >= prev_slow) & (fast_ma < slow_ma)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[golden.fillna(False)] = 1
        signals[dead.fillna(False)] = -1
        return signals
