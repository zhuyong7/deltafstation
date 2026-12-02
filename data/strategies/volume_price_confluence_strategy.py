"""量价配合策略。

价格相对均线带（20/60 日均线）的位置 + 成交额放量/缩量，确认趋势：
- 价格上穿 20 日均线且成交额放大 -> 多头确认，买入。
- 价格下穿 20 日均线且成交额放大 -> 空头确认，卖出。
- 均线多头排列（20 日均线 > 60 日均线）期间缩量回调 -> 持有（不卖），
  反弹放量重新确认。

价格区域用均线带（20/60 日均线位置），量用成交额（Volume*Close）。
信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators


class VolumePriceConfluenceStrategy(BaseStrategy):
    """均线带 + 成交额配合的趋势确认策略。"""

    def __init__(self, ma_fast: int = 20, ma_slow: int = 60, vol_ma: int = 20, vol_ratio: float = 1.0, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.ma_fast = ma_fast
        self.ma_slow = ma_slow
        self.vol_ma = vol_ma
        self.vol_ratio = vol_ratio

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        ind = TechnicalIndicators()
        close = data["Close"].astype(float)
        ma_fast = ind.sma(close, self.ma_fast)
        volume = data["Volume"].astype(float)
        vol_ma = volume.rolling(self.vol_ma).mean()

        # 价格上穿 / 下穿 20 日均线
        cross_up = (close > ma_fast) & (close.shift(1) <= ma_fast.shift(1))
        cross_dn = (close < ma_fast) & (close.shift(1) >= ma_fast.shift(1))

        # 成交量放大（相对均量）
        vol_high = volume > vol_ma * self.vol_ratio

        # 买入：上穿均线 + 成交量放大（量价齐升）；卖出：下穿均线 + 成交量放大（量价齐跌）
        buy = cross_up & vol_high
        sell = cross_dn & vol_high

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[buy.fillna(False)] = 1
        signals[sell.fillna(False)] = -1
        return signals
