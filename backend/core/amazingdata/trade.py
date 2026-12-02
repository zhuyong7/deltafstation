"""AmazingData 交易接口 (下单/撤单/查资金/持仓/委托/成交/组合)。

交易柜台在 ad.login() 内部已完成初始化(init_cgst), 无需单独再连。
账号(account_id)即柜台账号, 通常为 AD_USERNAME。
所有接口返回 (res, code): 成功 code='00000', 失败 code 为柜台错误码。
"""
from __future__ import annotations

from typing import Any, List, Optional, Tuple, Union

import pandas as pd

from AmazingData import trade_center as tc
from AmazingData.trade_center.interface.tgid_enum import PriceType, SideType

from backend.core.amazingdata import _reg_or_env, AD


class Trade:
    def __init__(
        self,
        account_id: Optional[str] = None,
        ad: Optional[AD] = None,
    ) -> None:
        self.ad = ad or AD()  # 确保已登录(柜台随之初始化)
        self.account_id = account_id or self.ad.username

    @staticmethod
    def _ok(res_code: Tuple[Any, Any]) -> bool:
        """(res, code): code 为 '00000' 或 None 视为成功。"""
        code = res_code[1]
        return code in ("00000", None)

    # 资金 ----------------------------------------------------------------
    def asset(self) -> pd.DataFrame:
        """资金。返回 (df, code) 中的 df; 失败时 df 为 None。"""
        res, code = tc.query_asset(self.account_id)
        return res

    def position(self, code: Optional[str] = None, request_num: int = 1000) -> pd.DataFrame:
        res, _ = tc.query_position(self.account_id, code=code, request_num=request_num)
        return res

    def orders(
        self,
        begin_date: str = "",
        end_date: str = "",
        code: Optional[str] = None,
        order_status=None,
        request_num: int = 1000,
    ) -> pd.DataFrame:
        res, _ = tc.query_order(
            self.account_id, begin_date, end_date, code=code,
            order_status=order_status, request_num=request_num,
        )
        return res

    def trades(self, begin_date: str = "", end_date: str = "", code: Optional[str] = None) -> pd.DataFrame:
        res, _ = tc.query_trade(self.account_id, begin_date, end_date, code=code)
        return res

    def max_qty(self, code: str, side: Union[str, SideType], limit_price: float) -> int:
        """按方向+限价可买的最大数量。"""
        s = self._coerce(SideType, side)
        res, _ = tc.query_max_qty(self.account_id, code, s, limit_price)
        return res

    def limit_order(
        self,
        code: str,
        side: Union[str, SideType],
        limit_price: float,
        volume: int,
        price_type: Union[str, PriceType] = PriceType.Limit,
    ) -> Tuple[Any, str]:
        """限价/市价下单。返回 (order_id_or_None, code)。code='00000' 成功。"""
        s = self._coerce(SideType, side)
        p = self._coerce(PriceType, price_type)
        return tc.insert_order(
            self.account_id, code, float(limit_price), int(volume), side=s, price_type=p,
        )

    def buy(self, code: str, limit_price: float, volume: int, price_type=PriceType.Limit):
        return self.limit_order(code, SideType.Buy, limit_price, volume, price_type)

    def sell(self, code: str, limit_price: float, volume: int, price_type=PriceType.Limit):
        return self.limit_order(code, SideType.Sell, limit_price, volume, price_type)

    def cancel(self, order_id: int) -> Any:
        """撤单。order_id 为柜台委托号。返回 (res, code)。"""
        return tc.cancel_order(order_id, self.account_id)

    def create_portfolio(self, name: str, begin_fund: float = 1_000_000.0, description: str = "") -> Any:
        res, _ = tc.create_portfolio(name, begin_fund=begin_fund, description=description)
        return res

    def list_portfolios(self, status: int = 1) -> pd.DataFrame:
        return tc.get_portfolio_list(status=status)

    @staticmethod
    def _coerce(enum, value):
        """str -> 枚举; 已是枚举则原样返回。"""
        if isinstance(value, enum):
            return value
        return enum[str(value)]


__all__ = ["Trade", "SideType", "PriceType"]
