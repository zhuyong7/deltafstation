"""墨菲 KDJ（随机指标）交叉策略（第十章 摆动指数）。

墨菲理念：随机指标衡量收盘价在近期价格区间中的位置。K 线自下向上穿越 D 线
（金叉）买入，自上向下穿越（死签）卖出。常结合超买超卖（80/20）判断时机。
本策略以 K/D 交叉为主信号。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class MurphyKDJStrategy(BaseStrategy):
    """基于 KDJ 的 K 线与 D 线交叉策略。"""

    def __init__(self, n: int = 9, m1: int = 3, m2: int = 3, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.n = n
        self.m1 = m1
        self.m2 = m2

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        kdj = ind.kdj(data["High"], data["Low"], data["Close"], n=self.n, m1=self.m1, m2=self.m2)
        k, d = kdj["k"], kdj["d"]

        prev_k, prev_d = k.shift(1), d.shift(1)
        # 金叉：前一日 K 低于 D，当日 K 高于 D
        golden = (prev_k <= prev_d) & (k > d)
        # 死叉：前一日 K 高于 D，当日 K 低于 D
        dead = (prev_k >= prev_d) & (k < d)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[golden.fillna(False)] = 1
        signals[dead.fillna(False)] = -1
        return signals
