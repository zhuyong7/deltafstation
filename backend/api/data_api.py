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
from flask import Blueprint, request, jsonify, send_file, current_app
import os
import io
import json
import pandas as pd
from datetime import datetime
from backend.core.data_manager import DataManager
from backend.core.live_data_manager import live_data_manager
from backend.core.utils.strategy_loader import load_strategy_class

data_bp = Blueprint('data', __name__)

def get_data_manager():
    """获取 DataManager 实例"""
    data_folder = current_app.config.get('DATA_FOLDER', 
        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'data'))
    return DataManager(data_folder)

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
                    start_date=start_date, end_date=end_date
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
                    start_date=start_date, end_date=end_date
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

        # 动态加载 grid_strategy 模块（含候选清单与 sweep_optimal）
        import importlib.util
        import os
        strat_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            'data', 'strategies', 'grid_strategy.py')
        spec = importlib.util.spec_from_file_location('grid_strategy_mod_rank', strat_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        candidates = getattr(mod, 'T0_ETF_CANDIDATES', [])
        sweep_optimal = mod.sweep_optimal

        dm = get_data_manager()
        fee_rate = float(data.get('fee_rate') or 0.0004)
        slippage_pct = float(data.get('slippage_pct') or 0.0003)

        ranked = []
        skipped = []
        for symbol, name in candidates:
            try:
                _, df, _, _ = dm.fetch_data(
                    symbol=symbol,
                    start_date=data.get('start_date'),
                    end_date=data.get('end_date'),
                    update_existing=True,
                    data_source=data_source,
                    force_refresh=False,
                    interval=interval
                )
                if not all(c in df.columns for c in ('High', 'Low', 'Close')):
                    skipped.append(symbol)
                    continue
                opt = sweep_optimal(
                    df, capital,
                    fee_rate=fee_rate, slippage_pct=slippage_pct,
                    start_date=data.get('start_date'), end_date=data.get('end_date')
                )
                ranked.append({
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
                })
            except Exception:
                # 单个 ETF 拉数/推算失败，跳过不影响整体排名
                skipped.append(symbol)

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
