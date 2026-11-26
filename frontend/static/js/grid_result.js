// 网格回测分时明细页渲染
// RESULT_ID 由 grid_result.html 内联注入
let priceChart = null;

function formatCurrency(value) {
    if (value === null || value === undefined || isNaN(value)) return '-';
    return Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function formatNum(value, digits = 4) {
    if (value === null || value === undefined || isNaN(value)) return '-';
    return Number(value).toFixed(digits);
}

function formatTimeLabel(ts) {
    if (!ts) return '';
    const d = new Date(ts);
    if (isNaN(d.getTime())) return String(ts);
    const mm = String(d.getMinutes()).padStart(2, '0');
    const ss = String(d.getSeconds()).padStart(2, '0');
    return `${d.getHours()}:${mm}:${ss}`;
}

// 横轴刻度标签：日期 + 时间（如 10-22 09:31）
function formatAxisLabel(ts) {
    if (!ts) return '';
    const d = new Date(ts);
    if (isNaN(d.getTime())) return String(ts);
    const md = `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    return `${md} ${hh}:${mm}`;
}

function setText(id, text) {
    const el = $(id);
    if (el) el.textContent = text;
}

async function loadResult() {
    try {
        const { ok, data } = await apiRequest(`/api/backtests/${RESULT_ID}`);
        if (!ok || !data.result) {
            showAlert(data.error || '加载结果失败', 'danger');
            return;
        }
        renderResult(data.result);
    } catch (e) {
        showAlert('加载异常：' + e.message, 'danger');
    }
}

function renderResult(res) {
    const result = res.result || {};
    const gm = result.grid_metrics || {};
    const gp = result.grid_params || {};

    // 网格参数卡片
    setText('rSymbol', res.symbol || '-');
    setText('rP0', formatNum(gp.p0));
    setText('rGridSize', formatNum(gp.grid_size));
    setText('rLotSize', gp.lot_size || '-');
    setText('rNGrids', gp.n_grids || '-');
    setText('rLower', formatNum(gp.lower_limit));

    // 资金信息
    setText('rInitCap', formatCurrency(gm.initial_capital));
    setText('rEndEq', formatCurrency(gm.final_equity));
    const pnl = (gm.final_equity || 0) - (gm.initial_capital || 0);
    const pnlEl = $('rPnl');
    if (pnlEl) {
        pnlEl.textContent = (pnl >= 0 ? '+' : '') + formatCurrency(pnl);
        pnlEl.className = pnl >= 0 ? 'text-danger' : 'text-success';
    }
    setText('rDrawdown', ((gm.max_drawdown || 0) * 100).toFixed(2) + '%');

    // 成交统计
    setText('rTrades', gm.n_trades || 0);
    setText('rBuys', gm.n_buys || 0);
    setText('rSells', gm.n_sells || 0);
    setText('rLost', gm.n_lost_fills || 0);

    drawPriceChart(result.values_df, result.trades_df, gm.failed_trades || []);
    renderTradeTable(result.trades_df, gm.failed_trades || []);
}

// 自定义插件：把买入/卖出点渲染成文字 B / S（红B蓝S，同花顺分时风格）
// datasets[3]=失败交易，渲染成 ✕（红X买失败上方 / 蓝X卖失败下方）
const tradeMarkerPlugin = {
    id: 'tradeMarkerText',
    afterDatasetsDraw(chart) {
        const { ctx } = chart;

        const drawLabel = (meta, text, color, dy, font = 'bold 12px Arial') => {
            ctx.save();
            ctx.font = font;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            (meta.data || []).forEach(p => {
                if (p.skip || p.hidden) return;
                ctx.fillStyle = '#ffffff';
                ctx.fillRect(p.x - 9, p.y + dy - 8, 18, 16);
                ctx.fillStyle = color;
                ctx.fillText(text, p.x, p.y + dy);
            });
            ctx.restore();
        };

        // 成功的 B / S
        drawLabel(chart.getDatasetMeta(1), 'B', '#e60012', -16);
        drawLabel(chart.getDatasetMeta(2), 'S', '#1e90ff', 14);

        // 失败的 ✕（从数据点自带的 side 判断红/蓝、上/下）
        const failMeta = chart.getDatasetMeta(3);
        ctx.save();
        ctx.font = 'bold 13px Arial';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        (failMeta.data || []).forEach(p => {
            if (p.skip || p.hidden) return;
            const side = (p.$raw && p.$raw.side) || '';
            const dy = side === 'buy' ? -16 : 14;
            const color = side === 'buy' ? '#e60012' : '#1e90ff';
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(p.x - 9, p.y + dy - 8, 18, 16);
            ctx.fillStyle = color;
            ctx.fillText('✕', p.x, p.y + dy);
        });
        ctx.restore();
    }
};

function drawPriceChart(valuesDf, tradesDf, failedTrades) {
    const canvas = $('priceChart');
    if (!canvas) return;
    if (priceChart) priceChart.destroy();

    if (!valuesDf || valuesDf.length === 0) return;

    // X 轴用原始时间戳，刻度显示「日期 时间」
    const rawTimestamps = valuesDf.map(row => row.date || row.Date);
    const prices = valuesDf.map(row => parseFloat(row.price || row.Close));

    // 时间 -> 标签 / 该 bar 收盘价（标签必须是 values_df 原样字符串，保证 Chart.js 分类轴精确对齐）
    const labelByTime = new Map();
    const priceByTime = new Map();
    valuesDf.forEach(row => {
        const t = row.date || row.Date;
        if (t) {
            const ts = new Date(t).getTime();
            labelByTime.set(ts, String(t));
            priceByTime.set(ts, parseFloat(row.price || row.Close));
        }
    });

    // 把成交时间对齐到 values_df 的原样标签；找不到则退回成交时间本身
    const alignLabel = (ts) => {
        if (!ts) return null;
        const key = new Date(ts).getTime();
        return labelByTime.get(key) || String(ts);
    };

    // 买卖标记（按成交时间对齐到价格与标签）
    const buys = [];
    const sells = [];
    if (tradesDf && tradesDf.length > 0) {
        tradesDf.forEach(t => {
            const ts = t.timestamp || t.date;
            if (!ts) return;
            const label = alignLabel(ts);
            const price = t.price ? parseFloat(t.price) : (priceByTime.get(new Date(ts).getTime()) || 0);
            if ((t.type || t.side) === 'buy' || (t.type || t.side) === '买入') {
                buys.push({ x: label, y: price, ts: ts, price: t.price, qty: t.quantity || t.qty, amount: t.cost || t.gross_revenue });
            } else {
                sells.push({ x: label, y: price, ts: ts, price: t.price, qty: t.quantity || t.qty, amount: t.gross_revenue || t.cost });
            }
        });
    }

    // 失败交易标记：买入失败画在网格价（用当时 bar 收盘价近似定位 y）
    const fails = [];
    (failedTrades || []).forEach(f => {
        const ts = f.timestamp;
        if (!ts) return;
        const label = alignLabel(ts);
        const y = f.price ? parseFloat(f.price) : (priceByTime.get(new Date(ts).getTime()) || 0);
        fails.push({
            x: label, y: y, ts: ts, side: f.side,
            qty: f.qty, price: f.price,
            need: f.need, cash: f.cash, reason: f.reason,
        });
    });

    priceChart = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
            labels: rawTimestamps,
            datasets: [
                {
                    label: '价格',
                    data: prices,
                    borderColor: '#0d6efd',
                    backgroundColor: 'rgba(13,110,253,0.1)',
                    borderWidth: 1.5, pointRadius: 1, pointHoverRadius: 4,
                    tension: 0.1, fill: false, spanGaps: true, z: 1
                },
                {
                    label: '买入',
                    data: buys,
                    // 不画圆点，但设大悬停半径让鼠标能触发 tooltip（文字 B 由插件绘制）
                    pointRadius: 5, pointHoverRadius: 4,
                    pointBackgroundColor: 'rgba(0,0,0,0)',
                    pointHoverBackgroundColor: 'rgba(230,0,18,0.15)',
                    showLine: false, z: 4
                },
                {
                    label: '卖出',
                    data: sells,
                    pointRadius: 5, pointHoverRadius: 14,
                    pointBackgroundColor: 'rgba(0,0,0,0)',
                    pointHoverBackgroundColor: 'rgba(30,144,255,0.15)',
                    showLine: false, z: 4
                },
                {
                    label: '失败',
                    data: fails,
                    pointRadius: 5, pointHoverRadius: 14,
                    pointBackgroundColor: 'rgba(0,0,0,0)',
                    pointHoverBackgroundColor: 'rgba(120,120,120,0.15)',
                    showLine: false, z: 5
                }
            ]
        },
        plugins: [tradeMarkerPlugin],
        options: {
            responsive: true, maintainAspectRatio: false,
            // 悬停 B/S/X 文字标记时，命中最近的透明数据点，只显示该标记自身信息
            interaction: { mode: 'nearest', intersect: true },
            scales: {
                y: { title: { display: true, text: '价格' }, grid: { color: 'rgba(0,0,0,0.1)' } },
                x: {
                    grid: { color: 'rgba(0,0,0,0.1)' },
                    ticks: {
                        maxTicksLimit: 12,
                        maxRotation: 0,
                        callback: function(value) { return formatAxisLabel(this.getLabelForValue(value)); }
                    }
                }
            },
            plugins: {
                legend: { display: false },
                tooltip: {
                    callbacks: {
                        title: (items) => {
                            // 买卖/失败是散点数据集，dataIndex 与 valuesDf 行号不对应。
                            // 优先用标记点自带的 ts；价格线(datasetIndex=0)再用 valuesDf 行号兜底。
                            const ctx = items[0];
                            const raw = ctx.raw || {};
                            if (raw.ts) return formatTimeLabel(raw.ts);
                            if (ctx.datasetIndex === 0) {
                                const row = valuesDf[ctx.dataIndex];
                                return row ? formatTimeLabel(row.date || row.Date) : '';
                            }
                            return raw.x || '';
                        },
                        label: (ctx) => {
                            if (ctx.datasetIndex === 0) return '价格: ' + formatNum(ctx.parsed.y);
                            const d = ctx.raw || {};
                            // 失败交易：显示份数、金额、失败原因
                            if (ctx.datasetIndex === 3) {
                                const side = d.side === 'buy' ? '买入失败' : '卖出失败';
                                const reason = d.reason || '未知';
                                if (d.side === 'buy') {
                                    return `${side} @ ${formatNum(d.price)} × ${d.qty || '?'}份，需 ${formatCurrency(d.need)}，可用 ${formatCurrency(d.cash)}（${reason}）`;
                                }
                                return `${side} @ ${formatNum(d.price)} × ${d.qty || '?'}份（${reason}）`;
                            }
                            // 成功交易：显示份数、金额
                            const dir = ctx.datasetIndex === 1 ? '买入' : '卖出';
                            return `${dir} @ ${formatNum(d.price)} × ${d.qty || '?'}份 = ${formatCurrency(d.amount)}`;
                        }
                    }
                }
            }
        }
    });
}

function renderTradeTable(tradesDf, failedTrades) {
    const tbody = $('tradeTbody');
    if (!tbody) return;
    const countLabel = $('tradeCountLabel');

    // 成功交易
    const okRows = (tradesDf || []).map(t => {
        const isBuy = t.type === 'buy' || t.side === 'buy';
        const qty = t.quantity || t.qty || 0;
        const price = parseFloat(t.price);
        return {
            ok: true,
            seq: t.seq !== undefined ? t.seq : null,
            ts: t.timestamp || t.date,
            side: isBuy ? '买入' : '卖出',
            price,
            qty,
            amount: isBuy ? (t.cost || price * qty) : (t.gross_revenue || price * qty),
            fee: t.commission || 0,
            pnl: t.profit_loss || 0,
        };
    });

    // 失败交易
    const failRows = (failedTrades || []).map(f => {
        const isBuy = f.side === 'buy';
        return {
            ok: false,
            seq: f.seq !== undefined ? f.seq : null,
            ts: f.timestamp,
            side: isBuy ? '买入失败' : '卖出失败',
            price: parseFloat(f.price || 0),
            qty: f.qty || 0,
            amount: f.need || 0,
            fee: 0,
            pnl: 0,
            reason: f.reason || '',
            cash: f.cash,
        };
    });

    // 合并后按时间升序；同时间点多笔交易再按执行序号（真实触发先后）排序
    const rows = okRows.concat(failRows).sort((a, b) => {
        const dt = new Date(a.ts) - new Date(b.ts);
        if (dt !== 0) return dt;
        const sa = a.seq === null || a.seq === undefined ? Infinity : a.seq;
        const sb = b.seq === null || b.seq === undefined ? Infinity : b.seq;
        return sa - sb;
    });

    if (rows.length === 0) {
        tbody.innerHTML = '<tr><td colspan="7" class="text-center text-muted">本次回测无成交</td></tr>';
        if (countLabel) countLabel.textContent = '共 0 笔';
        return;
    }

    tbody.innerHTML = rows.map(r => {
        const isBuy = r.side.indexOf('买入') >= 0;
        const badge = r.ok
            ? `<span class="badge ${isBuy ? 'badge-buy' : 'badge-sell'}">${r.side}</span>`
            : `<span class="badge badge-fail">${isBuy ? '✕ 买入失败' : '✕ 卖出失败'}</span>`;
        const time = formatAxisLabel(r.ts) || String(r.ts);
        const pnlCls = r.pnl > 0 ? 'text-danger' : (r.pnl < 0 ? 'text-success' : '');
        const pnlText = r.ok ? (isBuy ? '-' : (r.pnl >= 0 ? '+' : '') + formatCurrency(r.pnl)) : '-';
        // 失败行：金额列显示需资金/可用资金，附加原因
        const amountCell = r.ok
            ? `<td style="text-right">${formatCurrency(r.amount)}</td>`
            : `<td style="text-right">${r.reason === '资金不足' ? formatCurrency(r.cash) : ''} <small class="text-muted">${r.reason}</small></td>`;
        return `<tr ${r.ok ? '' : 'class="table-light"'}>
            <td>${time}</td>
            <td>${badge}</td>
            <td style="text-right">${formatNum(r.price)}</td>
            <td style="text-right">${r.qty}</td>
            ${amountCell}
            <td style="text-right">${formatCurrency(r.fee)}</td>
            <td style="text-right ${pnlCls}">${pnlText}</td>
        </tr>`;
    }).join('');

    if (countLabel) countLabel.textContent = `共 ${rows.length} 笔`;
}

document.addEventListener('DOMContentLoaded', loadResult);
