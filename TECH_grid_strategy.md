# 技术方案：T+0 ETF 网格交易回测

> 状态：设计完成，待执行。下次直接照本文步骤实现即可。
> 关联：`DESIGN_intraday_t0_backtest.md`（分时回测基础）已实现完成。本文专注「网格策略」。

## 0. 背景与核心结论

### 为什么网格不能塞进现有引擎
deltafq 回测引擎（`site-packages/deltafq/backtest/engine.py:109-133`）对信号是**全仓式**执行：

```python
if signal == 1:
    max_qty = int(self.execution.cash / (price * (1 + self.commission)))  # 全部现金买入
elif signal == -1:
    current_qty = self.execution.position_manager.get_position(symbol)    # 全部持仓卖出
```

网格交易需要「固定 lot 份数 + 多档位 + 资金耗尽线」，与全仓执行本质不兼容——若用全仓，第一档买完就没钱，后续每档都触发"资金不足失败"，正是用户担心的耗尽资金问题。

**结论**：网格必须自己做资金/持仓模拟，不能走 deltafq 执行引擎。复用 `etf_grid_513310.py` 里已验证正确的 `run_grid_backtest` 逻辑。

### 网格参数的优化原理（回答用户的优化问题）
核心矛盾：网格下移 vs 资金耗尽。修复关键是**让网格下限 = 资金耗尽线**：

```
P_lower = p0 - n·g        # 网格下限
Q = capital / n           # 每格资金 → lot = Q/p0（取整手）
```

- **格子宽度 g**：`g = max(ATR14 × 0.5, 2×(fee+slip)×p0)`。太小（如 0.001）会被手续费吃掉；太大一天不触发。ATR×0.5 是经验值。
- **份数 lot**：`capital / n / p0` 取整手。太大→几档后耗尽资金；太小→资金闲置。
- **n（网格数）**：由最大下跌深度 `max_depth_pct`（默认 0.15）推导 `n = depth×p0/g`。
- **资金耗尽后只卖不买**：触及 `P_lower` 之下不再买入，避免"卖 3.004 买 3.005"亏损。

### deltafq 指标计算的输入要求（重要）
`PerformanceReporter.compute(symbol, trades_df, values_df)`（`performance.py:118`）要求：
- `values_df` 需含列：`date`、`total_value`、`position`、`position_value`、`daily_pnl`
- `trades_df` 需含列：`timestamp`、`type`(buy/sell)、`quantity`、`cost`、`profit_loss`（有则算胜率/盈亏比）

因此网格策略产出的权益曲线和交易，需**转成这两个 DataFrame 的标准列名**再喂给 `compute`，否则指标算不出来。

## 1. 实现状态

| 文件 | 状态 |
|---|---|
| `data/strategies/grid_strategy.py` | **已创建**（157 行，完整可用，见 §2） |
| `backend/core/backtest_engine.py` | **待改**（§3） |
| `backend/api/backtest_api.py` | **待改**（§4） |
| `frontend/templates/backtest.html` | **待改**（§5） |
| `frontend/static/js/backtest.js` | **待改**（§6） |

## 2. 已完成：`data/strategies/grid_strategy.py`

已写入，无需改动。核心结构：

- `_atr(df, window=14)`：算 14 日 ATR。
- `_recommend(df, capital, fee, slip, max_depth_pct)`：由 ATR 推算 `(p0, g, lot, n)`。
- `GridStrategy(BaseStrategy)`：
  - `__init__(**kwargs)`：接收可选覆盖 `grid_size/lot_size/n_grids/grid_depth_pct/grid_fee_rate/grid_slippage_pct`。
  - `generate_signals(data)`：返回全 0 信号（交易由内部模拟完成，不驱动 deltafq 引擎）。
  - `run_grid(data, initial_capital)`：跑逐 bar 网格回放，结果存到：
    - `self.grid_equity_df`：索引=Date，列 `cash/position/total_value`
    - `self.grid_trades_df`：列 `Date/side/k/price/qty/cost`(或 `revenue`)
    - `self.grid_metrics`：`{initial_capital, final_equity, n_trades, n_buys, n_sells, n_lost_fills, max_drawdown, grid_params}`

**注意**：`GridStrategy` 类名必须叫 `GridStrategy`——`load_strategy_class`（`strategy_loader.py:45`）按类名匹配，下拉框会显示这个类名。

## 3. 待改：`backend/core/backtest_engine.py`

### 3.1 `run_backtest` 增加网格分支
在方法开头（`backtest_engine.py:72` 之前）插入网格检测：

