"""彼得·林奇 PEG 成长动量策略（基于《彼得·林奇的成功投资》《战胜华尔街》）。

林奇核心理念：PEG = 市盈率 / 盈利增长率，PEG < 1 表示增长快而估值不高，
是被低估的成长股，值得买入。长期持有可享复利。

在只有价格时序数据的回测中，用价格代理基本面：
- 盈利增长率 -> 近期价格动量（一段时间的涨幅），模拟盈利增长；
- 市盈率 -> 价格相对长期均线的偏离度（偏离越高越"贵"）。
PEG = 偏离度 / 动量。PEG < 阈值（被低估且增长快）买入；
动量转负或偏离过高（估值泡沫）卖出。

信号语义与 deltafq 一致：1 买入 / -1 卖出 / 0 持有。
"""
from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy


class LynchPEGStrategy(BaseStrategy):
    """基于林奇 PEG 思想的成长动量策略。"""

    def __init__(
        self,
        momentum_period: int = 20,
        ma_period: int = 60,
        peg_threshold: float = 1.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.momentum_period = momentum_period   # 动量回看周期（模拟盈利增长率）
        self.ma_period = ma_period               # 长期均线（模拟估值基准）
        self.peg_threshold = peg_threshold       # PEG < 该值视为被低估

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        close = data["Close"]
        # 动量：近期涨幅，模拟盈利增长率（%）
        momentum = (close / close.shift(self.momentum_period) - 1) * 100
        # 估值偏离：价格相对长期均线的偏离度，模拟"市盈率"
        bias = (close / close.rolling(self.ma_period).mean() - 1) * 100

        # PEG = 偏离度 / 动量；动量为 0 或接近 0 时 PEG 无意义，置为极大
        peg = bias / momentum.replace(0, np.nan)
        peg = peg.fillna(np.inf)

        prev_buy = (peg < self.peg_threshold)
        # 买入：PEG 从高于阈值回落到低于阈值（从贵变便宜且增长快）
        buy = (~prev_buy.shift(1).fillna(False)) & prev_buy
        # 卖出：动量转负（增长消失）或 PEG 过高（估值泡沫）
        sell = (momentum < 0) | (peg > self.peg_threshold * 2)

        signals = pd.Series(0, index=data.index, dtype=int)
        signals[buy.fillna(False)] = 1
        signals[sell.fillna(False)] = -1
        return signals
