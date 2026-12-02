"""蜡烛图刺透 / 乌云盖顶 / 反击线反转策略。

同属二根 K 线反转家族，第二根反向切入前一根实体或回到前收盘：
- 刺透形态：下跌后，阳线向下跳空开、收盘向上切入前阴实体中点以上 -> 看涨，买入。
- 乌云盖顶：上涨后，阴线向上跳空开、收盘向下切入前阳实体 -> 看跌，卖出。
- 看涨反击线：长阴后，阳线向下跳空开、收盘回到前收盘 -> 止跌，买入。
- 看跌反击线：长阳后，阴线向上跳空开、收盘回到前收盘 -> 见顶，卖出。
- 刺透未达中点（待入/切入/插入线）：阳线切入前阴实体但未过中点 -> 看跌，卖出。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandlePiercingStrategy(BaseStrategy):
    """基于刺透、乌云盖顶、反击线形态的反转策略。"""

    def __init__(self, tolerance: float = 0.002, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # 反击线"收盘回到前收盘"的相对容差（占前一根实体的比例）
        self.tolerance = tolerance

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        for i in range(1, n):
            p_o, p_c = o[i - 1], c[i - 1]
            p_hi, p_lo = h[i - 1], low[i - 1]
            cur_o, cur_c = o[i], c[i]
            p_body = abs(p_c - p_o)
            cur_body = abs(cur_c - cur_o)
            if p_body <= 0 or cur_body <= 0:
                continue
            p_mid = (p_o + p_c) / 2.0

            prev_down = p_c < p_o   # 前阴（下跌背景）
            prev_up = p_c > p_o     # 前阳（上涨背景）
            cur_up = cur_c > cur_o
            cur_down = cur_c < cur_o
            tol = p_body * self.tolerance

            # 刺透形态：前阴后阳，向下跳空，收盘切入前阴实体中点以上 -> 买入
            if prev_down and cur_up and cur_o < p_lo and cur_c > p_mid:
                signals[i] = 1
            # 乌云盖顶：前阳后阴，向上跳空，收盘切入前阳实体 -> 卖出
            elif prev_up and cur_down and cur_o > p_hi and cur_c < p_mid:
                signals[i] = -1
            # 刺透未达中点（待入/切入/插入线）：前阴后阳，向下跳空但未过中点 -> 看跌
            elif prev_down and cur_up and cur_o < p_lo and cur_c <= p_mid:
                signals[i] = -1
            # 看涨反击线：长阴后，阳线跳空下开、收盘回到前收盘 -> 买入
            elif prev_down and cur_up and cur_o < p_lo and abs(cur_c - p_c) <= tol:
                signals[i] = 1
            # 看跌反击线：长阳后，阴线跳空高开、收盘回到前收盘 -> 卖出
            elif prev_up and cur_down and cur_o > p_hi and abs(cur_c - p_c) <= tol:
                signals[i] = -1

        return pd.Series(signals, index=data.index)
