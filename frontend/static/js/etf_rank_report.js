// T+0 ETF 排行报告页：加载历史报告列表，渲染收益排行表格 + ECharts 条形图，支持下载 JSON。
(async function main() {
    const reportListEl = document.getElementById('reportList');
    const rankTbody = document.getElementById('rankTbody');
    const reportTitle = document.getElementById('reportTitle');
    const reportMeta = document.getElementById('reportMeta');
    const btnDownload = document.getElementById('btnDownloadJson');
    const genStatus = document.getElementById('genStatus');
    const btnGenOne = document.getElementById('btnGenOne');
    const btnGenAll = document.getElementById('btnGenAll');
    const capitalLabel = document.getElementById('genCapitalLabel');
    let chart = null;
    let pollTimer = null;

    // 读取回测页保存的初始资金（localStorage），用于显示与生成
    function getBacktestCapital() {
        try {
            const s = JSON.parse(localStorage.getItem('backtestState') || '{}');
            const v = parseFloat(s && s.initialCapital);
            return isNaN(v) || v <= 0 ? 100000 : v;
        } catch (e) { return 100000; }
    }

    function startPolling() {
        if (pollTimer) return;
        document.getElementById('genProgressWrap').classList.remove('d-none');
        const tick = async () => {
            const { ok, data } = await apiRequest('/api/data/etf-rank-report/status');
            if (!ok) { stopPolling(); return; }
            if (data.running) {
                const taskPct = data.total > 0 ? (data.done / data.total * 100) : 0;
                const etfPct = data.etfs_total > 0 ? (data.etfs_done / data.etfs_total * 100) : 0;
                // 综合进度：任务级占 10%，标的级占 90%（标的细粒度更直观）
                const pct = Math.round((taskPct * 0.1 + etfPct * 0.9));
                setProgress(pct, `任务 ${data.done}/${data.total} · 标的 ${data.etfs_done}/${data.etfs_total || '?'}`);
                genStatus.textContent = `生成中 ${data.done}/${data.total}，标的 ${data.etfs_done}/${data.etfs_total || '?'} ...`;
                pollTimer = setTimeout(tick, 3000);
            } else {
                setProgress(100, '完成');
                genStatus.textContent = '完成';
                stopPolling();
                loadReports();
            }
        };
        setTimeout(tick, 2000);
    }

    function setProgress(pct, detail) {
        const bar = document.getElementById('genProgressBar');
        const text = document.getElementById('genProgressText');
        const detailEl = document.getElementById('genProgressDetail');
        if (bar) bar.style.width = pct + '%';
        if (text) text.textContent = pct + '%';
        if (detailEl) detailEl.textContent = detail || '';
    }

    function stopPolling() {
        if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
    }

    async function generateOne() {
        const body = {
            mode: document.getElementById('genMode').value,
            days: parseInt(document.getElementById('genDays').value, 10),
            capital: getBacktestCapital(),
        };
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/generate-one', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!ok) {
            if (data.running) genStatus.textContent = '已有任务在运行中';
            else genStatus.textContent = '启动失败：' + (data.error || '');
            return;
        }
        genStatus.textContent = `已启动生成（${body.mode} · 近${body.days}日），请稍候...`;
        startPolling();
    }

    async function generateAll() {
        const body = { capital: getBacktestCapital() };
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/generate', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!ok) {
            if (data.running) genStatus.textContent = '已有任务在运行中';
            else genStatus.textContent = '启动失败：' + (data.error || '');
            return;
        }
        genStatus.textContent = '已启动全量生成，请稍候...';
        startPolling();
    }

    // 加载报告列表
    async function loadReports() {
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/list');
        if (!ok) {
            reportListEl.innerHTML = '<div class="text-center text-danger py-3">加载失败</div>';
            return;
        }
        const reports = data.reports || [];
        if (reports.length === 0) {
            reportListEl.innerHTML = '<div class="text-center text-muted py-3">暂无报告，请点上方"生成排行报告"</div>';
            return;
        }
        reportListEl.innerHTML = reports.map((r, i) => {
            const top = (r.top_return_pct != null) ? (r.top_return_pct > 0 ? '+' : '') + r.top_return_pct + '%' : '-';
            const safe = encodeURIComponent(r.file);
            return `<div class="report-item" data-idx="${i}" data-file="${r.file}">
                <div class="d-flex justify-content-between align-items-center">
                    <span class="fw-bold">${r.mode === 'trade' ? '成交驱动' : '到价驱动'} · 近${r.days}日</span>
                    <div class="d-flex align-items-center gap-1">
                        <span class="ret-${r.top_return_pct >= 0 ? 'pos' : 'neg'}">${top}</span>
                        <button class="btn btn-sm btn-outline-danger" style="padding:0 0.25rem; font-size:10px;"
                                onclick="event.stopPropagation(); deleteReport('${safe}')" title="删除报告">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </div>
                </div>
                <div class="text-muted" style="font-size:11px;">成功 ${r.total} / 跳过 ${r.skipped} · ${r.generated_at || ''}</div>
            </div>`;
        }).join('');
        const items = reports.map(r => r);
        document.querySelectorAll('.report-item').forEach(el => {
            el.addEventListener('click', () => selectReport(items[el.dataset.idx]));
        });
        if (items.length > 0) selectReport(items[0]);
    }

    // 选中某份报告：拉取内容并渲染表格 + 条形图
    async function selectReport(item) {
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/' + encodeURIComponent(item.file));
        if (!ok) {
            rankTbody.innerHTML = '<tr><td colspan="8" class="text-center text-danger">加载报告失败</td></tr>';
            return;
        }
        renderReport(data, item.file);
        document.querySelectorAll('.report-item').forEach(el => {
            el.classList.toggle('active', el.dataset.file === item.file);
        });
        btnDownload.disabled = false;
        btnDownload.onclick = () => downloadJson(data, item.file);
    }

    function renderReport(rep, file) {
        const modeName = rep.mode === 'trade' ? '成交驱动' : '到价驱动';
        const ranked = (rep.ranked || []).slice().sort((a, b) => (b.return_pct || -1e9) - (a.return_pct || -1e9));
        reportTitle.innerHTML = `<i class="fas fa-list-check me-2"></i>收益排行 · ${modeName} · 近${rep.days}交易日`;
        // 区间是"最近 N 个交易日"的回推结果（跨周末/节假日会拉开日历距离），故标注天数语义。
        // 若 end_date 与请求的 requested_end_date 不一致（数据源未更新到当天），标注"数据截至"。
        const aligned = rep.end_date_aligned && rep.effective_end_date;
        const endNote = aligned
            ? ` · 数据截至 ${rep.effective_end_date}（请求 ${rep.requested_end_date || '-'} 无数据）`
            : '';
        reportMeta.textContent = `资金 ${rep.capital} · ${rep.interval || ''} · ${rep.data_source || ''} · 近${rep.days}交易日（${rep.start_date || '-'} ~ ${rep.effective_end_date || rep.end_date || '-'}）${endNote} · 成功 ${rep.total} 跳过 ${(rep.skipped || []).length}`;

        // 表格（同现有排行样式）
        if (ranked.length === 0) {
            rankTbody.innerHTML = '<tr><td colspan="8" class="text-center text-muted">无有效结果（候选标的均拉不到数据或无法推算）</td></tr>';
        } else {
            rankTbody.innerHTML = ranked.map((r, idx) => {
                const ret = r.return_pct >= 0 ? '+' : '';
                const cls = r.return_pct >= 0 ? 'ret-pos' : 'ret-neg';
                return `<tr>
                    <td>${idx + 1}</td>
                    <td><b>${r.symbol}</b></td>
                    <td>${r.name || '-'}</td>
                    <td style="text-right" class="${cls}">${ret}${r.return_pct}%</td>
                    <td style="text-right">${r.p0}</td>
                    <td style="text-right">${r.grid_size}</td>
                    <td style="text-right">${r.lot_size}</td>
                    <td style="text-right">${r.n_buys || 0}/${r.n_sells || 0}</td>
                </tr>`;
            }).join('');
        }

        // ECharts 横向条形图（Top 15）
        renderChart(ranked);
    }

    function renderChart(ranked) {
        const top = ranked.slice(0, 15); // 按排名顺序（高到低）
        const labels = top.map(r => r.symbol);
        const names = top.map(r => r.name || '');
        const values = top.map(r => r.return_pct);
        const colors = top.map(r => r.return_pct >= 0 ? '#dc3545' : '#198754');

        const el = document.getElementById('rankChart');
        if (!chart) chart = echarts.init(el);
        // rankChart 自身为 600px 高，按它实际尺寸让 ECharts 撑满
        if (el && el.clientHeight) chart.resize({ width: el.clientWidth, height: el.clientHeight });
        chart.setOption({
            grid: { left: 50, right: 24, top: 28, bottom: 64 },
            xAxis: {
                type: 'category',
                data: labels,
                axisLabel: {
                    fontSize: 10,
                    interval: 0,
                    rotate: 45,
                    // 标的代码（去 sh./sz. 前缀）+ 名称，分两行展示
                    formatter: (v, idx) => {
                        const code = String(v).replace(/^sh\.|^sz\./, '');
                        const nm = names[idx] ? '\n' + names[idx] : '';
                        return code + nm;
                    }
                }
            },
            yAxis: {
                type: 'value',
                name: '收益率',
                nameTextStyle: { fontSize: 11 },
                axisLabel: { formatter: '{value}%' }
            },
            tooltip: {
                trigger: 'axis',
                axisPointer: { type: 'shadow' },
                formatter: p => {
                    const i = p[0];
                    const r = top[i.dataIndex];
                    return `${r.symbol} ${r.name || ''}<br/>收益率 ${i.value}%<br/>买 ${r.n_buys || 0} / 卖 ${r.n_sells || 0}`;
                }
            },
            series: [{
                type: 'bar',
                data: values,
                itemStyle: { color: (p) => colors[p.dataIndex] },
                label: {
                    show: true,
                    position: 'inside',
                    color: '#fff',
                    fontSize: 10,
                    formatter: p => (p.value > 0 ? '+' : '') + p.value + '%'
                },
                barWidth: '55%'
            }]
        });
        window.addEventListener('resize', () => chart && chart.resize());
    }

    function downloadJson(rep, file) {
        const blob = new Blob([JSON.stringify(rep, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = file;
        a.click();
        URL.revokeObjectURL(a.href);
    }

    // 删除报告（confirm 后调 DELETE 接口，刷新列表并清空当前图表）
    window.deleteReport = async function (file) {
        if (!confirm('确定要删除报告 ' + file + ' 吗？')) return;
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/' + encodeURIComponent(file), { method: 'DELETE' });
        if (!ok) {
            showAlert('删除失败：' + (data.error || ''), 'danger');
            return;
        }
        // 清空当前选中图表，避免指向已删除的报告
        rankTbody.innerHTML = '<tr><td colspan="8" class="text-center text-muted">请先从左侧选择一份报告</td></tr>';
        if (chart) chart.clear();
        loadReports();
    };

    // 生成按钮事件绑定
    if (btnGenOne) btnGenOne.addEventListener('click', generateOne);
    if (btnGenAll) btnGenAll.addEventListener('click', generateAll);
    // 显示回测页资金
    if (capitalLabel) capitalLabel.textContent = getBacktestCapital();

    // 页面加载时恢复进度：若后台有生成任务在跑（刷新前已启动），接续轮询并恢复进度条
    async function restoreProgress() {
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/status');
        if (ok && data && data.running) {
            startPolling();
        }
    }
    restoreProgress();

    loadReports();
})();
