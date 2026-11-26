"""
数据管理模块
"""
import os
from datetime import datetime, timedelta

import pandas as pd

from deltafq.data import DataFetcher

# 支持的 K线周期
ALLOWED_INTERVALS = {'1d', '5m', '15m', '60m', '1m'}

# 各数据源支持的周期
# 如何选择？
# 如果你想做A股实盘量化交易：选择 MiniQMT（或标准版QMT、PTrade）。这是目前个人开发者进行程序化交易的主流且合规的路径。
# 如果你需要做A股历史回测或基本面研究：首选 Baostock。它免费、稳定、数据完整，是学习和研究的理想起点。
# 如果你需要分析美股、港股或进行跨市场研究：使用 yfinance。它是获取全球市场数据最便捷的免费工具，但要注意控制请求频率，
#     并做好数据可能中断的心理准备。
# 一个常见的组合是：用 Baostock 获取A股历史数据进行策略开发和回测，策略验证成功后，
#     再通过 MiniQMT 接入实盘进行自动化交易。对于全球市场研究，则用 yfinance 作为补充。
SOURCE_SUPPORTED_INTERVALS = {
    'yfinance': {'1d'},
    'baostock': {'1d', '5m', '15m', '60m'},
    'miniqmt': {'1m', '5m', '15m', '60m', '1d'},
}


