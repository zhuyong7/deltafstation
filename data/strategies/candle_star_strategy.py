"""蜡烛图星线反转策略。

识别两种经典三根 K 线反转形态，均含一根"星线"（实体较小、与前一根实体存在跳空）：
- 启明星：下跌趋势后出现（大阴线 -> 小实体星线 -> 大阳线），预示见底回升 -> 买入。
- 黄昏星：上涨趋势后出现（大阳线 -> 小实体星线 -> 大阴线），预示见顶回落 -> 卖出。

星线与前一根实体不重叠（价格跳空）才算成立；第三根需为反向大实体，确认反转力度。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class CandleStarStrategy(BaseStrategy):
    """基于启明星/黄昏星形态的反转策略。"""

    def __init__(self, star_body_ratio: float = 0.5, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # 星线实体占前一根实体的比例上限，超过则不算"小实体星线"
        self.star_body_ratio = star_body_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        o = pd.to_numeric(data["Open"], errors="coerce").values
        c = pd.to_numeric(data["Close"], errors="coerce").values
        n = len(data)
        signals = np.zeros(n, dtype=int)

        for i in range(2, n):
            b1_o, b1_c = o[i - 2], c[i - 2]   # 第一根（趋势背景）
            b2_o, b2_c = o[i - 1], c[i - 1]   # 第二根（星线）
            b3_o, b3_c = o[i], c[i]           # 第三根（确认反转）

            body1 = abs(b1_c - b1_o)
            body2 = abs(b2_c - b2_o)
            body3 = abs(b3_c - b3_o)
            if body1 <= 0 or body2 <= 0 or body3 <= 0:
                continue

            # 星线实体需明显小于前一根
            if body2 > body1 * self.star_body_ratio:
                continue
            # 星线与前一根实体不重叠（存在跳空）
            lo1, hi1 = min(b1_o, b1_c), max(b1_o, b1_c)
            lo2, hi2 = min(b2_o, b2_c), max(b2_o, b2_c)
            if not (hi2 < lo1 or hi1 < lo2):
                continue

            # 启明星：前阴（下跌背景）-> 星线 -> 大阳确认
            if b1_c < b1_o and b3_c > b3_o and body3 > body1:
                signals[i] = 1
            # 黄昏星：前阳（上涨背景）-> 星线 -> 大阴确认
            elif b1_c > b1_o and b3_c < b3_o and body3 > body1:
                signals[i] = -1

        return pd.Series(signals, index=data.index)
