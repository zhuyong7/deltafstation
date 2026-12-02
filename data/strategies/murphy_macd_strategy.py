"""墨菲 MACD 交叉策略（第十章 摆动指数 / 趋势指标）。

墨菲理念：MACD 由快慢两条 EMA 的差（MACD 线）及其信号线（MACD 的 EMA）构成。
MACD 线自下向上穿越信号线（金叉）买入，自上向下穿越（死叉）卖出。
MACD 兼具趋势与动量属性，是墨菲重点介绍的指标。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class MurphyMACDStrategy(BaseStrategy):
    """基于 MACD 线与信号线交叉的策略。"""

    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.fast = fast
        self.slow = slow
        self.signal = signal

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        close = data["Close"]
        ema_fast = ind.ema(close, self.fast)
        ema_slow = ind.ema(close, self.slow)
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=self.signal, adjust=False).mean()

        prev_macd, prev_sig = macd_line.shift(1), signal_line.shift(1)
        # 金叉：前一日 MACD 低于信号线，当日高于
        golden = (prev_macd <= prev_sig) & (macd_line > signal_line)
        # 死叉：前一日 MACD 高于信号线，当日低于
        dead = (prev_macd >= prev_sig) & (macd_line < signal_line)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[golden.fillna(False)] = 1
        signals[dead.fillna(False)] = -1
        return signals