```python
def run_backtest(self, strategy, data, symbol="ASSET", strategy_name=None,
                 strategy_params=None):
    strategy_params = strategy_params or {}
    # 网格策略：自模拟，绕过 deltafq 全仓引擎
    if hasattr(strategy, "run_grid"):
        capital = float(self.initial_capital)
        strategy.run_grid(data, capital)
        eq = strategy.grid_equity_df
        tr = strategy.grid_trades_df

        # 适配 deltafq 指标计算的标准列名
        eq_out = eq.reset_index().rename(columns={"Date": "date"})
        eq_out["position_value"] = eq_out["position"] * data["Close"].astype(float).values
        eq_out["daily_pnl"] = eq_out["total_value"].diff().fillna(eq_out["total_value"] - capital)
        eq_out["price"] = data["Close"].astype(float).values
        eq_out["signal"] = 0
        eq_out = eq_out[["date", "signal", "price", "cash", "position",
                         "position_value", "total_value", "daily_pnl"]]

        tr_out = pd.DataFrame(columns=["order_id", "symbol", "quantity", "price",
                                       "type", "timestamp", "commission", "cost",
                                       "gross_revenue", "net_revenue", "profit_loss"])
        for _, t in tr.iterrows():
            is_buy = t["side"] == "buy"
            fee = t["price"] * t["qty"] * self.commission
            row = {
                "symbol": symbol, "quantity": t["qty"], "price": t["price"],
                "type": "buy" if is_buy else "sell",
                "timestamp": t["Date"], "commission": fee,
            }
            if is_buy:
                row["cost"] = t["qty"] * t["price"] + fee
                row["profit_loss"] = 0.0
            else:
                row["gross_revenue"] = t["qty"] * t["price"]
                row["net_revenue"] = row["gross_revenue"] - fee
                row["profit_loss"] = row["net_revenue"] - row.get("cost", row["net_revenue"])
            tr_out = pd.concat([tr_out, pd.DataFrame([row])], ignore_index=True)

        self.trades_df = tr_out
        self.values_df = eq_out
        self.values_metrics, self.metrics = self._engine.calculate_metrics()
        self.grid_metrics = getattr(strategy, "grid_metrics", {})
        self.grid_params = getattr(strategy, "grid_params", {})
        return

    # 原有信号驱动逻辑（不变）
    signals = strategy.generate_signals(data).astype(int)
    self.trades_df, self.values_df = self._engine.run_backtest(...)
    self.values_metrics, self.metrics = self._engine.calculate_metrics()
```

**作用**：检测到网格策略（有 `run_grid` 属性）就自己跑模拟，把结果转成 deltafq 标准列名后走 `calculate_metrics()`，从而复用全部指标计算（收益/回撤/夏普/胜率等），且绕过全仓执行引擎。

### 3.2 `run_backtest_from_file` 透传 strategy_params
在 `backtest_engine.py:160` 方法签名增加 `strategy_params=None`，调用 `run_backtest` 时传入：

```python
self.run_backtest(
    strategy=strategy_class(),
    data=df,
    symbol=symbol,
    strategy_name=strategy_id,
    strategy_params=strategy_params,
)
```

**作用**：让前端传的网格参数能到达策略层。（注：当前 GridStrategy 通过 `__init__` 的 kwargs 接收参数，若 `load_strategy_class` 返回的是类而非实例，参数注入需在此实例化。若 `strategy_class()` 无参实例化，则网格参数通过 `strategy_params` 在 `run_grid` 调用时动态设置到实例属性。**执行时需确认 `strategy_loader` 返回类还是实例**——当前 `backtest_engine.py:185` `strategy_class = load_strategy_class(...)` 返回类，`:189` `strategy_class()` 无参实例化。因此网格参数建议在实例化后设置：）

```python
strategy_obj = strategy_class()
if hasattr(strategy_obj, "run_grid") and strategy_params:
    for k, v in strategy_params.items():
        if hasattr(strategy_obj, k):
            setattr(strategy_obj, k, v)
self.run_backtest(strategy=strategy_obj, ...)
```

## 4. 待改：`backend/api/backtest_api.py`

### 4.1 `run_backtest` 透传网格参数
在 `backtest_api.py:71` 调用 `engine.run_backtest_from_file` 前，收集网格参数：

```python
strategy_params = {}
for key in ("grid_size", "lot_size", "n_grids", "grid_depth_pct"):
    if payload.get(key) is not None:
        strategy_params[key] = payload.get(key)

symbol = engine.run_backtest_from_file(
    strategy_id=payload["strategy_id"],
    data_file=payload["data_file"],
    start_date=payload.get("start_date"),
    end_date=payload.get("end_date"),
    symbol=payload.get("symbol"),
    strategy_params=strategy_params,
)
```

### 4.2 结果带 is_grid 标记和网格指标
在 `backtest_api.py:80` 组装 `result` 时，检测网格结果：

```python
is_grid = hasattr(engine, "grid_metrics")
result = {
    "trades_df": _convert_to_json_serializable(engine.get_trades_df()),
    "values_df": _convert_to_json_serializable(engine.get_values_df()),
    "values_metrics": _convert_to_json_serializable(engine.get_values_metrics()),
    "metrics": _convert_to_json_serializable(engine.get_metrics()),
}
if is_grid:
    result["is_grid"] = True
    result["grid_metrics"] = _convert_to_json_serializable(engine.grid_metrics)
    result["grid_params"] = _convert_to_json_serializable(engine.grid_params)
```

