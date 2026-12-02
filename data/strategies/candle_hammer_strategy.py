"""蜡烛图锤子线反转策略。

锤子线与上吊线形态相同：小实体位于上端、下影线较长（通常 >= 实体的 2 倍）、上影线很短。
区别仅在于出现的位置与预示方向：
- 锤子线：下跌趋势后出现，预示见底回升 -> 买入。
- 上吊线：上涨趋势后出现，预示见顶回落 -> 卖出。

趋势背景用前一根 K 线的涨跌近似判断。信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleHammerStrategy(BaseStrategy):
    """基于锤子线/上吊线形态的反转策略。"""

    def __init__(self, shadow_ratio: float = 2.0, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # 下影线至少为实体的倍数
        self.shadow_ratio = shadow_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        for i in range(1, n):
            body = abs(c[i] - o[i])
            if body <= 0:
                continue
            upper = max(h[i] - max(o[i], c[i]), 0)
            lower = max(min(o[i], c[i]) - low[i], 0)
            # 小实体、长下影、短上影
            if lower < body * self.shadow_ratio or upper > body:
                continue

            prev_down = c[i - 1] < o[i - 1]   # 前一根阴线 -> 下跌背景
            prev_up = c[i - 1] > o[i - 1]     # 前一根阳线 -> 上涨背景

            # 锤子线：下跌后出现，看涨反转
            if prev_down:
                signals[i] = 1
            # 上吊线：上涨后出现，看跌反转
            elif prev_up:
                signals[i] = -1

        return pd.Series(signals, index=data.index)
