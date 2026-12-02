"""AmazingData 实时行情订阅 (回调式)。"""
from __future__ import annotations

from typing import List, Optional

from AmazingData.query_api.market_data import Period
from AmazingData.subscribe_api.on_data import SubscribeData

from backend.core.amazingdata import AD


class Subscribe:
    """包装 SubscribeData: 注册回调 + run 拉取。

    用法：
        sub = Subscribe()
        sub.on_kline(lambda data, err, **k: print("kline", err))
        sub.on_snapshot(lambda data, err: print("snap", err))
        sub.run(codes, period=Period.min5)
    """

    def __init__(self, ad: Optional[AD] = None) -> None:
        self.ad = ad or AD()
        self._sub = SubscribeData()

    # 注册回调
    def on_kline(self, cb) -> "Subscribe":
        self._sub.OnKLine = cb
        return self

    def on_snapshot(self, cb) -> "Subscribe":
        self._sub.OnMDSnapshot = cb
        return self

    def on_future_snapshot(self, cb) -> "Subscribe":
        self._sub.OnMDFutureSnapshot = cb
        return self

    def on_index_snapshot(self, cb) -> "Subscribe":
        self._sub.OnMDIndexSnapshot = cb
        return self

    def on_hkt_snapshot(self, cb) -> "Subscribe":
        self._sub.OnMDHKTSnapshot = cb
        return self

    def on_option_snapshot(self, cb) -> "Subscribe":
        self._sub.OnMDOptionSnapshot = cb
        return self

    def on_order_book(self, cb) -> "Subscribe":
        self._sub.OnMDOrderBook = cb
        return self

    def run(self, code_list: List[str], period: Optional[Period] = None, **kwargs) -> None:
        """注册代码并启动接收循环(阻塞, 内部 run())。"""
        self._sub.register(code_list, period=period, **kwargs)
        self._sub.run()


__all__ = ["Subscribe"]
