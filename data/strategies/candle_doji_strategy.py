"""蜡烛图十字线策略（第八章）。

十字线（开市价 ≈ 收市价）是重要的趋势反转信号，在揭示市场顶部方面尤其有效：
- 十字星：趋势中出现，上涨后看跌、下跌后看涨（底部需更多验证，此处简化）。
- 长腿十字线：上下影线均长，市场举棋不定，顶部反转（上涨后看跌）。
- 墓碑十字线：实体位于当日最低点、长上影，顶部反转（上涨后看跌）。
- 蜻蜓十字线：实体位于当日最高点、长下影，底部反转（下跌后看涨）。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleDojiStrategy(BaseStrategy):
    """基于十字线系列形态的反转策略。"""

    def __init__(
        self,
        doji_threshold: float = 0.1,
        long_shadow_ratio: float = 0.3,
        tiny_shadow_ratio: float = 0.05,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        # 实体占价格区间 <= 该值，视为十字线
        self.doji_threshold = doji_threshold
        # 影线占价格区间 >= 该值，视为长影线
        self.long_shadow_ratio = long_shadow_ratio
        # 影线占价格区间 <= 该值，视为极短影线
        self.tiny_shadow_ratio = tiny_shadow_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        h = pd.to_numeric(data["High"], errors="coerce").values
        low = pd.to_numeric(data["Low"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        for i in range(1, n):
            cur_o, cur_c = o[i], c[i]
            cur_hi, cur_lo = h[i], low[i]
            cur_range = cur_hi - cur_lo
            if cur_range <= 0:
                continue
            prev_up = c[i - 1] > o[i - 1]
            prev_down = c[i - 1] < o[i - 1]

            cur_body = abs(cur_c - cur_o)
            if cur_body > cur_range * self.doji_threshold:
                continue  # 不是十字线

            upper = max(cur_hi - max(cur_o, cur_c), 0)
            lower = max(min(cur_o, cur_c) - cur_lo, 0)
            upper_r = upper / cur_range
            lower_r = lower / cur_range

            # 墓碑十字线：无下影、长上影 -> 顶部反转
            if lower_r <= self.tiny_shadow_ratio and upper_r >= self.long_shadow_ratio:
                if prev_up:
                    signals[i] = -1
            # 蜻蜓十字线：无上影、长下影 -> 底部反转
            elif upper_r <= self.tiny_shadow_ratio and lower_r >= self.long_shadow_ratio:
                if prev_down:
                    signals[i] = 1
            # 长腿十字线：上下影均长 -> 顶部反转
            elif upper_r >= self.long_shadow_ratio and lower_r >= self.long_shadow_ratio:
                if prev_up:
                    signals[i] = -1
            # 普通十字星：上涨后看跌、下跌后看涨
            else:
                if prev_up:
                    signals[i] = -1
                elif prev_down:
                    signals[i] = 1

        return pd.Series(signals, index=data.index)
