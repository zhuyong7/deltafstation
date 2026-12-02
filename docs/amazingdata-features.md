# AmazingData(星耀数智)功能实现 + 交易验证说明

> 基于银河证券「星耀数智」AmazingData Python SDK(1.1.15)+ tgw(1.0.9.2)
> 本仓封装位置:`backend/core/amazingdata/`

## 1. 凭证与登录

凭证已写入注册表 `HKCU:\Environment`(也可用同名环境变量):

| 变量 | 说明 | 当前值 |
|------|------|--------|
| `AD_USERNAME` | 资金账号 | `222100042319` |
| `AD_PASSWORD` | 登录密码 | (已配置) |
| `AD_HOST` | 行情/交易网关 IP | `101.230.159.235` |
| `AD_PORT` | 端口 | `8600` |

```python
import os
import AmazingData as ad
ad.login(
    username=os.environ["AD_USERNAME"],
    password=os.environ["AD_PASSWORD"],
    host=os.environ["AD_HOST"],
    port=int(os.environ["AD_PORT"]),
)
```

**关键认知(已实测)**:
- `ad.login()` 一行同时打通了**行情**和**交易柜台**两条链路——交易柜台在登录时**自动**调用 `init_cgst` 完成初始化,**无需**再单独连交易网关、无需传 `trade_server` URL。
- 因此交易侧代码直接 `import AmazingData as ad; ad.login(...)` 后调 `query_asset` / `query_order` 即可。

## 2. 已实现模块

| 文件 | 功能 |
|------|------|
| `backend/core/amazingdata/__init__.py` | `AD` 客户端:登录、代码列表、日 K 线、Level-1 快照、交易日历 |
| `info.py` | 公告(股/基/债)、财务(利润表/资产负债/现金流)、股东、股本、指数成分、行业成分、可转债 |
| `factor.py` | 因子分析:IC / 回归 / 分层 / 向量化回测 / 打分 / 预处理 / 加权 |
| `portfolio.py` | 组合优化:均值-方差、风险模型、协方差调整(EWMA/Newey-West/特征值收缩) |
| `trade.py` | 交易:资金/持仓/委托/成交查询、限价/市价下单、撤单、可买数量、组合 |
| `subscribe.py` | 实时行情订阅(K线 / Level-1 / 期货 / 指数 / 港股通 / 期权 / 盘口 回调) |

验证脚本:`run_amazingdata_demo.py`(代码列表 / K线 / IC 已跑通)。

## 3. 快速用法

```python
from backend.core.amazingdata import AD
from backend.core.amazingdata.factor import Factor
from backend.core.amazingdata.trade import Trade

ad = AD()  # 自动登录

# 行情
kl = ad.get_kline(["600519.SH", "000001.SZ"], 20260101, 20261231)  # {code: DataFrame}
codes = ad.get_code_list("EXTRA_STOCK_A_SH_SZ")                      # 全 A

# 因子
f = Factor(ad)
close = f.close_df(codes, 20250601, 20261201)
ic_df, ic_ind = f.ic(close.pct_change(5), "ret5", close)

# 交易
t = Trade()
t.asset()      # 资金 (DataFrame, code)
t.position()   # 持仓
t.orders("20261203", "20261203")   # 委托
t.trades("20261203")              # 成交
```

## 4. 交易验证(明天 12/03 交易日)

### 4.1 背景:昨夜(12/02)收盘后的现象

收盘后(约 23:59)查询,柜台返回**业务错误码 `30001`**:

```
query_asset    -> (None, '30001')
query_position -> (空 DataFrame, '30001')
query_order    -> (空 DataFrame, '30001')
```

`30001` **不是网络错误**(柜台已连通,这是柜台级响应),最可能是:

1. **非交易时段**:收盘后柜台查询接口直接拒,返回统一错误码。
2. **账号未开交易/量化权限**。
3. `account_id` 传的不是柜台认的资金账号标识。

### 4.2 明天验证步骤

1. **先确认在交易时段**(9:30-15:00,最好 14:00 后接近收盘、有当日成交可查)。
2. **只读查询优先**(不下单,先确认账号/权限):

```python
from backend.core.amazingdata.trade import Trade
from AmazingData import trade_center as tc

t = Trade()
print("asset   =", tc.query_asset(t.account_id))
print("position=", tc.query_position(t.account_id))
print("orders  =", tc.query_order(t.account_id, "20261203", "20261203"))
print("trades  =", tc.query_trade(t.account_id, "20261203", "20261203"))
```

   - 任一返回 `code == '00000'` → 账号 + 权限 OK,进入 4.3。
   - 仍返回 `30001` 或新错误码 → 见 4.4。

3. **可买数量探测**(只读,不下单):

```python
# 茅台: 买 100 股, 限价 1500; 看能买多少
print("max buy =", t.max_qty("600519.SH", "Buy", 1500.0))
```

4. **下单**(确认 4.2/4.3 都 OK 后,**小额、可撤**):

```python
# 限价买 100 股(最小手数); 价格取当前盘口卖一价附近, 保证能成交
oid, code = t.buy("600519.SH", 1500.0, 100)
print("order_id:", oid, "code:", code)
assert code == "00000", f"下单失败: {code}"

# 验证委托已进柜台
print(t.orders("20261203", "20261203"))

# 撤掉这单(避免实际成交), 确认撤单链路
print("cancel:", tc.cancel_order(oid, t.account_id))
```

   - `buy` 返回 `(res, code)`,`code=='00000'` 表示柜台已接收委托。
   - `res` 是柜台委托号(`counter_order_id`),用于撤单。
   - 撤单 `code=='00000'` 表示成功。

### 4.3 验收清单

- [ ] 交易时段 `query_asset` 返回 `code=='00000'`、有可用资金
- [ ] `query_position` / `query_order` / `query_trade` 正常(空持仓也算通过,只要 code 不是 30001)
- [ ] `max_qty` 返回整数(非 None)
- [ ] `buy` 100 股 → `code=='00000'`,柜台可查到该委托
- [ ] `cancel` → `code=='00000'`,委托已撤
- [ ] `query_trade` 能看到(若有部分成交)

### 4.4 若仍报 `30001` / 其它错误码

1. 记录完整 `code` 值,找**银河客户经理**确认:该账号是否已开通**程序化/量化交易**权限、`30001` 具体含义。
2. 确认 `AD_USERNAME` 是「可交易的资金账号」,而非只是行情订阅账号。
3. 若需指定独立交易账号,`Trade(account_id="正确账号")` 传入。

## 5. 注意事项

- **`account_id` 是柜台资金账号**,本实现默认 `= AD_USERNAME`。
- **价格单位:元;数量:股**(A 股最小 100 股, 100 整数倍)。
- **代码格式**:`600519.SH` / `000001.SZ`(带市场后缀)。
- 交易时段外,查询可能返回 `30001`,**属正常**,非代码 bug。
- `AmazingData` 包是 `.pyc` 发布且其内部 `operator/` 目录会遮蔽标准库,**不要** `cd` 进包目录 import;从项目根 `E:\IdeaProjects\deltafstation` 正常 import 即可。
- 行情侧 `ad.login` 与交易柜台共用同一 host/port,无需单独配交易网关 URL。
