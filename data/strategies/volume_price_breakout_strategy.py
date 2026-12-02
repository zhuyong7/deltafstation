"""量价突破策略。

价格突破近期前高/前低（摆动高低点）时，用成交量放量确认信号强度：
- 价格上破近 N 日最高价且成交量放大 -> 突破做多，买入。
- 价格跌破近 N 日最低价且成交量放大 -> 跌破做空，卖出。
量能未放大的突破视为假突破，不触发。

价格区域用前高/前低（真实阻力/支撑），量用成交量（Volume，衡量资金参与度，
不受价格本身影响，避免上涨中单价推高成交额造成的误判），均量周期 20。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class VolumePriceBreakoutStrategy(BaseStrategy):
    """突破前高/前低 + 成交额放量确认的策略。"""

    def __init__(self, breakout_period: int = 20, vol_ma: int = 20, vol_ratio: float = 1.2, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.breakout_period = breakout_period  # 前高/前低的回看周期
        self.vol_ma = vol_ma                    # 均量（成交额）周期
        self.vol_ratio = vol_ratio              # 放量阈值（当日成交额 / 均成交额）

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        close = data["Close"].astype(float)
        high = data["High"].astype(float)
        low = data["Low"].astype(float)
        # 成交量（衡量资金参与度，不受价格本身影响）
        volume = data["Volume"].astype(float)

        # 前高/前低：前 N 根的极值（不含当根）
        prior_high = high.shift(1).rolling(self.breakout_period).max()
        prior_low = low.shift(1).rolling(self.breakout_period).min()

        # 成交量放大（当日量 / 均量）
        vol_ma = volume.rolling(self.vol_ma).mean()
        vol_high = volume > vol_ma * self.vol_ratio

        # 上破前高 + 放量 -> 买入；跌破前低 + 放量 -> 卖出
        buy = (close > prior_high) & vol_high
        sell = (close < prior_low) & vol_high

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[buy.fillna(False)] = 1
        signals[sell.fillna(False)] = -1
        return signals
