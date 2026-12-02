"""蜡烛图其它反转形态策略（第六章）。

覆盖书中第六章的一批反转形态，多为较弱或中等强度的反转信号：
- 孕线形态：长实体后跟被其包容的小实体，趋势可能衰竭反转。
- 十字孕线形态：长实体后跟十字线，属主要反转信号。
- 平头顶部/平头底部：相邻两根端点（最高/最低）接近，配合趋势背景反转。
- 捉腰带线：开盘秃脚阳线（看涨）/ 开盘秃头阴线（看跌）。
- 三只乌鸦：连续三根依次下降的阴线，看跌。
- 向上跳空二只乌鸦：上涨跳空后两根小阴线，看跌。
- 流星形态：小实体在上端、长上影，上涨后看跌。
- 倒锤子线：小实体在下端、长上影，下跌后看涨。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleReversalStrategy(BaseStrategy):
    """基于孕线、平头、捉腰带、三只乌鸦、流星等形态的反转策略。"""

    def __init__(self, big_body_ratio: float = 0.5, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # 实体占当日价格区间的比例 >= 该值，视为"长实体"
        self.big_body_ratio = big_body_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        def is_doji(oo, cc, body):
            # 十字线：实体极小（开收几乎相等）
            return body <= 1e-6 or abs(cc - oo) <= 1e-9

        for i in range(1, n):
            p_o, p_c = o[i - 1], c[i - 1]
            p_hi, p_lo = h[i - 1], low[i - 1]
            cur_o, cur_c = o[i], c[i]
            cur_hi, cur_lo = h[i], low[i]
            p_body = abs(p_c - p_o)
            cur_body = abs(cur_c - cur_o)
            p_range = p_hi - p_lo
            cur_range = cur_hi - cur_lo
            if p_body <= 0 or cur_body <= 0:
                continue

            prev_down = p_c < p_o
            prev_up = p_c > p_o
            cur_up = cur_c > cur_o
            cur_down = cur_c < cur_o

            # 十字孕线 / 孕线形态：前一根长实体包含当前小实体
            if p_body >= p_range * self.big_body_ratio:
                p_lo_b, p_hi_b = min(p_o, p_c), max(p_o, p_c)
                cur_lo_b, cur_hi_b = min(cur_o, cur_c), max(cur_o, cur_c)
                contained = (cur_lo_b >= p_lo_b and cur_hi_b <= p_hi_b)

                # 十字孕线：当前为十字线，属主要反转
                if contained and is_doji(cur_o, cur_c, cur_body):
                    signals[i] = -1 if prev_up else 1
                # 普通孕线：当前为小实体，趋势衰竭
                elif contained and cur_body < p_body * 0.7:
                    signals[i] = -1 if prev_up else 1

            # 平头顶部：上涨后，两根最高点接近 -> 看跌
            if prev_up and abs(cur_hi - p_hi) <= p_range * 0.01 and signals[i] == 0:
                signals[i] = -1
            # 平头底部：下跌后，两根最低点接近 -> 看涨
            elif prev_down and abs(cur_lo - p_lo) <= p_range * 0.01 and signals[i] == 0:
                signals[i] = 1

            # 捉腰带线
            if signals[i] == 0:
                upper = max(cur_hi - max(cur_o, cur_c), 0)
                lower = max(min(cur_o, cur_c) - cur_lo, 0)
                # 看涨捉腰带：长阳、几乎无下影（秃脚）
                if cur_up and lower <= cur_body * 0.1 and cur_body >= cur_range * self.big_body_ratio:
                    if prev_down:  # 下跌后出现更有意义
                        signals[i] = 1
                # 看跌捉腰带：长阴、几乎无上影（秃头）
                elif cur_down and upper <= cur_body * 0.1 and cur_body >= cur_range * self.big_body_ratio:
                    if prev_up:  # 上涨后出现更有意义
                        signals[i] = -1

            # 流星形态：小实体在上端、长上影，上涨后看跌
            if signals[i] == 0 and prev_up:
                upper = max(cur_hi - max(cur_o, cur_c), 0)
                lower = max(min(cur_o, cur_c) - cur_lo, 0)
                if cur_body <= cur_range * 0.3 and upper >= cur_body * 2 and lower <= cur_body:
                    signals[i] = -1

            # 倒锤子线：小实体在下端、长上影，下跌后看涨
            if signals[i] == 0 and prev_down:
                upper = max(cur_hi - max(cur_o, cur_c), 0)
                lower = max(min(cur_o, cur_c) - cur_lo, 0)
                if cur_body <= cur_range * 0.3 and upper >= cur_body * 2 and lower <= cur_body:
                    signals[i] = 1

            # 三只乌鸦：连续三根依次下降的阴线，看跌
            if i >= 2 and signals[i] == 0:
                a_o, a_c = o[i - 2], c[i - 2]
                b_o, b_c = o[i - 1], c[i - 1]
                if (a_c < a_o and b_c < b_o and cur_down
                        and c[i - 2] > c[i - 1] > cur_c
                        and b_o >= min(a_o, a_c) and b_o <= max(a_o, a_c)
                        and cur_o >= min(b_o, b_c) and cur_o <= max(b_o, b_c)):
                    signals[i] = -1

            # 向上跳空二只乌鸦：上涨跳空后两根小阴线，看跌
            if i >= 2 and signals[i] == 0:
                a_o, a_c = o[i - 2], c[i - 2]
                b_o, b_c = o[i - 1], c[i - 1]
                a_body = abs(a_c - a_o)
                b_body = abs(b_c - b_o)
                a_up = a_c > a_o
                if (a_up and a_body >= (h[i - 2] - low[i - 2]) * self.big_body_ratio
                        and b_o > h[i - 2] and b_c < b_o
                        and cur_down and cur_c < b_c
                        and b_body < a_body and cur_body < a_body):
                    signals[i] = -1

        return pd.Series(signals, index=data.index)
