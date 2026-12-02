"""AmazingData 组合优化 (均值-方差 / 风险模型 / 协方差调整)。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from AmazingData.portfolio_optimization import (
    CovarianceAdjuster,
    FactorReturnSolver,
    PortfolioOptimizer,
    SpecificRiskAdjuster,
)


class Portfolio:
    def __init__(self, stock_returns: pd.DataFrame) -> None:
        """stock_returns: 宽表(行=日期, 列=代码) 的单期收益率。"""
        self.returns = stock_returns

    def optimize(
        self,
        alpha: Union[pd.Series, np.ndarray],
        risk_cov: np.ndarray,
        specific_risk: Union[pd.Series, np.ndarray],
        factor_loadings,
        stock_list: Optional[List[str]] = None,
        objective: str = "max_utility",
        risk_aversion: float = 1.0,
        weight_bounds: Tuple[float, float] = (0.0, 0.05),
    ) -> pd.Series:
        """组合优化：返回目标权重。

        - alpha: 各股票预期收益
        - risk_cov: 风险模型协方差矩阵
        - specific_risk: 个股特质风险
        - factor_loadings: 因子载荷(数组或 {因子名: 序列})
        - objective: 'max_utility' / 'min_risk' / 'max_sharp' 等, 见 OptimizeObjective
        """
        opt = PortfolioOptimizer(
            alpha=alpha,
            risk_cov=risk_cov,
            specific_risk=specific_risk,
            factor_loadings=factor_loadings,
            stock_list=stock_list,
        )
        return opt.optimize(
            objective=objective,
            risk_aversion=risk_aversion,
            weight_bounds=weight_bounds,
        )

    def factor_return(self, factor_loadings: Dict[str, pd.DataFrame], market_value: pd.DataFrame):
        """由股票收益 + 因子载荷回归出因子收益(加权最小二乘)。"""
        s = FactorReturnSolver(self.returns, factor_loadings, market_value)
        s.cal_factor_return(method="wls", weight_method="float_value_inverse")
        return s

    def cov_adjuster(self, factor_return: pd.DataFrame, half_life: int = 60):
        """协方差调整器(EWMA / Newey-West / 特征值收缩)。"""
        return CovarianceAdjuster(factor_return, freq_scale=1.0).cal_ewma_cov(half_life=half_life)

    def specific_risk_adjuster(self, specific_return: pd.DataFrame, factor_loadings, market_value):
        """特质风险调整器。"""
        return SpecificRiskAdjuster(specific_return, factor_loadings, market_value).cal_newey_west()


__all__ = ["Portfolio"]
