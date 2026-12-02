"""威廉·江恩角度线策略（基于《江恩股市定律》角度线理论）。

江恩核心理念：以 1×1 角度线（45 度线，价格变动单位 = 时间变动单位）
为核心，价格在角度线上方为多头、下方为空头。角度线是动态支撑/阻力，
价格向上突破上升角度线买入、向下跌破卖出。角度线随基准点平移延伸。

价格时序落地（用趋势回归近似角度线）：
- 以滚动窗口的低点拟合一条上升角度线（45 度基准：每单位时间上升
  基准斜率），价格位于线上方且向上突破线 -> 买入；
- 价格跌破该角度线 -> 卖出。
用价格相对拟合线的偏离与穿越，模拟江恩角度线的支撑阻力作用。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class GannAngleStrategy(BaseStrategy):
    """基于江恩 1×1 角度线的支撑阻力策略。"""

    def __init__(self, window: int = 30, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.window = window

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        low = data["Low"].values
        close = data["Close"].values
        n = len(data)
        signals = np.zeros(n, dtype=int)
        w = self.window

        # 每个位置用窗口内最低点作为上升角度线起点，按 45 度（斜率=1，
        # 以窗口内日均波动缩放）向未来延伸，得到该位置对应的角度线值。
        for i in range(n):
            if i < w:
                continue
            seg = low[i - w:i]
            base_low = np.min(seg)
            # 45 度斜率：用窗口内均价的日均变动近似单位时间的价格变动
            seg_close = close[i - w:i]
            daily_step = np.mean(np.abs(np.diff(seg_close))) if w > 1 else 1.0
            if daily_step <= 0:
                daily_step = 1.0
            # 角度线在位置 i 的取值：起点 + 斜率 × 已过去的时间
            angle_line = base_low + daily_step * w

            c_prev = close[i - 1]
            # 上穿角度线 -> 买入
            if c_prev <= angle_line and close[i] > angle_line:
                signals[i] = 1
            # 下穿角度线 -> 卖出
            elif c_prev >= angle_line and close[i] < angle_line:
                signals[i] = -1

        return pd.Series(signals, index=data.index)
