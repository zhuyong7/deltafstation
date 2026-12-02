"""股票大作手（杰西·利弗莫尔）突破止损策略（基于《股票大作手回忆录》）。

利弗莫尔核心理念：顺势而为、耐心等突破、突破后入场、严格止损、
让利润奔跑。他在回忆录中反复强调：不要在震荡中交易，等价格突破关键
阻力/支撑再进场，并用明确的止损保护本金。

价格时序落地（趋势跟踪 + 移动止损）：
- 入场：价格向上突破近 N 日高点（阻力突破），顺势做多 -> 买入；
  价格向下突破近 N 日低点（支撑跌破）-> 卖出。
- 止损：持仓后若价格从入场点回撤超过 stop_pct，视为判断错误，离场。
  止损位随入场价动态移动，体现"严格止损、截断亏损"。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class TraderBreakoutStrategy(BaseStrategy):
    """基于大作手突破入场 + 动态止损的策略。"""

    def __init__(self, breakout_period: int = 20, stop_pct: float = 0.05, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.breakout_period = breakout_period   # 突破回看周期
        self.stop_pct = stop_pct                 # 回撤止损比例（如 0.05 = 5%）

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        high = data["High"]
        low = data["Low"]
        close = data["Close"]
        n = len(data)
        signals = np.zeros(n, dtype=int)

        upper = high.shift(1).rolling(self.breakout_period).max()
        lower = low.shift(1).rolling(self.breakout_period).min()

        # 记录持仓状态与入场价，用于动态止损
        position = 0          # 1 多头 / -1 空头 / 0 空仓
        entry_price = 0.0
        close_v = close.values

        for i in range(n):
            u = upper.iloc[i]
            lo = lower.iloc[i]
            c = close_v[i]

            # 动态止损：持仓后价格自入场价反向回撤超过阈值 -> 离场
            if position == 1 and entry_price > 0 and c < entry_price * (1 - self.stop_pct):
                signals[i] = -1
                position = 0
                entry_price = 0.0
                continue
            if position == -1 and entry_price > 0 and c > entry_price * (1 + self.stop_pct):
                signals[i] = 1
                position = 0
                entry_price = 0.0
                continue

            # 突破入场（空仓时）
            if position == 0 and pd.notna(u) and c > u:
                signals[i] = 1
                position = 1
                entry_price = c
            elif position == 0 and pd.notna(lo) and c < lo:
                signals[i] = -1
                position = -1
                entry_price = c

        return pd.Series(signals, index=data.index)
