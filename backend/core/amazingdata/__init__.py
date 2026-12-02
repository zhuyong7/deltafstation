"""
AmazingData (银河证券星耀数智) 统一封装。

用法：
    from backend.core.amazingdata import AD
    ad = AD()                # 自动登录(读环境变量/注册表)
    df = ad.get_kline(["600519.SH"], "20260101", "20261201")

子模块：
    market.py   行情数据 (K线 / Level-1 快照 / 实时 K 线)
    info.py     信息数据 (公告/财务/股东/指数/行业/可转债)
    factor.py   因子分析 (IC / 回归 / 分层 / 正交化 / 组合优化)
    trade.py    交易接口 (下单 / 撤单 / 查持仓委托成交资金 / 组合)
    subscribe.py 实时行情订阅 (OnMD* / OnKLine 回调)
"""
from __future__ import annotations

import os
from typing import Any, Optional

import AmazingData as ad
from AmazingData.query_api.base_data import BaseData
from AmazingData.query_api.market_data import MarketData, Period
from AmazingData.query_api.info_data import InfoData


class AD:
    """AmazingData 客户端：统一登录 + 各子模块聚合。"""

    def __init__(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
        auto_login: bool = True,
        local_path: Optional[str] = None,
    ) -> None:
        self.username = username or _reg_or_env("AD_USERNAME")
        self.password = password or _reg_or_env("AD_PASSWORD")
        self.host = host or _reg_or_env("AD_HOST")
        self.port = int(port if port is not None else _reg_or_env("AD_PORT"))
        self.local_path = local_path or "D://AmazingData_local_data//"
        self._market: Optional[MarketData] = None
        self._info: Optional[InfoData] = None
        if auto_login:
            self.login()

    def login(self) -> None:
        if not all([self.username, self.password, self.host, self.port]):
            raise RuntimeError("AD 缺少登录凭证；请设置 AD_USERNAME/AD_PASSWORD/AD_HOST/AD_PORT")
        ad.login(
            username=self.username,
            password=self.password,
            host=self.host,
            port=self.port,
        )
        self._market = None  # 登录后重建(依赖 session)
        self._info = None

    def logout(self) -> None:
        ad.logout(self.username or "")

    # 工厂方法 -----------------------------------------------------------

    @property
    def market(self) -> MarketData:
        if self._market is None:
            base = BaseData()
            cal = base.get_calendar()
            self._market = MarketData(calendar=cal)
        return self._market

    @property
    def info(self) -> InfoData:
        if self._info is None:
            self._info = InfoData()
        return self._info

    @property
    def base(self) -> BaseData:
        return BaseData()

    # 行情便捷方法 --------------------------------------------------------

    def get_code_list(self, security_type: str = "EXTRA_STOCK_A_SH_SZ") -> list:
        """全市场代码列表，如 EXTRA_STOCK_A_SH_SZ(沪深 A)、EXTRA_ETF、EXTRA_FUTURE。"""
        return self.base.get_code_list(security_type=security_type)

    def get_kline(
        self,
        code_list,
        begin_date: int,
        end_date: int,
        period=Period.day,
    ) -> dict:
        """历史 K 线。period 传 Period 枚举或其 .value；返回 {code: DataFrame}。"""
        p = period.value if hasattr(period, "value") else int(period)
        return self.market.query_kline(code_list, begin_date, end_date, period=p)

    def get_snapshot(self, code_list, begin_date: int, end_date: int, **kwargs) -> dict:
        """Level-1 快照；返回 {date: {code: DataFrame}}。"""
        return self.market.query_snapshot(code_list, begin_date, end_date, **kwargs)

    def get_calendar(self, data_type: str = "str", market: str = "SH") -> list:
        return self.base.get_calendar(data_type=data_type, market=market)


def _reg_or_env(name: str) -> Optional[str]:
    """先读环境变量，再读注册表 HKCU\\Environment；都没有返回 None。"""
    v = os.environ.get(name)
    if v:
        return v
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment")
        val, _ = winreg.QueryValueEx(key, name)
        return str(val)
    except (OSError, ImportError):
        return None


__all__ = ["AD"]
