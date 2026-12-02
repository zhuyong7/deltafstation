"""蜡烛图形态加权统揽聚合策略。

与 CandleAllStrategy（等权净票）不同，本策略按每个形态的技术强度赋予不同
权重：强反转形态（吞没、启明/黄昏星、刺透/乌云盖顶等）权重高，弱信号或
罕见形态（孕线、三星等）权重低，再以加权净分聚合：

    加权净分 = Σ(买入票 × 权重) - Σ(卖出票 × 权重)
    加权净分 >= buy_threshold  -> 买入（1）
    加权净分 <= -sell_threshold -> 卖出（-1）
    其余                        -> 持有（0）

权重可按构造参数整体缩放或逐项覆盖，默认内置一套按形态强度的权重。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any, Dict, List
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy

from backend.core.utils.strategy_loader import load_strategy_class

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

# 默认权重：按形态技术强度，强反转高、弱/罕见低
_DEFAULT_WEIGHTS: Dict[str, float] = {
    "CandleEngulfStrategy": 3.0,        # 吞没：主要反转
    "CandlePiercingStrategy": 2.5,      # 刺透/乌云盖顶/反击线
    "CandleStarStrategy": 3.0,          # 启明/黄昏星：主要反转
    "CandleHammerStrategy": 2.5,        # 锤子/上吊线
    "CandleReversalStrategy": 1.5,      # 孕线/平头/捉腰带等：较弱反转
    "CandleContinuationStrategy": 1.5,  # 窗口/三法/三兵等：持续
    "CandleDojiStrategy": 2.0,          # 十字线：重要反转
    "CandleStarDojiStrategy": 2.5,      # 十字启明/黄昏星/弃婴
    "CandleLongtermReversalStrategy": 2.0,  # 三山/塔形等：长期反转
    "CandleContinuationGapStrategy": 1.5,  # 跳空持续
    "CandleThreeStarStrategy": 1.0,     # 三星：罕见
}


class CandleWeightedStrategy(BaseStrategy):
    """按形态强度加权聚合全部蜡烛图策略的综合信号策略。"""

    def __init__(
        self,
        weights: Dict[str, float] = None,
        buy_threshold: float = 3.0,
        sell_threshold: float = 3.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.weights = dict(weights) if weights else dict(_DEFAULT_WEIGHTS)
        self.buy_threshold = buy_threshold
        self.sell_threshold = sell_threshold
        self._children: List[BaseStrategy] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        loaded = []
        for cls_name in _CANDLE_STRATEGY_CLASSES:
            try:
                cls = load_strategy_class(cls_name)
                loaded.append((cls_name, cls()))
            except Exception:
                continue
        self._children = loaded
        self._loaded = True

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        self._ensure_loaded()
        n = len(data)
        buy_score = np.zeros(n, dtype=float)
        sell_score = np.zeros(n, dtype=float)

        for cls_name, child in self._children:
            w = self.weights.get(cls_name, 1.0)
            sig = child.generate_signals(data)
            buy_score += w * (sig.values == 1)
            sell_score += w * (sig.values == -1)

        net = buy_score - sell_score
        signals = np.zeros(n, dtype=int)
        signals[net >= self.buy_threshold] = 1
        signals[net <= -self.sell_threshold] = -1
        return pd.Series(signals, index=data.index)
