"""李大霄估值锚定低吸策略（基于《李大霄投资战略》）。

李大霄核心理念：以估值为锚判断市场高低，在估值低位（"钻石底"区域）
低吸布局、长期持有，估值高位时规避风险。市盈率是估值的核心指标。

价格时序落地（估值用价格历史分位数代理）：
- 估值 = 当前价格在滚动窗口内的分位数（0~100，越高越"贵"）；
- 估值分位低于低位阈值（估值低、底部区域）-> 低吸买入；
- 估值分位高于高位阈值（估值过高、风险区）-> 卖出规避。
体现"估值为锚、低位买入、高位离场"的长期价值投资思路。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class LiDaxiaoValuationStrategy(BaseStrategy):
    """基于李大霄估值锚定思想的低位低吸策略。"""

    def __init__(self, window: int = 120, low_pct: float = 20, high_pct: float = 80, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.window = window          # 估值分位的滚动窗口
        self.low_pct = low_pct        # 估值分位低于该值视为低位（买入区）
        self.high_pct = high_pct      # 估值分位高于该值视为高位（卖出区）

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        close = data["Close"]
        roll_min = close.rolling(self.window).min()
        roll_max = close.rolling(self.window).max()
        rng = (roll_max - roll_min).replace(0, np.nan)
        # 估值分位数：价格在窗口内的相对位置（0~100）
        valu = (close - roll_min) / rng * 100

        prev_buy = (valu < self.low_pct)
        # 买入：估值分位从高于低位阈值回落到低位（进入低估值区）
        buy = (~prev_buy.shift(1).fillna(False)) & prev_buy
        # 卖出：估值分位进入高位（估值过高，风险区）
        sell = valu > self.high_pct

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[buy.fillna(False)] = 1
        signals[sell.fillna(False)] = -1
        return signals
