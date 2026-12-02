"""
数据管理 API（前缀 /api/data）：

- GET  /api/data/files           文件列表
- POST /api/data/files           上传 CSV 或按 symbol 拉取数据
- GET  /api/data/files/<filename>  文件详情/预览
- DELETE /api/data/files/<filename>  删除文件
- GET  /api/data/template        下载 CSV 模板
- GET  /api/data/live/<symbol>    实时行情，支持 ?source=&history=
- GET  /api/data/symbols/<symbol>/files  该标的对应数据文件信息
- POST /api/data/symbols/<symbol>/files  按标的拉取并创建/更新数据文件
- GET  /api/data/symbols/catalog  获取标的目录（读取本地 symbol_code_name_dict.json）
"""
from flask import Blueprint, request, jsonify, send_file, current_app, Response, stream_with_context
import os
import io
import json
import time
import threading
import importlib.util
from concurrent.futures import ProcessPoolExecutor, as_completed
import pandas as pd
from datetime import datetime, timedelta
from backend.core.data_manager import DataManager
from backend.core.live_data_manager import live_data_manager
from backend.core.utils.strategy_loader import load_strategy_class

# 排行报告落盘目录（相对项目根）
_RANK_REPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                                'data', 'results', 'etf_rank')
# 后台生成任务的运行状态（内存态，重启即重置；结果已落盘可复查）
_rank_report_state = {
    "running": False,
    "done": 0,
    "total": 0,
    "etfs_done": 0,
    "etfs_total": 0,
    "started_at": None,
}
_rank_report_lock = threading.Lock()

data_bp = Blueprint('data', __name__)

_GRID_STRATEGY_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    'data', 'strategies', 'grid_strategy.py')


def _load_grid_strategy_mod():
    """动态加载 grid_strategy 模块（进程内独立加载，供并行 worker 使用）。"""
    spec = importlib.util.spec_from_file_location('grid_strategy_mod_rank_proc', _GRID_STRATEGY_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rank_one_etf(task):
    """并行 worker：对单个 ETF 拉数并跑网格最优搜索。

    参数为可 pickle 的元组，避免闭包。返回结果 dict；拉数/推算失败返回 None。
    """
    symbol, name, capital, fee_rate, slippage_pct, data_source, start_date, end_date, interval, mode = task
    try:
        mod = _load_grid_strategy_mod()
        sweep_optimal = mod.sweep_optimal
        dm = DataManager(os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'data'))
        _, df, _, _ = dm.fetch_data(
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            update_existing=True,
            data_source=data_source,
            force_refresh=False,
            interval=interval
        )
        if not all(c in df.columns for c in ('High', 'Low', 'Close')):
            return {'_skipped': True, 'reason': 'no_data', 'symbol': symbol}
        opt = sweep_optimal(
            df, capital,
            fee_rate=fee_rate, slippage_pct=slippage_pct,
            start_date=start_date, end_date=end_date,
            symbol=symbol,
            mode=mode
        )
        return {
            "symbol": symbol,
            "name": name,
            "p0": opt.get("p0"),
            "grid_size": opt.get("grid_size"),
            "lot_size": opt.get("lot_size"),
            "n_grids": opt.get("n_grids"),
            "return_pct": opt.get("return_pct"),
            "final_equity": opt.get("final_equity"),
            "n_buys": opt.get("n_buys"),
            "n_sells": opt.get("n_sells"),
        }
    except ValueError as e:
        # 约束类错误（无有效参数组合、数据不足等）
        return {'_skipped': True, 'reason': 'constraint', 'symbol': symbol, 'message': str(e)}
    except Exception:
        # 拉数失败或其他异常
        return {'_skipped': True, 'reason': 'fetch', 'symbol': symbol}

def get_data_manager():
    """获取 DataManager 实例"""
    data_folder = current_app.config.get('DATA_FOLDER',
        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'data'))
    return DataManager(data_folder)


def _trading_days_ago(ref_date: str, n_days: int) -> str:
    """回推 n_days 个交易日：用最近一根日线的日历近似，跳过周末。

    简单实现：从 ref_date 往前跳过周六/周日，数够 n_days 个交易日。
    """
    d = pd.to_datetime(ref_date)
    count = 0
    while True:
        if d.weekday() < 5 and count > 0:
            count += 1
        elif d.weekday() < 5:
            count = 1
        if count >= n_days:
            break
        d -= pd.Timedelta(days=1)
    return d.strftime('%Y-%m-%d')


def _resolve_latest_trading_day(dm, symbol: str, end_date: str, data_source: str, interval: str) -> str:
    """把 end_date 对齐到数据源实际可用的最新交易日。

    拉一次指定区间的数据，取返回数据里的最大 Date 作为"实际截止日"；
    若拉不到数据则保持原 end_date。返回对齐后的日期字符串。
    """
    try:
        _, df, _, _ = dm.fetch_data(
            symbol=symbol, start_date=None, end_date=end_date,
            update_existing=True, data_source=data_source,
            force_refresh=False, interval=interval,
        )
        if df is None or df.empty or 'Date' not in df.columns:
            return end_date
        latest = pd.to_datetime(df['Date']).max()
        if latest is None or pd.isna(latest):
            return end_date
        return latest.strftime('%Y-%m-%d')
    except Exception:
        return end_date


