"""蜡烛图持续形态策略（第七章）。

持续形态预示趋势休整后延续原方向：
- 窗口：向上跳空看涨（买入）、向下跳空看跌（卖出）。
- 上升三法：长阳 + 中间小实体 + 长阳确认，看涨持续（买入）。
- 下降三法：长阴 + 中间小实体 + 长阴确认，看跌持续（卖出）。
- 白色三兵：三根依次上升的阳线，看涨（买入）。
- 前方受阻/停顿形态：三兵势头减弱（实体递减或小实体），看跌警告（卖出）。
- 分手线：两根同开市价、颜色相反的蜡烛线，看涨/看跌持续。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleContinuationStrategy(BaseStrategy):
    """基于窗口、三法、白色三兵、分手线等持续形态的策略。"""

    def __init__(self, big_body_ratio: float = 0.6, small_body_ratio: float = 0.4, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.big_body_ratio = big_body_ratio   # 实体占价格区间 >= 该值，视为长实体
        self.small_body_ratio = small_body_ratio  # 实体占价格区间 <= 该值，视为小实体

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        def body_ratio(i):
            rng = h[i] - low[i]
            return abs(c[i] - o[i]) / rng if rng > 0 else 0.0

        def upper_shadow(i):
            return max(h[i] - max(o[i], c[i]), 0)

        for i in range(1, n):
            p_o, p_c = o[i - 1], c[i - 1]
            p_hi, p_lo = h[i - 1], low[i - 1]
            cur_o, cur_c = o[i], c[i]
            cur_hi, cur_lo = h[i], low[i]
            cur_body = abs(cur_c - cur_o)
            prev_up = p_c > p_o
            prev_down = p_c < p_o
            cur_up = cur_c > cur_o
            cur_down = cur_c < cur_o

            # ---- 上升三法（看涨持续）----
            if i >= 4 and signals[i] == 0:
                first = i - 4
                first_lo, first_hi = low[first], h[first]
                if (c[first] > o[first] and body_ratio(first) >= self.big_body_ratio
                        and cur_up and cur_body >= (cur_hi - cur_lo) * self.big_body_ratio
                        and c[i] > c[first] and cur_o > c[i - 1]):
                    # 中间三根均为小实体且落在第一根价格范围内
                    ok = all(body_ratio(j) <= self.small_body_ratio
                             and low[j] >= first_lo and h[j] <= first_hi
                             for j in (i - 3, i - 2, i - 1))
                    if ok:
                        signals[i] = 1

            # ---- 下降三法（看跌持续）----
            if i >= 4 and signals[i] == 0:
                first = i - 4
                if (c[first] < o[first] and body_ratio(first) >= self.big_body_ratio
                        and cur_down and cur_body >= (cur_hi - cur_lo) * self.big_body_ratio
                        and c[i] < c[first] and cur_o < c[i - 1]):
                    ok = all(body_ratio(j) <= self.small_body_ratio
                             and low[j] >= low[first] and h[j] <= h[first]
                             for j in (i - 3, i - 2, i - 1))
                    if ok:
                        signals[i] = -1

            # ---- 白色三兵系列（三根阳线）----
            if i >= 2 and signals[i] == 0:
                a_o, a_c = o[i - 2], c[i - 2]
                b_o, b_c = o[i - 1], c[i - 1]
                three_up = (a_c > a_o and b_c > b_o and cur_up
                            and c[i - 2] < c[i - 1] < c[i])
                if three_up:
                    a_body, b_body = abs(a_c - a_o), abs(b_c - b_o)
                    # 前方受阻：实体递减，或后两根上影线偏长 -> 看跌警告
                    weaker = (cur_body < b_body < a_body) or (upper_shadow(i - 1) > b_body) or (upper_shadow(i) > cur_body)
                    # 停顿形态：前两根长阳、第三根小阳 -> 看跌警告
                    stall = (a_body >= (h[i - 2] - low[i - 2]) * self.big_body_ratio
                             and b_body >= (h[i - 1] - low[i - 1]) * self.big_body_ratio
                             and cur_body <= (cur_hi - cur_lo) * self.small_body_ratio)
                    if weaker or stall:
                        signals[i] = -1
                    else:
                        signals[i] = 1

            # ---- 分手线（持续）----
            if signals[i] == 0 and abs(cur_o - p_o) <= (abs(p_c - p_o) + abs(cur_c - cur_o)) * 0.01:
                # 看涨分手线：前阴后阳，阳线秃脚
                if prev_down and cur_up and max(cur_lo - min(cur_o, cur_c), 0) <= cur_body * 0.1:
                    signals[i] = 1
                # 看跌分手线：前阳后阴
                elif prev_up and cur_down:
                    signals[i] = -1

            # ---- 窗口（持续形态）----
            if signals[i] == 0:
                if cur_lo > p_hi:      # 向上跳空 -> 看涨
                    signals[i] = 1
                elif cur_hi < p_lo:    # 向下跳空 -> 看跌
                    signals[i] = -1

        return pd.Series(signals, index=data.index)
