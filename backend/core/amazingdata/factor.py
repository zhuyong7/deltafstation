"""AmazingData 因子分析 (IC / 回归 / 分层 / 向量化回测 / 打分 / 预处理 / 加权)。"""
from __future__ import annotations

from typing import Any, Dict, Optional

import pandas as pd

from AmazingData.factor_analysis import (
    FactorPreProcessing,
    FactorWeighting,
    IcAnalysis,
    RegressionAnalysis,
    StockScorer,
    StratificationAnalysis,
    VectorizedBacktest,
)
from backend.core.amazingdata import AD


class Factor:
    def __init__(self, ad: Optional[AD] = None) -> None:
        self.ad = ad or AD()

    # 便捷：拉取收盘价(日 K close) 给因子类用
    def close_df(self, code_list, begin_date, end_date) -> pd.DataFrame:
        kl = self.ad.get_kline(code_list, begin_date, end_date)
        parts = [df for df in kl.values() if isinstance(df, pd.DataFrame) and not df.empty]
        close = pd.concat(parts, ignore_index=True)
        pivot = close.pivot(index="kline_time", columns="code", values="close")
        return pivot

    # IC ------------------------------------------------------------------
    def ic(self, factor: pd.DataFrame, factor_name: str, close: pd.DataFrame, ic_decay: int = 20):
        """factor: 宽表(行=日期, 列=代码)；close: 同型收盘价。返回 (ic_df, ic_indicator)。"""
        a = IcAnalysis(factor, factor_name, close, ic_decay=ic_decay)
        return a.cal_ic_df()

    def ic_indicator(self, factor, factor_name, close, ic_decay=20):
        return IcAnalysis(factor, factor_name, close, ic_decay=ic_decay).cal_ic_indicator()

    # 回归 ----------------------------------------------------------------
    def regression(self, factor, factor_name, close, benchmark_df=None):
        return RegressionAnalysis(factor, factor_name, close, benchmark_df)

    def factor_return(self, factor, factor_name, close, industry_dummies=None, market_value_df=None):
        return RegressionAnalysis(
            factor, factor_name, close
        ).cal_factor_return(industry_dummies, market_value_df)

    # 分层 ----------------------------------------------------------------
    def stratify(self, factor, close, group_num=5, ascending=True, benchmark=None, market_cap=None):
        sa = StratificationAnalysis(factor, close, group_num=group_num, ascending=ascending, benchmark=benchmark)
        sa.run(market_cap=market_cap)
        return sa

    # 向量化回测 ----------------------------------------------------------
    def backtest(self, factor, close, group_num=5, ascending=True, benchmark=None, market_cap=None):
        vb = VectorizedBacktest(factor, close, group_num=group_num, ascending=ascending, benchmark=benchmark)
        vb.run(market_cap=market_cap)
        return vb

    # 打分 ----------------------------------------------------------------
    def score(self, factor_data: Dict[str, pd.DataFrame], weights: Dict[str, float], top_n: int = 50):
        """factor_data: {因子名: 宽表}; weights: {因子名: 权重}。返回选中股票打分。"""
        s = StockScorer(factor_data)
        scores = s.score(weights)
        return s.select_top(scores, top_n=top_n)

    # 预处理 ----------------------------------------------------------------
    def preprocess(self, raw: pd.DataFrame):
        """返回 FactorPreProcessing, 链式调用 extreme_processing / neutralize_processing / scale_processing。"""
        return FactorPreProcessing(raw)

    # 加权 -----------------------------------------------------------------
    def weight_factors(self, factor_data: Dict[str, pd.DataFrame], method: str = "equal",
                       factor_return=None, factor_ic=None, window: int = 20):
        return FactorWeighting(factor_data).weighting(
            weight_method=method, factor_return=factor_return, factor_ic=factor_ic, window=window
        )


__all__ = ["Factor"]