def _run_rank_one_report(params: dict) -> None:
    """跑单个（mode, days）组合的排行并落盘。在后台线程里被串行调用。"""
    mode = params['mode']
    days = params['days']
    capital = float(params.get('capital') or 100000)
    data_source = params.get('data_source') or 'baostock'
    interval = params.get('interval') or '5m'
    fee_rate = float(params.get('fee_rate') or 0.0004)
    slippage_pct = float(params.get('slippage_pct') or 0.0003)
    requested_end_date = params.get('end_date') or datetime.now().strftime('%Y-%m-%d')
    # 自动对齐：把 end_date 回退到数据源实际可用的最新交易日（数据源可能没更新到当天）
    mod = _load_grid_strategy_mod()
    candidates = getattr(mod, 'T0_ETF_CANDIDATES', [])
    dm = DataManager(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'data'))
    end_date = requested_end_date
    resolved_latest = None
    if candidates:
        # 用第一个候选标的探测数据源最新交易日
        resolved_latest = _resolve_latest_trading_day(
            dm, candidates[0][0], requested_end_date, data_source, interval)
        end_date = resolved_latest
    # 交易日回溯：start_date = 对齐后的 end_date 往前 days 个交易日
    start_date = _trading_days_ago(end_date, days) if days and end_date else None
    tasks = [
        (symbol, name, capital, fee_rate, slippage_pct,
         data_source, start_date, end_date, interval, mode)
        for symbol, name in candidates
    ]
    total = len(tasks)
    max_workers = max(1, min(os.cpu_count() or 1, total)) if total else 1

    ranked = []
    skipped = []
    t0 = time.time()
    with _rank_report_lock:
        _rank_report_state['etfs_total'] = total
        _rank_report_state['etfs_done'] = 0
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(_rank_one_etf, task): task[0] for task in tasks}
        for future in as_completed(future_map):
            symbol = future_map[future]
            try:
                result = future.result()
            except Exception:
                skipped.append(symbol)
            else:
                if result.get('_skipped'):
                    skipped.append(symbol)
                else:
                    ranked.append(result)
            with _rank_report_lock:
                _rank_report_state['etfs_done'] += 1

    ranked.sort(key=lambda x: x.get('return_pct') or -1e9, reverse=True)
    report = {
        'mode': mode,
        'days': days,
        'capital': capital,
        'data_source': data_source,
        'interval': interval,
        'start_date': start_date,
        'end_date': end_date,
        # 实际截止日：数据源最新可用交易日；与请求的 end_date 不同时做对齐标注
        'requested_end_date': requested_end_date,
        'effective_end_date': end_date,
        'end_date_aligned': (resolved_latest is not None and resolved_latest != requested_end_date),
        'total': len(ranked),
        'skipped': skipped,
        'ranked': ranked,
        'elapsed_sec': round(time.time() - t0, 1),
        'generated_at': datetime.now().isoformat(),
    }

    # 落盘：文件名带生成日期（如 20261201），避免不同天的报告互相覆盖
    os.makedirs(_RANK_REPORT_DIR, exist_ok=True)
    date_tag = datetime.now().strftime('%Y%m%d')
    fname = f'{date_tag}_{mode}_{days}d.json'
    with open(os.path.join(_RANK_REPORT_DIR, fname), 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f'[排行报告] {mode}/{days}d 完成：成功 {len(ranked)}，跳过 {len(skipped)}，耗时 {report["elapsed_sec"]}s，已存盘 {fname}', flush=True)


def _generate_rank_reports(params: dict) -> None:
    """串行跑 6 个（mode × days）任务并落盘。后台线程入口。"""
    global _rank_report_state
    modes = ['trigger', 'trade']
    day_list = [1, 3, 5, 10, 30]
    total = len(modes) * len(day_list)
    with _rank_report_lock:
        _rank_report_state = {
            'running': True, 'done': 0, 'total': total,
            'started_at': datetime.now().isoformat(),
        }
    try:
        for m in modes:
            for d in day_list:
                _run_rank_one_report({**params, 'mode': m, 'days': d})
                with _rank_report_lock:
                    _rank_report_state['done'] += 1
    finally:
        with _rank_report_lock:
            _rank_report_state['running'] = False

