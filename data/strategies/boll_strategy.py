from typing import Any
import numpy as np
import pandas as pd
from deltafq.strategy.base import BaseStrategy
from deltafq.indicators import TechnicalIndicators
from deltafq.strategy import SignalGenerator


class BOLLStrategy(BaseStrategy):
    """基于布林带的交易策略，带带宽（波动率）过滤。

    带宽 = 上轨 - 下轨，反映市场波动率。带宽极度收窄说明进入盘整/蓄势，
    此时突破信号多为假突破。本策略在带宽收缩到低位时屏蔽信号，只有带宽
    从低位回升（开始扩张）且出现突破信号时才放行，回避横盘假突破。
    """

    def __init__(
        self,
        period: int = 10,
        std_dev: float = 1.5,
        contract_ratio: float = 0.8,
        expand_ratio: float = 1.0,
        bandwidth_ma: int = 20,
        enable_filter: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.period = period
        self.std_dev = std_dev
        # 带宽相对其均线：ratio = 带宽 / 带宽均线
        # ratio <= contract_ratio 视为极度收窄，屏蔽信号
        self.contract_ratio = contract_ratio
        # 带宽需从低位回升到 ratio >= expand_ratio 才认为开始扩张、放行突破
        self.expand_ratio = expand_ratio
        self.bandwidth_ma = bandwidth_ma
        # 是否启用波动率过滤；False 时返回原始突破信号
        self.enable_filter = enable_filter

    def generate_signals(self, data: pd.DataFrame) -> pd.Series:  # type: ignore[name-defined]
        # 计算布林带
        indicators = TechnicalIndicators()
        boll_bands = indicators.boll(
            data["Close"],
            period=self.period,
            std_dev=self.std_dev,
            method="sample"
        )

        # 生成原始突破信号
        signals = SignalGenerator()
        signal_series = signals.boll_signals(
            price=data["Close"],
            bands=boll_bands,
            method="cross_current"
        )

        # 波动率过滤：关闭时直接返回原始突破信号
        if not self.enable_filter:
            return signal_series

        # 带宽（波动率）过滤：仅在带宽从低位回升时放行突破信号
        bandwidth = boll_bands["upper"] - boll_bands["lower"]
        band_ma = bandwidth.rolling(self.bandwidth_ma).mean()
        ratio = bandwidth / band_ma
        # 带宽处于扩张中：当前 ratio 超过扩张阈值
        expanding = ratio >= self.expand_ratio
        # 是否经历过收窄（ratio 曾低于收缩阈值）——记录收窄发生后的时间点
        contract_mark = (ratio <= self.contract_ratio).cumsum()
        # 放行条件：当前处于扩张中，且是在某次收窄之后（即从低位回升）
        allow = expanding & (contract_mark > 0)

        gated = signal_series.copy()
        gated[~allow.fillna(False)] = 0

        return gated

