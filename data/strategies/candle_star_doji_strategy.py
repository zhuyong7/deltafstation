"""蜡烛图星线十字变体策略（第五章）。

星线形态的十字线变体与岛形反转：
- 十字启明星：长阴 -> 向下跳空的十字星 -> 长阳穿入前阴实体 -> 看涨，买入。
- 十字黄昏星：长阳 -> 向上跳空的十字星 -> 长阴穿入前阳实体 -> 看跌，卖出。
- 弃婴顶部：阳线 -> 向上跳空的十字线（影线不重叠）-> 向下跳空的阴线 -> 看跌，卖出。
- 弃婴底部：阴线 -> 向下跳空的十字线（影线不重叠）-> 向上跳空的阳线 -> 看涨，买入。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleStarDojiStrategy(BaseStrategy):
    """基于十字启明星、十字黄昏星、弃婴顶底形态的反转策略。"""

    def __init__(self, doji_threshold: float = 0.1, long_body_ratio: float = 0.6, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.doji_threshold = doji_threshold
        self.long_body_ratio = long_body_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        def is_doji(oo, cc, hi, lo):
            rng = hi - lo
            return rng > 0 and abs(cc - oo) <= rng * self.doji_threshold

        def body_big(oo, cc, hi, lo):
            rng = hi - lo
            return rng > 0 and abs(cc - oo) >= rng * self.long_body_ratio

        for i in range(2, n):
            # 第一根
            a_o, a_c, a_hi, a_lo = o[i - 2], c[i - 2], h[i - 2], low[i - 2]
            # 十字星线（第二根）
            b_o, b_c, b_hi, b_lo = o[i - 1], c[i - 1], h[i - 1], low[i - 1]
            if not is_doji(b_o, b_c, b_hi, b_lo):
                continue
            # 第三根
            cur_o, cur_c, cur_hi, cur_lo = o[i], c[i], h[i], low[i]
            cur_body = abs(cur_c - cur_o)

            a_body = abs(a_c - a_o)
            a_mid = (a_o + a_c) / 2.0
            a_lo_b, a_hi_b = min(a_o, a_c), max(a_o, a_c)
            b_lo_b, b_hi_b = min(b_o, b_c), max(b_o, b_c)
            cur_up = cur_c > cur_o
            cur_down = cur_c < cur_o

            # 十字启明星：前阴、星线向下跳空、阳线穿入前阴实体中点以上 -> 买入
            if (a_c < a_o and body_big(a_o, a_c, a_hi, a_lo)
                    and b_hi_b < a_lo_b and cur_up and cur_c > a_mid):
                signals[i] = 1
            # 十字黄昏星：前阳、星线向上跳空、阴线穿入前阳实体中点以下 -> 卖出
            elif (a_c > a_o and body_big(a_o, a_c, a_hi, a_lo)
                  and b_lo_b > a_hi_b and cur_down and cur_c < a_mid):
                signals[i] = -1
            # 弃婴顶部：前阳、十字线向上跳空(影线不重叠)、阴线向下跳空(影线不重叠) -> 卖出
            elif (a_c > a_o and b_lo > a_hi and cur_down and cur_hi < b_lo):
                signals[i] = -1
            # 弃婴底部：前阴、十字线向下跳空(影线不重叠)、阳线向上跳空(影线不重叠) -> 买入
            elif (a_c < a_o and b_hi < a_lo and cur_up and cur_lo > b_hi):
                signals[i] = 1

        return pd.Series(signals, index=data.index)
