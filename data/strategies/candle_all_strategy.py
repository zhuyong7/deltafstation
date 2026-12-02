"""蜡烛图形态统揽聚合策略。

动态加载本项目中全部蜡烛图形态策略，逐 bar 让每个子策略投票，
再按阈值聚合为一个综合信号，一个策略即可统揽所有蜡烛图形态：

    净票 = 买入票数 - 卖出票数
    净票 >= buy_threshold  -> 买入（1）
    净票 <= -sell_threshold -> 卖出（-1）
    其余                    -> 持有（0）

子策略列表涵盖书中各章形态：
吞没、刺透/乌云盖顶/反击线、启明/黄昏星、锤子/上吊线、
孕线/平头/捉腰带/三只乌鸦/流星/倒锤子、窗口/三法/白色三兵/分手线、
十字线、星线十字变体/弃婴、长期反转、跳空持续、三星。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any, List
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy

from backend.core.utils.strategy_loader import load_strategy_class

# 全部蜡烛图形态子策略类名
_CANDLE_STRATEGY_CLASSES: List[str] = [
    "CandleEngulfStrategy",
    "CandlePiercingStrategy",
    "CandleStarStrategy",
    "CandleHammerStrategy",
    "CandleReversalStrategy",
    "CandleContinuationStrategy",
    "CandleDojiStrategy",
    "CandleStarDojiStrategy",
    "CandleLongtermReversalStrategy",
    "CandleContinuationGapStrategy",
    "CandleThreeStarStrategy",
]


class CandleAllStrategy(BaseStrategy):
    """聚合全部蜡烛图形态策略的综合信号策略。"""

    def __init__(
        self,
        buy_threshold: int = 3,
        sell_threshold: int = 3,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        # 聚合阈值：净买入票达到 buy_threshold 买入，净卖出票达到 sell_threshold 卖出
        self.buy_threshold = buy_threshold
        self.sell_threshold = sell_threshold
        self._children: List[BaseStrategy] = []
        self._loaded = False

    def _ensure_loaded(self, data: pd.DataFrame) -> None:
        if self._loaded:
            return
        loaded = []
        for cls_name in _CANDLE_STRATEGY_CLASSES:
            try:
                cls = load_strategy_class(cls_name)
                loaded.append(cls())
            except Exception:
                continue
        self._children = loaded
        self._loaded = True

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        self._ensure_loaded(data)
        n = len(data)
        buy_votes = np.zeros(n, dtype=int)
        sell_votes = np.zeros(n, dtype=int)

        for child in self._children:
            sig = child.generate_signals(data)
            buy_votes += (sig.values == 1).astype(int)
            sell_votes += (sig.values == -1).astype(int)

        net = buy_votes - sell_votes
        signals = np.zeros(n, dtype=int)
        signals[net >= self.buy_threshold] = 1
        signals[net <= -self.sell_threshold] = -1
        return pd.Series(signals, index=data.index)