def create_file():
    """创建/上传CSV数据文件（内部函数，由 create_file_from_source 调用）"""
    try:
        if 'file' not in request.files:
            return jsonify({'error': 'No file provided'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        if file and file.filename.endswith('.csv'):
            dm = get_data_manager()
            
            # 保存文件
            filename = file.filename
            filepath = os.path.join(dm.raw_folder, filename)
            file.save(filepath)
            
            # 验证CSV格式
            df = pd.read_csv(filepath)
            required_columns = ['Date', 'Open', 'High', 'Low', 'Close', 'Volume']
            
            if not all(col in df.columns for col in required_columns):
                os.remove(filepath)
                return jsonify({'error': f'CSV must contain columns: {required_columns}'}), 400
            
            return jsonify({
                'id': filename,
                'filename': filename,
                'rows': len(df),
                'columns': list(df.columns)
            }), 201
        
        return jsonify({'error': 'Invalid file type'}), 400
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@data_bp.route('/files', methods=['POST'])
def create_file_from_source():
    """
    从外部数据源获取数据并创建文件 - POST /api/data/files
    支持两种方式：
    1. 文件上传：multipart/form-data with 'file' field
    2. 从数据源下载：application/json with 'symbol' field
    """
    try:
        # 检查是否为文件上传
        if 'file' in request.files:
            return create_file()
        
        # 否则视为从数据源下载
        data = request.get_json() or {}
        symbol = data.get('symbol', '').upper()
        period = data.get('period', '1y')
        data_source = data.get('data_source')
        
        if not symbol:
            return jsonify({'error': 'Symbol is required when fetching from data source'}), 400
        
        dm = get_data_manager()
        filename, df, status, source = dm.fetch_data(
            symbol,
            period=period,
            update_existing=False,
            data_source=data_source
        )
        
        return jsonify({
            'id': filename,
            'filename': filename,
            'rows': len(df),
            'symbol': symbol,
            'period': period,
            'source': source
        }), 201
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@data_bp.route('/files', methods=['GET'])
def list_files():
    """获取数据文件列表 - GET /api/data/files"""
    try:
        dm = get_data_manager()
        
        if not os.path.exists(dm.raw_folder):
            return jsonify({'files': []})
        
        files = []
        for filename in os.listdir(dm.raw_folder):
            if filename.endswith('.csv'):
                filepath = os.path.join(dm.raw_folder, filename)
                file_stat = os.stat(filepath)
                files.append({
                    'id': filename,
                    'filename': filename,
                    'size': file_stat.st_size,
                    'modified': datetime.fromtimestamp(file_stat.st_mtime).isoformat()
                })
        
        return jsonify({'files': files})
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@data_bp.route('/files/<filename>', methods=['GET', 'DELETE'])
def handle_file(filename):
    """
    处理单个数据文件 - GET/DELETE /api/data/files/<filename>
    
    GET: 获取数据文件详情/预览
    DELETE: 删除数据文件
    """
    try:
        dm = get_data_manager()
        filepath = os.path.join(dm.raw_folder, filename)
        
        if not os.path.exists(filepath):
            return jsonify({'error': 'File not found'}), 404
        
        if request.method == 'GET':
            full = request.args.get('full', 'false').lower() == 'true'
            df = pd.read_csv(filepath)
            
            # 统一列名：首字母大写，防止大小写导致前端匹配失败
            df.columns = [col.capitalize() for col in df.columns]
            
            total_rows = len(df)
            columns = list(df.columns)
            start_date = "N/A"
            end_date = "N/A"
            
            if 'Date' in df.columns:
                df['Date'] = pd.to_datetime(df['Date'])
                start_date = df['Date'].min().strftime('%Y-%m-%d')
                end_date = df['Date'].max().strftime('%Y-%m-%d')
                # 分钟级数据保留时间：按数据实际粒度决定格式（日线纯日期，分钟带时分秒）
                has_time = (df['Date'].dt.hour.sum() + df['Date'].dt.minute.sum()) > 0
                df['Date'] = df['Date'].dt.strftime('%Y-%m-%d %H:%M:%S' if has_time else '%Y-%m-%d')

            # 根据参数决定是否返回完整数据
            if full:
                preview_df = df
            elif total_rows <= 100:
                preview_df = df
            else:
                preview_df = pd.concat([df.head(50), df.tail(50)])

            return jsonify({
                'id': filename,
                'filename': filename,
                'columns': columns,
                'data': preview_df.to_dict('records'),
                'total_rows': total_rows,
                'start_date': start_date,
                'end_date': end_date,
                'is_truncated': not full and total_rows > 100
            })
        
        elif request.method == 'DELETE':
            os.remove(filepath)
            return jsonify({'message': f'File {filename} deleted successfully'}), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/template', methods=['GET'])
def download_template():
    """下载CSV数据模板"""
    output = io.BytesIO()
    output.write("Date,Open,High,Low,Close,Volume\n".encode('utf-8'))
    output.write("2026-01-01,150.00,155.00,149.00,153.00,1000000\n".encode('utf-8'))
    output.seek(0)
    return send_file(
        output,
        mimetype='text/csv',
        as_attachment=True,
        download_name='data_template.csv'
    )


@data_bp.route('/live/<symbol>', methods=['GET'])
def get_live_quote(symbol):
    """获取实时行情 - GET /api/data/live/<symbol>?source=yfinance|miniqmt&history=true|false"""
    try:
        source = live_data_manager.normalize_source(request.args.get('source'))
        include_history = request.args.get('history', 'false').lower() == 'true'
        quote = live_data_manager.get_quote(symbol, include_history=include_history, source=source)
        
        if quote:
            return jsonify(quote)
            
        # 数据未就绪时返回 200 + loading 状态
        live_data_manager.subscribe([symbol], source=source)
        return jsonify({
            'symbol': symbol,
            'data_source': source,
            'status': 'loading',
            'message': 'Quote not yet available, subscribing...'
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/symbols/catalog', methods=['GET'])
def get_symbol_catalog():
    """获取标的目录（固定格式: {"source","count","items"}）- GET /api/data/symbols/catalog"""
    try:
        dm = get_data_manager()
        source = (request.args.get('source') or '').strip().lower()
        if source not in {'yfinance', 'miniqmt', 'baostock'}:
            source = 'yfinance'

        source_file_map = {
            'miniqmt': 'symbols_dict_miniqmt.json',
            'yfinance': 'symbols_dict_yfinance.json',
            'baostock': 'symbols_dict_baostock.json',
        }
        symbol_dict_file = os.path.join(dm.raw_folder, source_file_map[source])
        if not os.path.exists(symbol_dict_file):
            return jsonify({
                'error': f'{source_file_map[source]} not found, please generate it first',
                'source': source
            }), 404

        with open(symbol_dict_file, 'r', encoding='utf-8') as f:
            payload = json.load(f)

        if not isinstance(payload, dict) or not isinstance(payload.get('items'), list):
            return jsonify({'error': f'Invalid {source_file_map[source]} format', 'source': source}), 400

        items = [
            {
                'code': str(item.get('code', '')).upper(),
                'name': str(item.get('name', '')),
                'label': (
                    str(item.get('label'))
                    if item.get('label')
                    else f"{str(item.get('name', ''))} ({str(item.get('code', '')).upper()})"
                ),
            }
            for item in payload.get('items', [])
            if str(item.get('code', '')).strip()
        ]

        return jsonify({
            'source': payload.get('source', source),
            'count': len(items),
            'items': items,
            'from_cache': True,
            'fetched_at': payload.get('fetched_at') or datetime.fromtimestamp(os.path.getmtime(symbol_dict_file)).isoformat()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/symbols/<symbol>/files', methods=['GET', 'POST'])
def handle_symbol_files(symbol):
    """
    处理指定股票代码的数据文件 - GET/POST /api/data/symbols/<symbol>/files
    
    GET: 查找并返回该股票代码的最新数据文件
    POST: 从数据源下载指定时间区间的数据并创建文件
    """
    try:
        dm = get_data_manager()
        
        if request.method == 'GET':
            interval = request.args.get('interval', '1d')
            info = dm.get_file_info(symbol, interval=interval)
            if info:
                return jsonify(info)
            return jsonify({'error': f'No data file found for symbol {symbol}'}), 404

        elif request.method == 'POST':
            data = request.get_json() or {}
            start_date = data.get('start_date')
            end_date = data.get('end_date')
            data_source = data.get('data_source')
            force_refresh = bool(data.get('force_refresh', False))
            interval = data.get('interval', '1d')

            filename, df, status, source = dm.fetch_data(
                symbol=symbol,
                start_date=start_date,
                end_date=end_date,
                update_existing=True,
                data_source=data_source,
                force_refresh=force_refresh,
                interval=interval
            )

            return jsonify({
                'id': filename,
                'filename': filename,
                'rows': len(df),
                'symbol': symbol,
                'interval': interval,
                'status': status,
                'source': source
            }), 201

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/grid/recommend', methods=['POST'])
def recommend_grid():
    """
    根据最近实际价格波动推荐网格参数（无固定底线）。
    POST /api/data/grid/recommend
    body: {symbol, capital, data_source, start_date?, end_date?, interval?, coverage?}
    returns: {p0, grid_size, lot_size, n_grids, lower_limit, range_pct, atr}
    """
    try:
        data = request.get_json() or {}
        symbol = data.get('symbol')
        capital = float(data.get('capital') or 100000)
        data_source = data.get('data_source') or 'baostock'
        interval = data.get('interval') or '1d'
        coverage = float(data.get('coverage') or 1.5)
        if not symbol:
            return jsonify({'error': 'symbol is required'}), 400

        # 动态加载 GridStrategy 模块里的 recommend_params（策略按文件动态加载）
        import importlib.util
        import os
        strat_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            'data', 'strategies', 'grid_strategy.py')
        spec = importlib.util.spec_from_file_location('grid_strategy_mod', strat_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        recommend_params = mod.recommend_params

        # 拉取数据
        dm = get_data_manager()
        _, df, _, _ = dm.fetch_data(
            symbol=symbol,
            start_date=data.get('start_date'),
            end_date=data.get('end_date'),
            update_existing=True,
            data_source=data_source,
            force_refresh=False,
            interval=interval
        )

        # DataFrame 需要 High/Low/Close 列
        if not all(c in df.columns for c in ('High', 'Low', 'Close')):
            return jsonify({'error': '数据缺少 High/Low/Close 列，无法推算'}), 400

        rec = recommend_params(
            df, capital, coverage=coverage,
            start_date=data.get('start_date'),
            end_date=data.get('end_date')
        )
        return jsonify({'symbol': symbol, 'capital': capital, 'params': rec})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/grid/optimal', methods=['POST'])
def optimal_grid():
    """
    收益率优先网格参数搜索：扫 p0(末价±10%) 与 g(ATR倍数)，
    取回测最终资金（收益率）最高的组合。
    POST /api/data/grid/optimal
    body: {symbol | symbols, capital, data_source, start_date?, end_date?, interval?,
           fee_rate?, slippage_pct?, p0_lo_mult?, p0_hi_mult?, min_trades?, max_lot?}
    - symbols: 标的数组，最多 2 个，对每个标的分别计算最优参数
    - symbol: 单标的（向后兼容）
    returns: {capital, results: [{symbol, params: {...}}, ...]}
             单标的时 results 只有一项，且顶层同时保留 symbol/params 便于兼容
    """
    try:
        data = request.get_json() or {}
        symbols = data.get('symbols')
        if not symbols:
            s0 = data.get('symbol')
            symbols = [s0] if s0 else []
        symbols = [s for s in symbols if s][:2]
        if not symbols:
            return jsonify({'error': 'symbol or symbols is required'}), 400

        capital = float(data.get('capital') or 100000)
        data_source = data.get('data_source') or 'baostock'
        interval = data.get('interval') or '1d'

        # 动态加载 GridStrategy 模块里的 sweep_optimal（策略按文件动态加载）
        import importlib.util
        import os
        strat_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            'data', 'strategies', 'grid_strategy.py')
        spec = importlib.util.spec_from_file_location('grid_strategy_mod_opt', strat_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sweep_optimal = mod.sweep_optimal
        sweep_optimal_2 = mod.sweep_optimal_2

        dm = get_data_manager()
        fee_rate = float(data.get('fee_rate') or 0.0004)
        slippage_pct = float(data.get('slippage_pct') or 0.0003)
        p0_lo_mult = float(data.get('p0_lo_mult') or 0.9)
        p0_hi_mult = float(data.get('p0_hi_mult') or 1.1)
        min_trades = int(data.get('min_trades') or 2)
        max_lot = int(data.get('max_lot') or 200000)
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        # 网格类型：trigger 到价触发 / trade 成交驱动（默认到价触发）
        mode = data.get('mode') or 'trigger'
        if mode not in ('trigger', 'trade'):
            mode = 'trigger'

        def fetch_ok(sym):
            _, df, _, _ = dm.fetch_data(
                symbol=sym,
                start_date=start_date,
                end_date=end_date,
                update_existing=True,
                data_source=data_source,
                force_refresh=False,
                interval=interval
            )
            if not all(c in df.columns for c in ('High', 'Low', 'Close')):
                raise ValueError('数据缺少 High/Low/Close 列，无法推算')
            return df

        # 双标的：联合优化（共享资金池，取总收益最高的联合配置）
        if len(symbols) == 2:
            try:
                dfA = fetch_ok(symbols[0])
                dfB = fetch_ok(symbols[1])
                opt = sweep_optimal_2(
                    dfA, dfB, capital,
                    fee_rate=fee_rate, slippage_pct=slippage_pct,
                    p0_lo_mult=p0_lo_mult, p0_hi_mult=p0_hi_mult,
                    min_trades=min_trades, max_lot=max_lot,
                    start_date=start_date, end_date=end_date,
                    symbolA=symbols[0], symbolB=symbols[1]
                )
                payload = {'capital': capital, 'mode': 'joint',
                           'symbols': symbols, 'combined': opt}
                # 同时给出两标的各自的参数块，便于前端直接填表单
                payload['results'] = [
                    {"symbol": symbols[0], "params": {
                        "p0": opt.get("p0_A"), "grid_size": opt.get("grid_size_A"),
                        "lot_size": opt.get("lot_size_A"), "n_grids": opt.get("n_grids"),
                        "return_pct": opt.get("return_pct"),
                        "final_equity": opt.get("final_equity"),
                        "n_buys": opt.get("n_buys"), "n_sells": opt.get("n_sells")}},
                    {"symbol": symbols[1], "params": {
                        "p0": opt.get("p0_B"), "grid_size": opt.get("grid_size_B"),
                        "lot_size": opt.get("lot_size_B"), "n_grids": opt.get("n_grids"),
                        "return_pct": opt.get("return_pct"),
                        "final_equity": opt.get("final_equity"),
                        "n_buys": opt.get("n_buys"), "n_sells": opt.get("n_sells")}},
                ]
                return jsonify(payload)
            except Exception as ex:
                return jsonify({'error': '双标的联合优化失败：' + str(ex)}), 400

        # 单标的：各自独立最优（向后兼容）
        results = []
        errors = []
        for symbol in symbols:
            try:
                df = fetch_ok(symbol)
                opt = sweep_optimal(
                    df, capital,
                    fee_rate=fee_rate, slippage_pct=slippage_pct,
                    p0_lo_mult=p0_lo_mult, p0_hi_mult=p0_hi_mult,
                    min_trades=min_trades, max_lot=max_lot,
                    start_date=start_date, end_date=end_date,
                    symbol=symbol,
                    mode=mode
                )
                results.append({'symbol': symbol, 'params': opt})
            except Exception as ex:
                errors.append({'symbol': symbol, 'error': str(ex)})

        if not results:
            return jsonify({'error': '所有标的推算失败', 'errors': errors}), 400

        payload = {'capital': capital, 'mode': 'single', 'results': results}
        if errors:
            payload['errors'] = errors
        # 单标的向后兼容：顶层直接展开 symbol 与 params
        if len(results) == 1:
            payload['symbol'] = results[0]['symbol']
            payload['params'] = results[0]['params']
        return jsonify(payload)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/grid/rank', methods=['POST'])
def rank_grid_etfs():
    """
    T+0 ETF 收益排行：遍历内置候选 ETF，对每个标的按智能推荐算法
    （sweep_optimal，收益率优先）算最优收益，按收益率从高到低排序返回。
    POST /api/data/grid/rank
    body: {capital, data_source?, start_date?, end_date?, interval?,
           fee_rate?, slippage_pct?, top?}
    returns: {capital, interval, ranked: [{symbol, name, p0, grid_size, lot_size,
             n_grids, return_pct, final_equity, n_buys, n_sells}], skipped: [symbol]}
    """
    try:
        data = request.get_json() or {}
        capital = float(data.get('capital') or 100000)
        data_source = data.get('data_source') or 'baostock'
        interval = data.get('interval') or '5m'
        top = int(data.get('top') or 10)

        # 动态加载 grid_strategy 模块（含候选清单）
        mod = _load_grid_strategy_mod()
        candidates = getattr(mod, 'T0_ETF_CANDIDATES', [])

        fee_rate = float(data.get('fee_rate') or 0.0004)
        slippage_pct = float(data.get('slippage_pct') or 0.0003)
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        # 网格类型：trigger 到价触发 / trade 成交驱动（默认到价触发）
        mode = data.get('mode') or 'trigger'
        if mode not in ('trigger', 'trade'):
            mode = 'trigger'

        # 每个标的的计算任务（拉数 + 网格搜索）封装成元组，交由进程池并行执行
        tasks = [
            (symbol, name, capital, fee_rate, slippage_pct,
             data_source, start_date, end_date, interval, mode)
            for symbol, name in candidates
        ]

        ranked = []
        skipped = []
        total = len(tasks)
        # sweep_optimal 为 CPU 密集计算，用进程池绕开 GIL；并发数取核数与候选数的较小值
        max_workers = max(1, min(os.cpu_count() or 1, total)) if total else 1
        print(f"[ETF收益排行] 开始，共 {total} 个标的，并发数 {max_workers}", flush=True)
        done = 0
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            future_map = {pool.submit(_rank_one_etf, task): task[0] for task in tasks}
            for future in as_completed(future_map):
                symbol = future_map[future]
                done += 1
                try:
                    result = future.result()
                except Exception:
                    skipped.append(symbol)
                    print(f"[ETF收益排行] 进度 {done}/{total}（{done / total * 100:.1f}%），{symbol} 计算失败已跳过", flush=True)
                    continue
                if result is None:
                    skipped.append(symbol)
                    print(f"[ETF收益排行] 进度 {done}/{total}（{done / total * 100:.1f}%），{symbol} 已跳过", flush=True)
                else:
                    ranked.append(result)
                    print(f"[ETF收益排行] 进度 {done}/{total}（{done / total * 100:.1f}%），{symbol} 收益率={result.get('return_pct')}%", flush=True)

        print(f"[ETF收益排行] 完成，成功 {len(ranked)} 个，跳过 {len(skipped)} 个", flush=True)
        ranked.sort(key=lambda x: x.get("return_pct") or -1e9, reverse=True)
        return jsonify({
            'capital': capital,
            'interval': interval,
            'ranked': ranked[:top],
            'skipped': skipped,
            'total': len(ranked),
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _rank_stream_events(params):
    """收益排行流式事件生成器：并行计算，每算完一个标的推送一条 SSE 事件。

    事件格式（SSE data 为 JSON）：
      - item 事件：单个标的计算完成（ranked 或 skipped）；
      - done 事件：全部结束，含最终统计。
    """
    capital = params['capital']
    data_source = params['data_source']
    interval = params['interval']
    fee_rate = params['fee_rate']
    slippage_pct = params['slippage_pct']
    start_date = params['start_date']
    end_date = params['end_date']

    mod = _load_grid_strategy_mod()
    candidates = getattr(mod, 'T0_ETF_CANDIDATES', [])
    mode = params.get('mode', 'trigger')
    tasks = [
        (symbol, name, capital, fee_rate, slippage_pct,
         data_source, start_date, end_date, interval, mode)
        for symbol, name in candidates
    ]
    total = len(tasks)
    max_workers = max(1, min(os.cpu_count() or 1, total)) if total else 1
    print(f"[ETF收益排行-流式] 开始，共 {total} 个标的，并发数 {max_workers}", flush=True)

    ranked = []
    skipped = []
    skip_reasons = {}   # reason -> [symbol, ...]
    done = 0
    try:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            future_map = {pool.submit(_rank_one_etf, task): task[0] for task in tasks}
            for future in as_completed(future_map):
                symbol = future_map[future]
                done += 1
                try:
                    result = future.result()
                except Exception:
                    skipped.append(symbol)
                    skip_reasons.setdefault('fetch', []).append(symbol)
                    print(f"[ETF收益排行-流式] 进度 {done}/{total}，{symbol} 计算失败已跳过", flush=True)
                    yield _sse({"type": "item", "status": "skipped", "symbol": symbol, "reason": "fetch"})
                    continue
                if result.get('_skipped'):
                    skipped.append(symbol)
                    reason = result.get('reason', 'fetch')
                    skip_reasons.setdefault(reason, []).append(symbol)
                    print(f"[ETF收益排行-流式] 进度 {done}/{total}，{symbol} 已跳过（{reason}）", flush=True)
                    evt = {"type": "item", "status": "skipped", "symbol": symbol, "reason": reason}
                    if result.get('message'):
                        evt['message'] = result['message']
                    yield _sse(evt)
                else:
                    ranked.append(result)
                    print(f"[ETF收益排行-流式] 进度 {done}/{total}，{symbol} 收益率={result.get('return_pct')}%", flush=True)
                    yield _sse({"type": "item", "status": "ranked", "data": result})
    except Exception as e:
        yield _sse({"type": "error", "message": str(e)})
        return

    ranked.sort(key=lambda x: x.get("return_pct") or -1e9, reverse=True)
    print(f"[ETF收益排行-流式] 完成，成功 {len(ranked)} 个，跳过 {len(skipped)} 个", flush=True)
    yield _sse({
        "type": "done",
        "capital": capital,
        "interval": interval,
        "total": len(ranked),
        "skipped": skipped,
        "skip_reasons": skip_reasons,
    })


def _sse(payload):
    """把 dict 编码为一条 SSE 事件（data 为 JSON 单行）。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@data_bp.route('/etf-rank-report/generate', methods=['POST'])
def generate_etf_rank_report():
    """
    生成 T+0 ETF 排行报告：后台线程串行跑 6 个（mode × days）任务并落盘，
    立即返回 202 让前端轮询状态。重复触发时若已在跑则返回 409。
    POST /api/data/etf-rank-report/generate
    body: {capital?, data_source?, interval?, fee_rate?, slippage_pct?, end_date?}
    """
    try:
        data = request.get_json() or {}
        with _rank_report_lock:
            if _rank_report_state.get('running'):
                return jsonify({'error': '已有报告任务在运行中，请等待完成',
                                'running': True}), 409
        params = {
            'capital': float(data.get('capital') or 100000),
            'data_source': data.get('data_source') or 'baostock',
            'interval': data.get('interval') or '5m',
            'fee_rate': float(data.get('fee_rate') or 0.0004),
            'slippage_pct': float(data.get('slippage_pct') or 0.0003),
            'end_date': data.get('end_date') or datetime.now().strftime('%Y-%m-%d'),
        }
        threading.Thread(target=_generate_rank_reports, args=(params,), daemon=True).start()
        return jsonify({'started': True, 'total_tasks': 6}), 202
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/etf-rank-report/generate-one', methods=['POST'])
def generate_one_etf_rank_report():
    """
    生成单个（mode, days）组合的排行报告（后台线程，立即返回 202）。
    POST /api/data/etf-rank-report/generate-one
    body: {mode, days, capital?, data_source?, interval?, fee_rate?, slippage_pct?, end_date?}
    """
    try:
        data = request.get_json() or {}
        mode = data.get('mode') or 'trigger'
        if mode not in ('trigger', 'trade'):
            mode = 'trigger'
        days = int(data.get('days') or 3)
        if days not in (1, 3, 5, 10, 30):
            days = 3
        with _rank_report_lock:
            if _rank_report_state.get('running'):
                return jsonify({'error': '已有报告任务在运行中，请等待完成',
                                'running': True}), 409
        params = {
            'capital': float(data.get('capital') or 100000),
            'data_source': data.get('data_source') or 'baostock',
            'interval': data.get('interval') or '5m',
            'fee_rate': float(data.get('fee_rate') or 0.0004),
            'slippage_pct': float(data.get('slippage_pct') or 0.0003),
            'end_date': data.get('end_date') or datetime.now().strftime('%Y-%m-%d'),
        }

        def _run_one():
            global _rank_report_state
            with _rank_report_lock:
                _rank_report_state = {
                    'running': True, 'done': 0, 'total': 1,
                    'etfs_done': 0, 'etfs_total': 0,
                    'started_at': datetime.now().isoformat(),
                }
            try:
                _run_rank_one_report({**params, 'mode': mode, 'days': days})
                with _rank_report_lock:
                    _rank_report_state['done'] = 1
            finally:
                with _rank_report_lock:
                    _rank_report_state['running'] = False

        threading.Thread(target=_run_one, daemon=True).start()
        return jsonify({'started': True, 'total_tasks': 1,
                        'task': f'{mode}_{days}d'}), 202
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/etf-rank-report/status', methods=['GET'])
def get_etf_rank_report_status():
    """获取后台报告任务进度。GET /api/data/etf-rank-report/status"""
    with _rank_report_lock:
        return jsonify(dict(_rank_report_state))


@data_bp.route('/etf-rank-report/list', methods=['GET'])
def list_etf_rank_reports():
    """列出已落盘的排行报告（mode_days 文件名 + 摘要）。GET /api/data/etf-rank-report/list"""
    try:
        if not os.path.isdir(_RANK_REPORT_DIR):
            return jsonify({'reports': []})
        items = []
        for fname in os.listdir(_RANK_REPORT_DIR):
            if not fname.endswith('.json'):
                continue
            try:
                with open(os.path.join(_RANK_REPORT_DIR, fname), 'r', encoding='utf-8') as f:
                    rep = json.load(f)
                top = rep.get('ranked', [{}])[0] if rep.get('ranked') else {}
                items.append({
                    'file': fname,
                    'mode': rep.get('mode'),
                    'days': rep.get('days'),
                    'capital': rep.get('capital'),
                    'interval': rep.get('interval'),
                    'data_source': rep.get('data_source'),
                    'start_date': rep.get('start_date'),
                    'end_date': rep.get('end_date'),
                    'total': rep.get('total'),
                    'skipped': len(rep.get('skipped') or []),
                    'elapsed_sec': rep.get('elapsed_sec'),
                    'generated_at': rep.get('generated_at'),
                    'top_symbol': top.get('symbol'),
                    'top_return_pct': top.get('return_pct'),
                })
            except Exception:
                continue
        # 按 mode、days 排序，便于前端分组
        items.sort(key=lambda x: (str(x.get('mode')), x.get('days') or 0))
        return jsonify({'reports': items})
    except Exception as e:
        return jsonify({'error': str(e), 'reports': []}), 500


@data_bp.route('/etf-rank-report/<report_id>', methods=['GET'])
def get_etf_rank_report(report_id):
    """读取单个报告内容。GET /api/data/etf-rank-report/<report_id>

    report_id 可带或不带 .json 后缀（如 trade_5d 或 trade_5d.json），统一兼容。
    """
    try:
        # 防路径穿越
        safe = os.path.basename(report_id)
        if safe != report_id:
            return jsonify({'error': 'invalid report id'}), 400
        # 兼容带/不带 .json 后缀：去掉重复后缀再拼一次
        name = safe[:-5] if safe.endswith('.json') else safe
        path = os.path.join(_RANK_REPORT_DIR, name + '.json')
        if not os.path.exists(path):
            return jsonify({'error': 'report not found'}), 404
        with open(path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/etf-rank-report/<report_id>', methods=['DELETE'])
def delete_etf_rank_report(report_id):
    """删除单个报告。DELETE /api/data/etf-rank-report/<report_id>（可带/不带 .json）"""
    try:
        safe = os.path.basename(report_id)
        if safe != report_id:
            return jsonify({'error': 'invalid report id'}), 400
        name = safe[:-5] if safe.endswith('.json') else safe
        path = os.path.join(_RANK_REPORT_DIR, name + '.json')
        if not os.path.exists(path):
            return jsonify({'error': 'report not found'}), 404
        os.remove(path)
        return jsonify({'deleted': name + '.json'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@data_bp.route('/grid/rank/stream', methods=['POST'])
def rank_grid_etfs_stream():
    """
    T+0 ETF 收益排行（流式 SSE）：并行计算，每算完一个标的即推送增量结果，
    前端实时增量渲染榜单，无需等待全部算完。
    POST /api/data/grid/rank/stream
    body 同 /grid/rank。
    SSE 事件：item（ranked/skipped）-> done（含最终统计）。
    """
    data = request.get_json() or {}
    params = {
        'capital': float(data.get('capital') or 100000),
        'data_source': data.get('data_source') or 'baostock',
        'interval': data.get('interval') or '5m',
        'fee_rate': float(data.get('fee_rate') or 0.0004),
        'slippage_pct': float(data.get('slippage_pct') or 0.0003),
        'start_date': data.get('start_date'),
        'end_date': data.get('end_date'),
    }
    return Response(
        stream_with_context(_rank_stream_events(params)),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
