"""蜡烛图长期反转形态策略（第六章）。

需较长周期的多根 K 线形态，预示主要趋势反转：
- 三山顶部/三尊顶部：三次试探同一高点，最高价接近，第三次后回落 -> 看跌，卖出。
- 三川底部/倒三尊底部：三次试探同一低点，最低价接近，第三次后反弹 -> 看涨，买入。
- 圆形顶部：上涨后小实体圆弧，最后向下跳空确认 -> 看跌，卖出。
- 平底锅底部（圆形底部）：下跌后小实体圆弧，最后向上跳空确认 -> 看涨，买入。
- 塔形顶部：连续长阳（左塔）后连续长阴（右塔） -> 看跌，卖出。
- 塔形底部：连续长阴（左塔）后连续长阳（右塔） -> 看涨，买入。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
import bisect
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleLongtermReversalStrategy(BaseStrategy):
    """基于三山/三川、圆形顶底、塔形顶底等长期反转形态的策略。"""

    def __init__(
        self,
        big_body_ratio: float = 0.6,
        small_body_ratio: float = 0.4,
        close_tolerance: float = 0.005,
        ext_window: int = 2,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.big_body_ratio = big_body_ratio
        self.small_body_ratio = small_body_ratio
        self.close_tolerance = close_tolerance
        self.ext_window = ext_window

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)
        w = self.ext_window

        # 预计算局部高点 / 局部低点索引
        local_highs, local_lows = [], []
        for j in range(w, n - w):
            seg_h = h[j - w:j + w + 1]
            seg_l = low[j - w:j + w + 1]
            if h[j] >= np.max(seg_h):
                local_highs.append(j)
            if low[j] <= np.min(seg_l):
                local_lows.append(j)

        for i in range(1, n):
            cur_o, cur_c = o[i], c[i]
            cur_hi, cur_lo = h[i], low[i]
            cur_range = cur_hi - cur_lo
            cur_body = abs(cur_c - cur_o)
            prev_hi, prev_lo = h[i - 1], low[i - 1]
            cur_up = cur_c > cur_o
            cur_down = cur_c < cur_o

            def body_ratio(j):
                rng = h[j] - low[j]
                return abs(c[j] - o[j]) / rng if rng > 0 else 0.0

            # ---- 三山顶部：最近三个局部高点最高价接近，当前收阴 -> 卖出 ----
            if cur_down:
                pos = bisect.bisect_right(local_highs, i)
                if pos >= 3:
                    idxs = local_highs[pos - 3:pos]
                    peak_hi = h[idxs]
                    if np.max(peak_hi) - np.min(peak_hi) <= np.mean(peak_hi) * self.close_tolerance:
                        signals[i] = -1

            # ---- 三川底部：最近三个局部低点最低价接近，当前收阳 -> 买入 ----
            if cur_up and signals[i] == 0:
                pos = bisect.bisect_right(local_lows, i)
                if pos >= 3:
                    idxs = local_lows[pos - 3:pos]
                    valley_lo = low[idxs]
                    if np.max(valley_lo) - np.min(valley_lo) <= np.mean(valley_lo) * self.close_tolerance:
                        signals[i] = 1

            # ---- 圆形顶部：前 5 根小实体圆弧，当前向下跳空 -> 卖出 ----
            if signals[i] == 0 and i >= 5 and cur_down and cur_hi < prev_lo:
                if all(body_ratio(j) <= self.small_body_ratio for j in range(i - 5, i)):
                    signals[i] = -1

            # ---- 平底锅底部：前 5 根小实体圆弧，当前向上跳空 -> 买入 ----
            if signals[i] == 0 and i >= 5 and cur_up and cur_lo > prev_hi:
                if all(body_ratio(j) <= self.small_body_ratio for j in range(i - 5, i)):
                    signals[i] = 1

            # ---- 塔形顶部：i-3/i-2 长阳，i-1/i 长阴 -> 卖出 ----
            if signals[i] == 0 and i >= 3 and cur_down:
                if (body_ratio(i - 3) >= self.big_body_ratio and c[i - 3] > o[i - 3]
                        and body_ratio(i - 2) >= self.big_body_ratio and c[i - 2] > o[i - 2]
                        and body_ratio(i - 1) >= self.big_body_ratio and c[i - 1] < o[i - 1]):
                    signals[i] = -1

            # ---- 塔形底部：i-3/i-2 长阴，i-1/i 长阳 -> 买入 ----
            if signals[i] == 0 and i >= 3 and cur_up:
                if (body_ratio(i - 3) >= self.big_body_ratio and c[i - 3] < o[i - 3]
                        and body_ratio(i - 2) >= self.big_body_ratio and c[i - 2] < o[i - 2]
                        and body_ratio(i - 1) >= self.big_body_ratio and c[i - 1] > o[i - 1]):
                    signals[i] = 1

        return pd.Series(signals, index=data.index)
