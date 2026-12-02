"""蜡烛图跳空类持续形态策略（第七章）。

以窗口（价格跳空）为核心的持续形态，预示趋势休整后延续：
- 向上跳空并列阴阳线：上涨中白线跳空、随后黑线收于白线实体之下 -> 看涨，买入。
- 向下跳空并列阴阳线：下跌中黑线跳空、随后白线收于黑线实体之上 -> 看跌，卖出。
- 高价位跳空突破：长阳后小实体密集区、再向上跳空 -> 看涨，买入。
- 低价位跳空突破：长阴后小实体密集区、再向下跳空 -> 看跌，卖出。
- 向上跳空并列阳线：两根大小相当、开市价相近的跳空白线 -> 看涨，买入。
- 向下跳空并列阳线：下跌中两根开市价相近的跳空白线 -> 看跌，卖出。
- 铺垫形态：形似向上跳空二只乌鸦，但末根白线跳空越过最后黑线 -> 看涨，买入。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleContinuationGapStrategy(BaseStrategy):
    """基于窗口及含窗口持续形态的策略。"""

    def __init__(self, big_body_ratio: float = 0.6, small_body_ratio: float = 0.4, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.big_body_ratio = big_body_ratio
        self.small_body_ratio = small_body_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        def body_ratio(j):
            rng = h[j] - low[j]
            return abs(c[j] - o[j]) / rng if rng > 0 else 0.0

        for i in range(1, n):
            p_o, p_c = o[i - 1], c[i - 1]
            p_hi, p_lo = h[i - 1], low[i - 1]
            cur_o, cur_c = o[i], c[i]
            cur_hi, cur_lo = h[i], low[i]
            cur_body = abs(cur_c - cur_o)
            cur_up = cur_c > cur_o
            cur_down = cur_c < cur_o
            prev_up = p_c > p_o
            prev_down = p_c < p_o

            # ---- 向上跳空并列阴阳线：前白跳空，当前黑线收于前白实体之下 -> 买入 ----
            if prev_up and cur_down and cur_o > p_hi and cur_c < p_o and signals[i] == 0:
                signals[i] = 1

            # ---- 向下跳空并列阴阳线：前黑跳空，当前白线收于前黑实体之上 -> 卖出 ----
            if prev_down and cur_up and cur_o < p_lo and cur_c > p_c and signals[i] == 0:
                signals[i] = -1

            # ---- 高价位跳空突破：长阳 + 小实体密集 + 当前向上跳空 -> 买入 ----
            if signals[i] == 0 and i >= 3 and cur_up and cur_lo > p_hi:
                if (body_ratio(i - 3) >= self.big_body_ratio and c[i - 3] > o[i - 3]
                        and all(body_ratio(j) <= self.small_body_ratio for j in range(i - 2, i))):
                    signals[i] = 1

            # ---- 低价位跳空突破：长阴 + 小实体密集 + 当前向下跳空 -> 卖出 ----
            if signals[i] == 0 and i >= 3 and cur_down and cur_hi < p_lo:
                if (body_ratio(i - 3) >= self.big_body_ratio and c[i - 3] < o[i - 3]
                        and all(body_ratio(j) <= self.small_body_ratio for j in range(i - 2, i))):
                    signals[i] = -1

            # ---- 向上跳空并列阳线：当前白线跳空，两根白线开市价相近 -> 买入 ----
            if signals[i] == 0 and prev_up and cur_up and cur_lo > p_hi and abs(cur_o - p_o) <= cur_body * 0.2:
                signals[i] = 1

            # ---- 向下跳空并列阳线：下跌中两根白线向下跳空、开市价相近 -> 卖出 ----
            if signals[i] == 0 and prev_up and cur_up and cur_hi < p_lo and abs(cur_o - p_o) <= cur_body * 0.2:
                signals[i] = -1

            # ---- 铺垫形态：长阳 + 向上跳空 + 两根小阴 + 当前白线越过最后黑线高点 -> 买入 ----
            if signals[i] == 0 and i >= 3 and cur_up:
                a_o, a_c = o[i - 3], c[i - 3]
                b_o, b_c = o[i - 2], c[i - 2]
                b2_o, b2_c = o[i - 1], c[i - 1]
                if (a_c > a_o and body_ratio(i - 3) >= self.big_body_ratio
                        and b_o > h[i - 3] and b_c < b_o
                        and b2_c < b2_o and b2_c < b_c
                        and (cur_lo > h[i - 1] or cur_c > h[i - 1])):
                    signals[i] = 1

        return pd.Series(signals, index=data.index)
