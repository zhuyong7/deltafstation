"""蜡烛图三星形态策略（第八章）。

三星形态由三根十字线（或近似十字线）组成，中间为十字星线，属重大反转形态：
- 顶部三星：上涨趋势中，三根十字线，前后有跳空，预示顶部 -> 看跌，卖出。
- 底部三星：下跌趋势中，三根十字线，前后有跳空，预示底部 -> 看涨，买入。

由于形态罕见，放宽为：连续三根十字线，且整体处于一段趋势之后，
以第三根的方向背景判定反转方向。信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleThreeStarStrategy(BaseStrategy):
    """基于三星形态（三根十字线）的反转策略。"""

    def __init__(self, doji_threshold: float = 0.1, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.doji_threshold = doji_threshold

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        def is_doji(j):
            rng = h[j] - low[j]
            return rng > 0 and abs(c[j] - o[j]) <= rng * self.doji_threshold

        for i in range(2, n):
            # 连续三根均为十字线
            if not (is_doji(i - 2) and is_doji(i - 1) and is_doji(i)):
                continue

            # 趋势背景：以第一根之前一根的涨跌近似判断
            prev_o, prev_c = o[i - 3], c[i - 3]
            if i - 3 < 0:
                continue
            prev_up = prev_c > prev_o
            prev_down = prev_c < prev_o

            # 顶部三星：上涨后 -> 卖出；底部三星：下跌后 -> 买入
            if prev_up:
                signals[i] = -1
            elif prev_down:
                signals[i] = 1

        return pd.Series(signals, index=data.index)
