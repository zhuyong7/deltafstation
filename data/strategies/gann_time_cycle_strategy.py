"""威廉·江恩时间周期策略（基于《江恩股市定律》时间周期理论）。

江恩核心理念：价格运动遵循可识别的时间周期，在周期的关键节点（周期
末/转折处）市场容易发生趋势转向。通过观察价格动量在周期节点上的转向
来预判行情拐点。

价格时序落地：
- 以固定周期 length 划分时间窗口，在每个周期节点（窗口末尾）观察
  价格动量方向；
- 周期末动量由负转正（周期转折、转多）-> 买入；
- 周期末动量由正转负（周期转折、转空）-> 卖出。
体现"时间周期节点定方向"的江恩思想。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class GannTimeCycleStrategy(BaseStrategy):
    """基于江恩时间周期节点动量转向的策略。"""

    def __init__(self, length: int = 20, lookback: int = 5, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.length = length      # 周期长度（时间窗口）
        self.lookback = lookback  # 动量回看周期

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        close = data["Close"]
        momentum = (close / close.shift(self.lookback) - 1)
        n = len(data)
        signals = np.zeros(n, dtype=int)

        for i in range(self.length, n):
            # 周期节点：当前位置是长度为 length 的窗口末尾
            if (i - self.length + 1) % self.length != 0:
                continue
            # 周期末动量方向
            mom_now = momentum.iloc[i]
            mom_prev = momentum.iloc[i - 1]
            if pd.isna(mom_now) or pd.isna(mom_prev):
                continue
            # 周期末动量由负转正 -> 周期转折、买入
            if mom_prev <= 0 and mom_now > 0:
                signals[i] = 1
            # 周期末动量由正转负 -> 周期转折、卖出
            elif mom_prev >= 0 and mom_now < 0:
                signals[i] = -1

        return pd.Series(signals, index=data.index)
