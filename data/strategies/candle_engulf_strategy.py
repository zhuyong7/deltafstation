"""蜡烛图双线吞没反转策略。

识别两种经典二根 K 线反转形态：
- 看涨吞没：下跌趋势后，第二根阳线实体完全包裹前一根阴线实体，预示见底回升 -> 买入。
- 看跌吞没：上涨趋势后，第二根阴线实体完全包裹前一根阳线实体，预示见顶回落 -> 卖出。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleEngulfStrategy(BaseStrategy):
    """基于看涨/看跌吞没形态的反转策略。"""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        for i in range(1, n):
            prev_o, prev_c = o[i - 1], c[i - 1]
            cur_o, cur_c = o[i], c[i]
            prev_body = abs(prev_c - prev_o)
            cur_body = abs(cur_c - cur_o)
            if prev_body <= 0 or cur_body <= 0:
                continue

            prev_down = prev_c < prev_o       # 前一根为阴线
            prev_up = prev_c > prev_o         # 前一根为阳线
            cur_up = cur_c > cur_o           # 当前为阳线
            cur_down = cur_c < cur_o         # 当前为阴线

            # 看涨吞没：前阴后阳，阳线实体完全覆盖阴线实体
            if prev_down and cur_up and cur_c >= prev_o and cur_o <= prev_c:
                signals[i] = 1
            # 看跌吞没：前阳后阴，阴线实体完全覆盖阳线实体
            elif prev_up and cur_down and cur_c <= prev_o and cur_o >= prev_c:
                signals[i] = -1

        return pd.Series(signals, index=data.index)
