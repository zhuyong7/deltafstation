"""蜡烛图形态少数服从多数统揽聚合策略。

与净票阈值（投票）、加权净分不同，本策略按"参与票数占比"判定：
对每根 K 线，统计实际给出非零信号的子策略数量作为参与票数，
买入票数或卖出票数超过参与票数的半数，即输出对应信号。

    total = 买入票数 + 卖出票数（参与票数）
    买入票数 >= total * buy_ratio  -> 买入（1）
    卖出票数 >= total * sell_ratio -> 卖出（-1）
    否则                            -> 持有（0）

与净票法的区别：例如 6 买 5 卖，净票仅 +1（净票法可能不触发），
但买入票占参与票的多数（多数法判买入）。buy_ratio/sell_ratio 默认 0.5。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any, List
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


class CandleMajorityStrategy(BaseStrategy):
    """少数服从多数聚合全部蜡烛图策略的综合信号策略。"""

    def __init__(
        self,
        buy_ratio: float = 0.5,
        sell_ratio: float = 0.5,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        # 某方向票数占参与票数的比例达到该值即触发
        self.buy_ratio = buy_ratio
        self.sell_ratio = sell_ratio
        self._children: List[BaseStrategy] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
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
        self._ensure_loaded()
        n = len(data)
        buy_votes = np.zeros(n, dtype=int)
        sell_votes = np.zeros(n, dtype=int)

        for child in self._children:
            sig = child.generate_signals(data)
            buy_votes += (sig.values == 1).astype(int)
            sell_votes += (sig.values == -1).astype(int)

        total = buy_votes + sell_votes  # 参与票数
        signals = np.zeros(n, dtype=int)
        # 需至少有一票参与，且某方向达到占比要求
        participate = total > 0
        buy_win = participate & (total > 0) & (buy_votes >= total * self.buy_ratio)
        sell_win = participate & (sell_votes >= total * self.sell_ratio)
        # 两者同时满足（平票且比例<=0.5）时，优先判买入
        signals[buy_win] = 1
        signals[sell_win & ~buy_win] = -1
        return pd.Series(signals, index=data.index)