**作用**：前端据此切换到网格展示模式（显示网格参数、成交笔数、资金耗尽等）。

## 5. 待改：`frontend/templates/backtest.html`

在「K线周期」选择器之后，新增一个**网格参数面板**，默认隐藏，选到 `GridStrategy` 时显示：

```html
<div class="mb-3 d-none" id="gridParamsPanel">
    <label class="form-label" style="font-size:12px; font-weight:600;">网格参数（留空则按 ATR 自动推算）</label>
    <div class="row g-2">
        <div class="col-6">
            <label class="form-label" style="font-size:11px;">网格间距 g</label>
            <input type="number" step="0.0001" class="form-control form-control-sm" id="gridSizeInput" placeholder="自动">
        </div>
        <div class="col-6">
            <label class="form-label" style="font-size:11px;">每格份数 lot</label>
            <input type="number" step="100" class="form-control form-control-sm" id="lotSizeInput" placeholder="自动">
        </div>
        <div class="col-6">
            <label class="form-label" style="font-size:11px;">网格数 n</label>
            <input type="number" step="1" class="form-control form-control-sm" id="nGridsInput" placeholder="自动">
        </div>
        <div class="col-6">
            <label class="form-label" style="font-size:11px;">最大下跌深度</label>
            <input type="number" step="0.01" class="form-control form-control-sm" id="gridDepthInput" placeholder="0.15">
        </div>
    </div>
</div>
```

**作用**：给用户调网格参数的入口；留空走 ATR 自动推算（默认推荐，避免误调）。

## 6. 待改：`frontend/static/js/backtest.js`

### 6.1 `getBacktestParams` 收集网格参数
在 `backtest.js:632` `getBacktestParams` 里增加：

```javascript
function getGridParams() {
    const p = {};
    const g = $('gridSizeInput')?.value;
    const l = $('lotSizeInput')?.value;
    const n = $('nGridsInput')?.value;
    const d = $('gridDepthInput')?.value;
    if (g) p.grid_size = parseFloat(g);
    if (l) p.lot_size = parseInt(l);
    if (n) p.n_grids = parseInt(n);
    if (d) p.grid_depth_pct = parseFloat(d);
    return p;
}
```

### 6.2 `handleStrategySelectChange` 显示/隐藏网格面板
在 `backtest.js:468` `handleStrategySelectChange` 里：

```javascript
const isGrid = currentStrategy && currentStrategy.id === 'GridStrategy';
$('gridParamsPanel')?.classList.toggle('d-none', !isGrid);
```

### 6.3 `runBacktest` 带网格参数
在 `backtest.js:721` `POST /api/backtests` 的 body 里加入：

```javascript
...getGridParams(),
```

### 6.4 结果展示：网格模式复用 equity 图表 + 显示网格指标
在 `backtest.js:744` 组装 `resultsWithParams` 后，若 `result.data.is_grid`：
- `portfolio_values` 仍用 `parseValuesDf(result.data.values_df)`（网格权益曲线已转成标准 total_value 列，复用现有 equity 图）
- 额外显示网格专属指标（成交笔数/资金耗尽/网格参数）到一个结果卡片或 alert

**作用**：网格回测结果走现有 equity/回撤/收益图展示，零额外图表代码；只在顶部加一段网格摘要文字。

## 7. 执行顺序与验证

1. **策略类**（已完成）——用 baostock 日线数据单测 `GridStrategy.run_grid`，确认权益曲线和成交合理。
2. **引擎层**（§3）——检测 `hasattr(strategy, "run_grid")` 分支；注意 §3.2 参数注入需先看 `strategy_loader` 返回类还是实例。
3. **API 层**（§4）——透传参数 + `is_grid` 标记。
4. **前端**（§5、§6）——网格面板 + 参数透传 + 结果展示。
5. **端到端验证**：
   - 选 GridStrategy + baostock + 某 T+0 ETF（如 513310.SH）+ 1d 周期
   - 点运行回测，确认生成网格权益曲线、成交记录、指标
   - 留空网格参数 → 走 ATR 自动推算
   - 填网格参数 → 覆盖自动值
   - 日线策略（BOLL/A0）不受影响，`is_grid` 为 false，走原逻辑

## 8. 关键约束

- `GridStrategy` 类名固定，否则 `load_strategy_class` 匹配不到。
- 网格结果必须转成 deltafq 标准列名（§0 末尾）才能走 `calculate_metrics()`。
- 1m 周期依赖 xtquant + miniQMT；网格回测建议先用 1d 或 baostock 的 5m/15m/60m 验证。
- 现有 BOLLStrategy / A0_Every2BarFlipStrategy 逻辑完全不变。