class DataManager:
    """数据管理器"""

    def __init__(self, data_folder):
        self.data_folder = data_folder
        self.raw_folder = os.path.join(data_folder, 'raw')

        # 确保文件夹存在
        os.makedirs(self.raw_folder, exist_ok=True)

    @staticmethod
    def _canonicalize_symbol(symbol: str) -> str:
        """统一标的代码：baostock 保持 sh./sz. 小写，其余大写。"""
        s = (symbol or "").strip()
        if len(s) >= 3 and s[:3].lower() in ("sh.", "sz."):
            return s.lower()
        return s.upper()

    def _expected_filename(self, symbol, interval):
        """按周期生成精确文件名：1d 用 <SYMBOL>.csv，其余用 <SYMBOL>_<interval>.csv。"""
        sym = self._canonicalize_symbol(symbol)
        if interval == '1d':
            return f"{sym}.csv"
        return f"{sym}_{interval}.csv"

    def _validate_interval(self, source, interval):
        """校验数据源与周期组合是否受支持。"""
        interval = (interval or '1d').lower()
        if interval not in ALLOWED_INTERVALS:
            raise ValueError(f"Unsupported interval: {interval}")
        if interval not in SOURCE_SUPPORTED_INTERVALS.get(source, set()):
            supported = sorted(SOURCE_SUPPORTED_INTERVALS.get(source, set()))
            raise ValueError(f"Data source '{source}' supports intervals: {', '.join(supported)}")

    def _resolve_period_range(self, period):
        """将 period 转为 (start_date, end_date)。"""
        end_date = datetime.now().date()
        p = (period or "").strip().lower()
        if not p:
            return None, None
        if p == "max":
            return (end_date - timedelta(days=365 * 20)), end_date
        if p.endswith("y") and p[:-1].isdigit():
            return (end_date - timedelta(days=365 * int(p[:-1]))), end_date
        if p.endswith("mo") and p[:-2].isdigit():
            return (end_date - timedelta(days=30 * int(p[:-2]))), end_date
        if p.endswith("m") and p[:-1].isdigit():
            return (end_date - timedelta(days=30 * int(p[:-1]))), end_date
        if p.endswith("d") and p[:-1].isdigit():
            return (end_date - timedelta(days=int(p[:-1]))), end_date
        raise ValueError(f"Unsupported period: {period}")
    
    def save_data(self, df, filename, index=False):
        """保存数据到CSV文件"""
        filepath = os.path.join(self.raw_folder, filename)
        df.to_csv(filepath, index=index)
        return filepath
    
    def find_latest_file(self, symbol):
        """查找指定股票代码的最新日线文件。

        前缀匹配会同时命中 <SYMBOL>_5m.csv 等分钟文件，需排除带周期后缀的，
        只保留真正的日线文件（<SYMBOL>.csv），避免 1d 回测误读到分钟数据。
        """
        symbol_u = self._canonicalize_symbol(symbol).upper()
        candidates = []
        for filename in os.listdir(self.raw_folder):
            if not filename.lower().endswith('.csv'):
                continue
            if not filename.upper().startswith(symbol_u):
                continue
            # 排除周期后缀文件（如 SYMBOL_5m.csv），只认日线 SYMBOL.csv
            stem = filename[:-4]  # 去掉 .csv
            if '_' in stem:
                continue
            filepath = os.path.join(self.raw_folder, filename)
            stat = os.stat(filepath)
            candidates.append((stat.st_mtime, filename))

        if candidates:
            candidates.sort(reverse=True)
            return candidates[0][1]
        return None
    
    def get_file_info(self, symbol, interval='1d'):
        """获取指定股票代码的文件信息。

        1d 沿用原 find_latest_file 前缀逻辑（向后兼容）；
        分钟周期只查精确文件名，避免日线与分钟线互相命中。
        """
        interval = (interval or '1d').lower()
        if interval == '1d':
            latest_file = self.find_latest_file(symbol)
        else:
            latest_file = self._expected_filename(symbol, interval)
            if not os.path.exists(os.path.join(self.raw_folder, latest_file)):
                latest_file = None

        if not latest_file:
            return None

        df = pd.read_csv(os.path.join(self.raw_folder, latest_file), nrows=1)
        return {
            'id': latest_file,
            'filename': latest_file,
            'source': 'local',
            'interval': interval,
            'columns': list(df.columns)
        }

    def _standardize_dataframe(self, df, interval='1d'):
        """标准化数据框格式。

        1d 保持 %Y-%m-%d；分钟周期保留 %Y-%m-%d %H:%M:%S。
        """
        if 'Date' not in df.columns:
            df = df.reset_index().rename(columns={df.index.name or 'index': 'Date'})
        date_fmt = '%Y-%m-%d' if interval == '1d' else '%Y-%m-%d %H:%M:%S'
        df['Date'] = pd.to_datetime(df['Date']).dt.strftime(date_fmt)
        return df
    
    def _get_file_start_date(self, filename):
        """从文件中获取起始日期"""
        try:
            df_dates = pd.read_csv(os.path.join(self.raw_folder, filename), usecols=['Date'])
            if not df_dates.empty:
                return pd.to_datetime(df_dates['Date']).min().date()
        except:
            pass
        return (datetime.now() - timedelta(days=365*20)).date()
    
    def _get_file_date_range(self, filename):
        """从文件中获取日期范围"""
        try:
            df = pd.read_csv(os.path.join(self.raw_folder, filename), usecols=['Date'])
            if not df.empty:
                df['Date'] = pd.to_datetime(df['Date'])
                return df['Date'].min().date(), df['Date'].max().date()
        except:
            pass
        return None, None
    
    def fetch_data(self, symbol, start_date=None, end_date=None, period=None, update_existing=True, data_source=None, force_refresh=False, interval='1d'):
        """
        统一的数据获取方法，支持多种数据源和增量更新

        Args:
            symbol: 股票代码
            start_date: 起始日期（datetime.date 或 str）
            end_date: 结束日期（datetime.date 或 str）
            period: 时间周期（如 '1y', 'max'），与 start_date/end_date 二选一
            update_existing: 是否检查并更新已有文件
            data_source: 数据源，可选 yfinance/miniqmt/baostock，默认按旧逻辑自动选择
            force_refresh: 是否强制刷新（忽略本地范围命中，重新拉取并覆盖）
            interval: K线周期，可选 1d/5m/15m/60m/1m，默认 1d

        Returns:
            tuple: (filename, df, status, source) - 文件名、数据框、状态信息、数据源
        """
        symbol = self._canonicalize_symbol(symbol)
        selected_source = (data_source or "yfinance").strip().lower()
        if selected_source not in {"yfinance", "miniqmt", "baostock"}:
            raise ValueError(f"Unsupported data source: {data_source}")
        fetcher_source = {"yfinance": "yahoo", "miniqmt": "miniqmt", "baostock": "baostock"}[selected_source]

        interval = (interval or '1d').lower()
        self._validate_interval(selected_source, interval)

        # 转换日期格式
        if start_date and isinstance(start_date, str):
            start_date = datetime.fromisoformat(start_date).date()
        if end_date and isinstance(end_date, str):
            end_date = datetime.fromisoformat(end_date).date()
        if period:
            start_date, end_date = self._resolve_period_range(period)

        # 1. 检查本地文件（如果需要增量更新）
        latest_file = None
        if update_existing and not force_refresh:
            if interval == '1d':
                latest_file = self.find_latest_file(symbol)
            else:
                # 分钟周期只认精确文件名，避免跨周期误命中
                expected = self._expected_filename(symbol, interval)
                if os.path.exists(os.path.join(self.raw_folder, expected)):
                    latest_file = expected

            # 如果指定了日期范围，检查现有文件是否已包含所需日期范围
            if latest_file and start_date and end_date:
                file_start, file_end = self._get_file_date_range(latest_file)
                if file_start and file_end:
                    # 检查文件的日期范围是否包含所需的日期范围
                    if file_start <= start_date and file_end >= end_date:
                        # 日期范围已存在，直接返回文件
                        df = pd.read_csv(os.path.join(self.raw_folder, latest_file))
                        return latest_file, df, "exists", "local"
        
        # 2. 确定时间范围
        if latest_file and update_existing and not (start_date and end_date):
            # 从已有文件获取起始日期，更新到最新（仅在没有指定日期范围时）
            start_date = self._get_file_start_date(latest_file)
            end_date = datetime.now().date()
            status = "updated"
        else:
            # 首次下载或指定了日期范围（需要全量重新下载）
            if not start_date:
                start_date = (datetime.now() - timedelta(days=365*20)).date()
            if not end_date:
                end_date = datetime.now().date()
            status = "downloaded_full"

        # 3. 获取数据
        try:
            # 单日区间时 end_date 排他会导致当天数据取不到，故顺延一天保证包含当天
            if start_date and end_date and start_date == end_date:
                end_date = end_date + timedelta(days=1)
            fetcher = DataFetcher(source=fetcher_source)
            df = fetcher.fetch_data(
                symbol=symbol,
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
                interval=interval
            )
            source = selected_source
        except Exception as download_error:
            if latest_file:
                # 下载失败，返回已有文件
                df = pd.read_csv(os.path.join(self.raw_folder, latest_file))
                return latest_file, df, "using_local_on_error", "local"
            raise Exception(f"Failed to download data: {str(download_error)}")

        if df is None or df.empty:
            if latest_file:
                df = pd.read_csv(os.path.join(self.raw_folder, latest_file))
                return latest_file, df, "using_local_on_error", "local"
            raise ValueError(f"No data found for symbol {symbol}")

        # 4. 标准化数据格式（按周期保留日期粒度）
        df = self._standardize_dataframe(df, interval)

        # 4.5 按请求区间裁剪返回值：数据源（如 baostock 的 5m）只返回最近约 60 天，
        # 若不裁剪，不同的开始日期都会拿到同一块全量数据。保存的文件仍保留全量缓存。
        if start_date and end_date and 'Date' in df.columns:
            d = pd.to_datetime(df['Date'])
            sd = pd.to_datetime(start_date)
            ed = pd.to_datetime(end_date) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            df = df[(d >= sd) & (d <= ed)]
        if df.empty:
            raise ValueError(f"No data in requested range for symbol {symbol}")

        # 5. 保存文件（按周期命名：1d 用 SYMBOL.csv，分钟用 SYMBOL_<interval>.csv）
        filename = self._expected_filename(symbol, interval)
        self.save_data(df, filename, index=False)

        # 6. 清理旧文件（如果有）
        if latest_file and latest_file != filename:
            try:
                os.remove(os.path.join(self.raw_folder, latest_file))
            except:
                pass

        return filename, df, status, source
