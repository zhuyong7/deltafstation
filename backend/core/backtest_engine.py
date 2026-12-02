"""
回测引擎 - 基于 deltafq 量化框架实现
"""
import os
import math
import logging
import pandas as pd
from typing import Dict, Any, Optional
from deltafq.backtest import BacktestEngine as DeltaFqBacktestEngine
from deltafq.backtest.metrics import (
    calculate_returns,
    calculate_annualized_return,
    calculate_volatility,
    calculate_sharpe_ratio,
    calculate_max_drawdown,
    calculate_total_return,
    calculate_calmar_ratio,
)
from deltafq.strategy.base import BaseStrategy

from backend.core.utils.strategy_loader import load_strategy_class

logger = logging.getLogger("deltafstation.backtest")

# 路径常量
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
_DATA_RAW_FOLDER = os.path.join(_BASE_DIR, "data", "raw")


class BacktestEngine:
    """
    回测引擎 - 基于 deltafq 框架的封装
    
    提供统一的回测接口，封装 deltafq 的 BacktestEngine，
    使其与项目其他部分兼容。
    """
    
    def __init__(
        self,
        initial_capital: float = 100000,
        commission: float = 0.001,
        slippage: float = 0.0005,
    ) -> None:
        """
        初始化回测引擎
        
        Args:
            initial_capital: 初始资金
            commission: 交易费率
            slippage: 滑点率
        """
        self.initial_capital = initial_capital
        self.commission = commission
        self.slippage = slippage
        
        # 初始化 deltafq 回测引擎
        self._engine = DeltaFqBacktestEngine(
            initial_capital=self.initial_capital,
            commission=self.commission,
            slippage=self.slippage,
        )
        
        # 存储回测结果
        self.trades_df: pd.DataFrame = pd.DataFrame()
        self.values_df: pd.DataFrame = pd.DataFrame()
        self.metrics: Dict[str, Any] = {}
        self.values_metrics: pd.DataFrame = pd.DataFrame()
        # 网格策略专属结果（非网格策略保持空）
        self.grid_metrics: Dict[str, Any] = {}
        self.grid_params: Dict[str, Any] = {}
        # 当前 K线周期，供 _fix_non_daily_metrics 判断是否按“交易日”口径重算
        self.interval: str = "1d"
        # 日志器（run_backtest_from_file 里使用）
        self.logger = logger

    def _fix_non_daily_metrics(self, values_df, trades_df):
        """纠正非日线（分钟级）回测的指标口径，对网格/信号策略通用。

        deltafq 的 calculate_metrics 假设输入是“日”序列：
          - total_trading_days 取 values_df 行数 = K线根数（分钟下严重虚高）
          - 年化/夏普/波动用每根K线的收益按 252 期年化（分钟下严重失真）
        这里在 interval != 1d 时统一重算：
          - 以去重后的真实交易日数为分母重算所有“日均”指标
          - 先按天聚合出日收益/日净值曲线，再用与 deltafq 相同的 252 期口径
            重算 avg_daily_return / annualized_return / volatility / sharpe / max_drawdown 等
        values_df 需含 date + total_value 列（网格与信号分支均已提供）。
        """
        if (getattr(self, "interval", None) or "1d").lower() == "1d":
            return
        try:
            if not isinstance(values_df, pd.DataFrame) or values_df.empty:
                return
            dates = pd.to_datetime(values_df["date"]).dt.normalize()
            total_days = int(dates.nunique())
            if total_days <= 0:
                return

            # ---- 1. 逐日聚合净值曲线（取每日最后一根 bar 的 total_value）----
            equity_daily = (
                pd.DataFrame({"date": dates,
                              "equity": pd.to_numeric(values_df.get("total_value", 0), errors="coerce")})
                .groupby("date").last()["equity"].astype(float)
            )
            daily_ret = calculate_returns(equity_daily)  # 日收益（基于真实日净值）
            # total_return 用初始资金做基准：分钟网格首根 bar 就可能建仓，
            # 首日净值会低于初始资金，用首日净值做基准会把网格真实收益算偏。
            end_equity = float(equity_daily.iloc[-1])
            total_return = float(end_equity / float(self.initial_capital) - 1)

            # ---- 2. 逐日汇总加性指标（pnl / 手续费 / 成交额 / 成交笔数）----
            bar_pnl = pd.to_numeric(values_df.get("daily_pnl", 0), errors="coerce")
            total_pnl = float(pd.DataFrame({"date": dates, "pnl": bar_pnl}).groupby("date").sum()["pnl"].sum())

            tot_comm = tot_turnover = 0
            if isinstance(trades_df, pd.DataFrame) and not trades_df.empty and "timestamp" in trades_df.columns:
                tr = trades_df.copy()
                tr["date"] = pd.to_datetime(tr["timestamp"]).dt.normalize()
                tr["comm"] = pd.to_numeric(tr.get("commission", 0), errors="coerce")
                tr["turnover"] = (pd.to_numeric(tr.get("quantity", 0), errors="coerce").abs()
                                  * pd.to_numeric(tr.get("price", 0), errors="coerce"))
                # 只对数值列求和（date 是 datetime，不能 sum）
                tr = tr[["date", "comm", "turnover"]].groupby("date").sum()
                tot_comm = float(tr["comm"].sum())
                tot_turnover = float(tr["turnover"].sum())
            tot_trades = int(trades_df.shape[0]) if isinstance(trades_df, pd.DataFrame) else 0

            # ---- 3. 用与 deltafq 相同的 252 期口径，基于“日”序列重算 ----
            avg_daily_return = float(daily_ret.mean())
            annualized_return = calculate_annualized_return(daily_ret)
            volatility = calculate_volatility(daily_ret)
            sharpe_ratio = calculate_sharpe_ratio(daily_ret)
            max_drawdown = calculate_max_drawdown(equity_daily)
            calmar = calculate_calmar_ratio(annualized_return, max_drawdown)
            return_drawdown_ratio = calmar if math.isfinite(calmar) else (
                abs(annualized_return / max_drawdown) if max_drawdown else float("inf"))

            m = self.metrics
            m["total_trading_days"] = total_days
            m["avg_daily_return"] = avg_daily_return
            m["avg_daily_pnl"] = total_pnl / total_days
            m["avg_daily_commission"] = tot_comm / total_days
            m["avg_daily_turnover"] = tot_turnover / total_days
            m["avg_daily_trade_count"] = tot_trades / total_days
            m["total_return"] = total_return
            m["annualized_return"] = annualized_return
            m["volatility"] = volatility
            m["return_std"] = float(daily_ret.std())
            m["sharpe_ratio"] = sharpe_ratio
            m["max_drawdown"] = max_drawdown
            m["return_drawdown_ratio"] = return_drawdown_ratio
            m["_metrics_note"] = ("分钟级数据已按“交易日”口径重算："
                                  "total_trading_days 为去重交易日数，年化/夏普/波动基于日收益序列按252期计算")
        except Exception:
            pass

    def run_backtest(
        self,
        strategy: BaseStrategy,
        data: pd.DataFrame,
        symbol: str = "ASSET",
        strategy_name: Optional[str] = None,
    ) -> None:
        """
        运行回测
        
        Args:
            strategy: 策略实例（继承自 BaseStrategy）
            data: 历史数据 DataFrame，需包含 Date 索引和 Close 列
            symbol: 交易标的代码
            strategy_name: 策略名称
        """
        # 网格策略：自模拟，绕过 deltafq 全仓执行引擎。
        if hasattr(strategy, "run_grid"):
            capital = float(self.initial_capital)
            strategy.run_grid(data, capital)

            eq = strategy.grid_equity_df.reset_index().rename(columns={"Date": "date"})
            close = data["Close"].astype(float).values
            eq["position_value"] = eq["position"] * close
            eq["daily_pnl"] = eq["total_value"].diff().fillna(eq["total_value"].iloc[0] - capital)
            eq["price"] = close
            eq["signal"] = 0
            eq = eq[["date", "signal", "price", "cash", "position",
                     "position_value", "total_value", "daily_pnl"]]
            self.values_df = eq

            tr_cols = ["order_id", "symbol", "quantity", "price", "type", "timestamp",
                       "seq", "commission", "cost", "gross_revenue", "net_revenue", "profit_loss"]
            tr_out = pd.DataFrame(columns=tr_cols)
            # LIFO 持仓栈：买入压栈，卖出从栈顶（最近一次买入）开始消耗成本。
            # 动态锚点网格下，卖出天然对应最近买入（最低成本档），这样每笔卖出
            # 的盈亏还原为真实网格价差；按 k 配对会因锚点移动错位而算成 0。
            buy_stack: list = []  # 每项 [每股成本, 剩余数量]
            for _, t in strategy.grid_trades_df.iterrows():
                fee = float(t["price"]) * float(t["qty"]) * self.commission
                row = {"symbol": symbol, "quantity": int(t["qty"]),
                       "price": float(t["price"]), "type": t["side"],
                       "timestamp": t["Date"], "seq": t.get("seq"), "commission": fee}
                if t["side"] == "buy":
                    gross = float(t["qty"]) * float(t["price"])
                    cost = gross + fee
                    row["cost"] = cost
                    row["profit_loss"] = 0.0
                    buy_stack.append([cost / float(t["qty"]), float(t["qty"])])
                else:
                    gross = float(t["qty"]) * float(t["price"])
                    net = gross - fee
                    row["gross_revenue"] = gross
                    row["net_revenue"] = net
                    # 从栈顶消耗买入成本，计算已实现盈亏（支持部分消耗）
                    need_qty = float(t["qty"])
                    matched_cost = 0.0
                    while need_qty > 1e-9 and buy_stack:
                        unit_cost, qty = buy_stack[-1]
                        take = min(need_qty, qty)
                        matched_cost += take * unit_cost
                        need_qty -= take
                        qty -= take
                        if qty <= 1e-9:
                            buy_stack.pop()
                        else:
                            buy_stack[-1][1] = qty
                    row["profit_loss"] = net - matched_cost
                tr_out = pd.concat([tr_out, pd.DataFrame([row])], ignore_index=True)
            # calculate_metrics() 读的是 deltafq 引擎实例自身的 trades_df/values_df，
            # 因此网格结果必须同时写入 self._engine，否则指标读到的是初始空表。
            self.trades_df = tr_out
            self.values_df = eq
            self._engine.trades_df = tr_out
            self._engine.values_df = eq

            self.values_metrics, self.metrics = self._engine.calculate_metrics()
            # 分钟级：按“交易日”口径重算指标（deltafq 把 K线根数/每根K线收益误当日）
            self._fix_non_daily_metrics(self.values_df, self.trades_df)
            self.grid_metrics = getattr(strategy, "grid_metrics", {})
            self.grid_params = getattr(strategy, "grid_params", {})
            # 失败交易（资金不足/份额不足）转成前端可用结构
            failed_df = getattr(strategy, "grid_failed_df", None)
            if isinstance(failed_df, pd.DataFrame) and not failed_df.empty:
                failed_rows = []
                for _, f in failed_df.iterrows():
                    ts = f.get("Date")
                    if ts is not None:
                        ts = pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                    fail_rows_entry = {
                        "timestamp": ts,
                        "seq": f.get("seq"),
                        "side": f.get("side"),          # buy / sell
                        "k": f.get("k"),
                        "price": float(f.get("price", 0)),
                        "qty": int(f.get("qty", 0)),
                        "need": f.get("need"),          # 买入需资金
                        "cash": f.get("cash"),          # 当时可用资金
                        "reason": f.get("reason"),
                    }
                    failed_rows.append(fail_rows_entry)
                self.grid_metrics["failed_trades"] = failed_rows
            return

        # 生成策略信号并运行回测
        signals = strategy.generate_signals(data).astype(int)
        self.trades_df, self.values_df = self._engine.run_backtest(
            symbol=symbol,
            signals=signals,
            price_series=data["Close"],
            strategy_name=strategy_name or (strategy.name if hasattr(strategy, 'name') else "Strategy"),
        )
        
        # 计算指标
        self.values_metrics, self.metrics = self._engine.calculate_metrics()
        # 分钟级：按“交易日”口径重算指标（所有策略通用）
        self._fix_non_daily_metrics(self.values_df, self.trades_df)

    def get_trades_df(self) -> pd.DataFrame:
        """获取交易记录 DataFrame"""
        return self.trades_df
    
    def get_values_df(self) -> pd.DataFrame:
        """获取组合价值 DataFrame"""
        return self.values_df
    
    def get_metrics(self) -> Dict[str, Any]:
        """获取回测指标"""
        return self.metrics
    
    def get_values_metrics(self) -> pd.DataFrame:
        """获取每日指标 DataFrame"""
        return self.values_metrics

    @staticmethod
    def load_and_prepare_data(
        data_file: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> tuple[pd.DataFrame, str]:
        """
        加载并预处理数据
        
        Args:
            data_file: 数据文件名（相对于 data/raw 目录）
            start_date: 起始日期（可选）
            end_date: 结束日期（可选）
            symbol: 标的代码（可选，默认从文件名解析）
            
        Returns:
            tuple: (处理后的 DataFrame, symbol)
            
        Raises:
            FileNotFoundError: 如果数据文件不存在
            ValueError: 如果数据格式不正确
        """
        # 构建完整文件路径
        filepath = os.path.join(_DATA_RAW_FOLDER, data_file)
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"Data file not found: {data_file}")
        
        # 加载数据
        df = pd.read_csv(filepath)
        if df.empty:
            raise ValueError(f"Data file is empty: {data_file}")
        
        # 处理日期列
        if "Date" in df.columns:
            df["Date"] = pd.to_datetime(df["Date"])
            df = df.set_index("Date")
        elif not isinstance(df.index, pd.DatetimeIndex):
            raise ValueError("Data must have 'Date' column or DatetimeIndex")
        
        # 过滤日期范围
        if start_date and end_date:
            start = pd.to_datetime(start_date)
            # 结束日含当天全天（对日线同样安全，避免分钟数据漏掉结束日当天的 bar）。
            end = pd.to_datetime(end_date) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            df = df[(df.index >= start) & (df.index <= end)]
            if df.empty:
                raise ValueError(f"No data in date range: {start_date} to {end_date}")
        
        # 提取 symbol
        if not symbol:
            symbol = data_file.replace(".csv", "").split("_")[0]
        symbol = "ASSET" if not symbol or symbol.upper() == "ASSET" else symbol.upper()
        
        # 验证必要列
        if "Close" not in df.columns:
            raise ValueError("Data must contain 'Close' column")

        # 清洗无效价格：分钟级数据（如 baostock 非交易时段）常有 price=0 的填充行，
        # 会让 deltafq 信号引擎算 max_qty = int(cash/price) 时除零产生 infinity 而崩溃。
        price = pd.to_numeric(df["Close"], errors="coerce")
        bad = price.isna() | (price <= 0) | price.isin([float("inf"), float("-inf")])
        if bad.any():
            df = df[~bad]

        return df, symbol

    def run_backtest_from_file(
        self,
        strategy_id: str,
        data_file: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        symbol: Optional[str] = None,
        strategy_params: Optional[Dict[str, Any]] = None,
        interval: str = "1d",
        mode: str = "trigger",
    ) -> str:
        """
        从文件运行回测（高级接口）

        Args:
            strategy_id: 策略ID
            data_file: 数据文件名
            start_date: 起始日期（可选）
            end_date: 结束日期（可选）
            symbol: 标的代码（可选）
            strategy_params: 网格等策略的自定义参数（如 grid_size/lot_size/n_grids）
            interval: K线周期（如 1d/5m/15m/60m），用于分钟级指标口径修正

        Returns:
            str: 使用的 symbol
        """
        # 记录周期，供 _fix_non_daily_metrics 判断是否按“交易日”口径重算
        self.interval = (interval or "1d").lower()
        # 加载并预处理数据
        df, symbol = self.load_and_prepare_data(data_file, start_date, end_date, symbol)

        # 加载策略类并实例化
        self.logger.info(f"运行回测的strategy_id: {strategy_id}")
        strategy_class = load_strategy_class(strategy_id)
        # 网格策略按 mode 选择实现类：到价触发 GridStrategy / 成交驱动 GridTradeDrivenStrategy
        if strategy_id == "GridStrategy" and mode == "trade":
            strategy_class = load_strategy_class("GridTradeDrivenStrategy")
        strategy_obj = strategy_class()

        # 网格策略：实例化后注入前端传入的网格参数
        if hasattr(strategy_obj, "run_grid") and strategy_params:
            for k, v in strategy_params.items():
                # p0 映射到 grid_p0 属性名
                attr = "grid_p0" if k == "p0" else k
                if hasattr(strategy_obj, attr):
                    setattr(strategy_obj, attr, v)

        # 运行回测
        self.run_backtest(
            strategy=strategy_obj,
            data=df,
            symbol=symbol,
            strategy_name=strategy_id
        )

        return symbol


# 导出主要类
__all__ = ["BacktestEngine"]
