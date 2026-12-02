"""AmazingData 信息数据(公告/财务/股东/指数/行业/可转债)。"""
from __future__ import annotations

from typing import Any, Optional

from backend.core.amazingdata import AD


class Info:
    """对 InfoData 的薄封装，统一 local_path。"""

    def __init__(self, ad: Optional[AD] = None) -> None:
        self.ad = ad or AD()

    @property
    def _info(self):
        return self.ad.info

    @property
    def _lp(self):
        return self.ad.local_path

    # 公告 ---------------------------------------------------------------
    def announcement_stock_list(self, code_list, **kw):
        """公司公告列表。"""
        return self._info.get_announcement_stock_list(code_list, local_path=self._lp, **kw)

    def announcement_fund_list(self, code_list, **kw):
        return self._info.get_announcement_fund_list(code_list, local_path=self._lp, **kw)

    def announcement_bond_list(self, code_list, **kw):
        return self._info.get_announcement_bond_list(code_list, local_path=self._lp, **kw)

    # 财务 ----------------------------------------------------------------
    def income(self, code_list, **kw):
        """利润表。"""
        return self._info.get_income(code_list, local_path=self._lp, **kw)

    def balance_sheet(self, code_list, **kw):
        """资产负债表。"""
        return self._info.get_balance_sheet(code_list, local_path=self._lp, **kw)

    def cash_flow(self, code_list, **kw):
        """现金流量表。"""
        return self._info.get_cash_flow(code_list, local_path=self._lp, **kw)

    # 股东 / 股本 ---------------------------------------------------------
    def share_holder(self, code_list, **kw):
        """十大股东。"""
        return self._info.get_share_holder(code_list, local_path=self._lp, **kw)

    def equity_structure(self, code_list, **kw):
        """股本结构。"""
        return self._info.get_equity_structure(code_list, local_path=self._lp, **kw)

    # 指数 / 行业 ----------------------------------------------------------
    def index_constituent(self, code_list):
        """指数成分股。code_list 如 ['000300.SH']。"""
        return self._info.get_index_constituent(code_list, local_path=self._lp)

    def industry_constituent(self, code_list):
        """行业成分。"""
        return self._info.get_industry_constituent(code_list, local_path=self._lp)

    # 可转债 --------------------------------------------------------------
    def kzz_issuance(self, code_list):
        return self._info.get_kzz_issuance(code_list, local_path=self._lp)


__all__ = ["Info"]
