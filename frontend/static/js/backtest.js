// DeltaFStation 策略分析页面JavaScript
// DOM 辅助函数 $ 已在 common.js 中定义
let currentStrategy = null;
// 网格交易模式：trigger 到价触发 / trade 成交驱动（默认到价触发）
let _gridMode = 'trigger';
function getGridMode() {
    // 优先跟随策略：选成交驱动策略用 trade，选到价触发策略用 trigger
    if (currentStrategy) {
        return currentStrategy.id === 'GridTradeDrivenStrategy' ? 'trade' : 'trigger';
    }
    const el = $('gridModeSelect');
    if (el && el.value) return el.value;
    return _gridMode;
}

// 根据当前策略联动"网格类型"下拉框，保证策略与模式一致
function syncGridModeSelect() {
    const sel = $('gridModeSelect');
    if (!sel) return;
    sel.value = getGridMode();
}

// 最近一次网格回测的 result_id（用于跳转分时明细页）
let currentGridResultId = null;
// 标的目录与自动补全状态
let symbolCatalogLoaded = false;
let symbolCatalogWarned = false;
let symbolCatalogItems = [];
let symbolSuggestionIndex = -1;

// =========================
// 日期处理辅助函数（优化：统一日期格式化）
// =========================
function formatDateToYYYYMMDD(date) {
    if (!date) return '';
    if (typeof date === 'string') {
        return date.split(' ')[0].split('T')[0];
    }
    return new Date(date).toISOString().split('T')[0];
}

function formatDateToMonth(dateStr) {
    if (!dateStr) return '';
    try {
        const date = new Date(dateStr);
        if (isNaN(date.getTime())) return '';
        const yearShort = String(date.getFullYear()).substring(2);
        const month = date.getMonth() + 1;
        return `${yearShort}/${month}`;
    } catch (e) {
        return '';
    }
}

function generateMonthLabels(dateArray) {
    const monthSet = new Set();
    return dateArray.map(d => {
        if (!d) return '';
        const monthKey = formatDateToMonth(d);
        if (!monthKey || monthSet.has(monthKey)) return '';
        monthSet.add(monthKey);
        return monthKey;
    });
}

// 优化：简化日期序列生成
function generateDateSequence(startDate, count) {
    const start = startDate ? new Date(startDate) : new Date();
    return Array.from({ length: count }, (_, i) => {
        const date = new Date(start);
        date.setDate(date.getDate() + i);
        return formatDateToYYYYMMDD(date);
    });
}

function parseValuesDf(valuesDf) {
    if (!valuesDf || !Array.isArray(valuesDf) || valuesDf.length === 0) {
        return { portfolioValues: [], dates: [], rawDates: [] };
    }
    
    const portfolioValues = [];
    const rawDates = [];
    
    valuesDf.forEach(row => {
        // 优先尝试首字母大写的键名，否则使用常见键名
        const value = row['Value'] || row['total_value'] || row['portfolio_value'];
        const date = row['Date'] || row['date'];

        if (value !== undefined && value !== null) {
            portfolioValues.push(parseFloat(value));
            rawDates.push(date ? formatDateToYYYYMMDD(date) : null);
        }
    });
    
    // 如果没有日期数据，生成默认日期
    if (rawDates.length === 0 && portfolioValues.length > 0) {
        rawDates.push(...portfolioValues.map((_, i) => `Day ${i + 1}`));
    }
    
    // 生成月份标签用于x轴显示
    const dates = rawDates.length > 0 ? generateMonthLabels(rawDates) : [];
    
    return { portfolioValues, dates, rawDates };
}

function getChartBaseOptions() {
    return {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { intersect: false, mode: 'index' },
        plugins: {
            tooltip: {
                backgroundColor: 'rgba(0, 0, 0, 0.8)',
                padding: 12,
                titleFont: { size: 14, weight: 'bold' },
                bodyFont: { size: 13 }
            }
        },
        scales: {
            y: {
                grid: { 
                    color: 'rgba(0, 0, 0, 0.1)', 
                    drawBorder: true,
                    lineWidth: 1
                }
            },
            x: {
                grid: { 
                    color: 'rgba(0, 0, 0, 0.1)', 
                    drawBorder: true,
                    lineWidth: 1
                }
            }
        }
    };
}

function getStandardXAxisConfig() {
    return {
        title: { display: false },
        ticks: {
            font: { size: 11 },
            maxRotation: 0,
            minRotation: 0,
            callback: function(value) {
                const label = this.getLabelForValue(value);
                if (!label || label.trim() === '') return '';
                const formatted = formatDateToMonth(label);
                return formatted || label;
            },
            maxTicksLimit: undefined,
            autoSkip: false,
            autoSkipPadding: 0
        },
        grid: { 
            color: 'rgba(0, 0, 0, 0.1)', 
            drawBorder: true,
            lineWidth: 1
        }
    };
}

function getStandardYAxisConfig(callback = null, beginAtZero = false) {
    return {
        beginAtZero,
        title: { display: false },
        ticks: {
            font: { size: 12 },
            callback: callback || (v => v.toFixed(2))
        },
        grid: { 
            color: 'rgba(0, 0, 0, 0.1)', 
            drawBorder: true,
            lineWidth: 1
        }
    };
}

document.addEventListener('DOMContentLoaded', async function() {
    // 初始化 Flatpickr 日期选择器
    const datePickerConfig = {
        locale: 'zh',
        dateFormat: 'Y-m-d',
        allowInput: true,
        monthSelectorType: 'static',
        yearSelectorType: 'dropdown', // 关键优化：点击年份直接下拉选择
        onReady: function(selectedDates, dateStr, instance) {
            // 优化外观：让年份和月份更易点击
            const calendar = instance.calendarContainer;
            if (calendar) {
                calendar.style.fontSize = '12px';
            }
        }
    };
    
    flatpickr('.date-picker', datePickerConfig);

    // 先设置默认日期，避免阻塞 UI
    const today = new Date();
    const twoYearsAgo = new Date(today);
    twoYearsAgo.setFullYear(twoYearsAgo.getFullYear() - 2);
    
    // 设置 input 初始值
    const startInput = $('backtestStartDate');
    const endInput = $('backtestEndDate');
    if (startInput && endInput) {
        startInput.value = formatDateToYYYYMMDD(twoYearsAgo);
        endInput.value = formatDateToYYYYMMDD(today);
    }

    // 首先加载策略列表（最关键的交互）
    await loadStrategies();
    // 策略列表就绪后，恢复上次的回测参数（从分时明细页返回时生效）
    restoreBacktestState();
    bindSymbolAutocomplete();
    bindSymbol2Autocomplete();
    bindBacktestDataSourceSwitch();
    // 网格类型下拉框：手动切换模式时联动对应网格策略
    const gridModeSel = $('gridModeSelect');
    if (gridModeSel) gridModeSel.addEventListener('change', handleGridModeChange);
    await loadSymbolCatalog();

    // 回测历史和数据文件改为分步、延迟加载，减轻首屏卡顿
    setTimeout(() => {
        loadBacktestHistory();
    }, 300);

    setTimeout(() => {
        loadDataFiles();
    }, 800);

    // 初始化 SSE 日志监听
    initLogStream();
});

function initLogStream() {
    const consoleDiv = document.getElementById('liveConsole');
    if (!consoleDiv) return;

    // 使用 EventSource 连接后端 SSE 接口
    const eventSource = new EventSource('/api/logs/stream');

    eventSource.onmessage = function(event) {
        const logLine = document.createElement('div');
        logLine.style.marginBottom = '1px';
        logLine.style.padding = '1px 5px';
        
        // 如果是系统或错误日志，标记颜色
        if (event.data.includes('ERROR')) {
            logLine.style.color = '#dc3545'; // Bootstrap danger color
            logLine.style.fontWeight = 'bold';
        } else if (event.data.includes('WARNING')) {
            logLine.style.color = '#fd7e14'; // Bootstrap warning color
        } else if (event.data.includes('[SYSTEM]')) {
            logLine.style.color = '#0d6efd'; // Bootstrap primary color
        }

        logLine.textContent = event.data;
        
        // 如果是第一次接收，清空占位符
        if (consoleDiv.querySelector('.italic')) {
            consoleDiv.innerHTML = '';
        }

        consoleDiv.appendChild(logLine);

        // 自动滚动到底部
        consoleDiv.scrollTop = consoleDiv.scrollHeight;
        
        // 限制行数，避免内存占用过大
        if (consoleDiv.childNodes.length > 200) {
            consoleDiv.removeChild(consoleDiv.firstChild);
        }
    };

    eventSource.onerror = function() {
        console.error("SSE connection lost. Reconnecting...");
        // 浏览器会自动尝试重新连接，这里仅作记录
    };
}

// =========================
// 标的输入与目录模块
// =========================
function escapeHtml(text) {
    return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function extractSymbolCode(rawValue) {
    // 兼容 "000001.SS - 上证指数" / "sz.000001 - 平安银行" 展示值，提取真实代码。
    const input = (rawValue || '').trim();
    if (!input) return '';
    const bsMatch = input.match(/\b(?:sh|sz)\.\d{6}\b/i);
    if (bsMatch) return bsMatch[0].toLowerCase();
    const upper = input.toUpperCase();
    const match = upper.match(/[A-Z0-9]+(?:\.[A-Z]{2,3})/);
    return match ? match[0] : upper.split(/\s|-/)[0];
}

function normalizeSymbolItems(items) {
    return (items || []).map(item => {
        let code = String(item.code || '').trim();
        if (!code) return null;
        // baostock 原生 sh./sz. 保持小写；其余统一大写
        code = /^(sh|sz)\./i.test(code) ? code.toLowerCase() : code.toUpperCase();
        const name = String(item.name || '').trim();
        return { code, name };
    }).filter(Boolean);
}

function normalizeBacktestDataSource(source) {
    if (source === 'miniqmt' || source === 'baostock') return source;
    return 'yfinance';
}

function getBacktestDataSource() {
    return normalizeBacktestDataSource($('backtestDataSource')?.value || 'yfinance');
}

function hideSymbolSuggestions() {
    const panel = $('backtestSymbolSuggestions');
    if (!panel) return;
    panel.classList.add('d-none');
    symbolSuggestionIndex = -1;
}

function renderSymbolSuggestions(rawKeyword = '') {
    const panel = $('backtestSymbolSuggestions');
    if (!panel) return;
    const keyword = String(rawKeyword || '').trim().toUpperCase();
    const source = symbolCatalogItems || [];
    if (source.length === 0) {
        hideSymbolSuggestions();
        return;
    }

    const filtered = keyword
        ? source.filter(item => item.code.toUpperCase().includes(keyword) || item.name.toUpperCase().includes(keyword))
        : source;
    const displayItems = filtered.slice(0, 50);
    if (displayItems.length === 0) {
        hideSymbolSuggestions();
        return;
    }

    panel.innerHTML = displayItems.map((item, idx) => `
        <div class="symbol-suggestion-item ${idx === symbolSuggestionIndex ? 'active' : ''}" data-code="${escapeHtml(item.code)}" data-name="${escapeHtml(item.name)}">
            <span class="symbol-suggestion-code">${escapeHtml(item.code)}</span>
            <span class="symbol-suggestion-name">${escapeHtml(item.name || '--')}</span>
        </div>
    `).join('');
    panel.classList.remove('d-none');
}

function updateSymbolSuggestionHighlight(panel) {
    const suggestionPanel = panel || $('backtestSymbolSuggestions');
    if (!suggestionPanel) return;
    const visibleItems = suggestionPanel.querySelectorAll('.symbol-suggestion-item');
    visibleItems.forEach((item, idx) => {
        item.classList.toggle('active', idx === symbolSuggestionIndex);
    });
}

function applySymbolSelection(code, name = '') {
    const input = $('backtestSymbol');
    if (!input) return;
    input.value = name ? `${code} - ${name}` : code;
    hideSymbolSuggestions();
}

function bindSymbolAutocomplete() {
    const input = $('backtestSymbol');
    const panel = $('backtestSymbolSuggestions');
    if (!input || !panel) return;

    input.addEventListener('focus', () => {
        renderSymbolSuggestions(input.value);
    });

    input.addEventListener('input', () => {
        symbolSuggestionIndex = -1;
        renderSymbolSuggestions(input.value);
    });

    // 支持键盘上下选择建议项，Enter 确认。
    input.addEventListener('keydown', (event) => {
        const visibleItems = panel.querySelectorAll('.symbol-suggestion-item');
        if (panel.classList.contains('d-none') || visibleItems.length === 0) return;

        if (event.key === 'ArrowDown') {
            event.preventDefault();
            symbolSuggestionIndex = (symbolSuggestionIndex + 1) % visibleItems.length;
            updateSymbolSuggestionHighlight(panel);
        } else if (event.key === 'ArrowUp') {
            event.preventDefault();
            symbolSuggestionIndex = symbolSuggestionIndex <= 0 ? visibleItems.length - 1 : symbolSuggestionIndex - 1;
            updateSymbolSuggestionHighlight(panel);
        } else if (event.key === 'Enter') {
            if (symbolSuggestionIndex >= 0 && symbolSuggestionIndex < visibleItems.length) {
                event.preventDefault();
                const target = visibleItems[symbolSuggestionIndex];
                applySymbolSelection(target.dataset.code || '', target.dataset.name || '');
            }
        } else if (event.key === 'Escape') {
            hideSymbolSuggestions();
        }
    });

    panel.addEventListener('mousedown', (event) => {
        const target = event.target.closest('.symbol-suggestion-item');
        if (!target) return;
        event.preventDefault();
        applySymbolSelection(target.dataset.code || '', target.dataset.name || '');
    });

    document.addEventListener('click', (event) => {
        if (!input.contains(event.target) && !panel.contains(event.target)) {
            hideSymbolSuggestions();
        }
    });
}

// ---- 标的2 自动补全（与标的1 同源目录，独立面板与高亮，互不干扰）----
let symbol2SuggestionIndex = -1;

function hideSymbol2Suggestions() {
    const panel = $('backtestSymbol2Suggestions');
    if (!panel) return;
    panel.classList.add('d-none');
    symbol2SuggestionIndex = -1;
}

function renderSymbol2Suggestions(rawKeyword = '') {
    const panel = $('backtestSymbol2Suggestions');
    if (!panel) return;
    const keyword = String(rawKeyword || '').trim().toUpperCase();
    const source = symbolCatalogItems || [];
    if (source.length === 0) {
        hideSymbol2Suggestions();
        return;
    }
    const filtered = keyword
        ? source.filter(item => item.code.toUpperCase().includes(keyword) || item.name.toUpperCase().includes(keyword))
        : source;
    const displayItems = filtered.slice(0, 50);
    if (displayItems.length === 0) {
        hideSymbol2Suggestions();
        return;
    }
    panel.innerHTML = displayItems.map((item, idx) => `
        <div class="symbol-suggestion-item ${idx === symbol2SuggestionIndex ? 'active' : ''}" data-code="${escapeHtml(item.code)}" data-name="${escapeHtml(item.name)}">
            <span class="symbol-suggestion-code">${escapeHtml(item.code)}</span>
            <span class="symbol-suggestion-name">${escapeHtml(item.name || '--')}</span>
        </div>
    `).join('');
    panel.classList.remove('d-none');
}

function applySymbol2Selection(code, name = '') {
    const input = $('backtestSymbol2');
    if (!input) return;
    input.value = name ? `${code} - ${name}` : code;
    hideSymbol2Suggestions();
}

function bindSymbol2Autocomplete() {
    const input = $('backtestSymbol2');
    const panel = $('backtestSymbol2Suggestions');
    if (!input || !panel) return;

    input.addEventListener('focus', () => renderSymbol2Suggestions(input.value));

    input.addEventListener('input', () => {
        symbol2SuggestionIndex = -1;
        renderSymbol2Suggestions(input.value);
    });

    input.addEventListener('keydown', (event) => {
        const visibleItems = panel.querySelectorAll('.symbol-suggestion-item');
        if (panel.classList.contains('d-none') || visibleItems.length === 0) return;

        if (event.key === 'ArrowDown') {
            event.preventDefault();
            symbol2SuggestionIndex = (symbol2SuggestionIndex + 1) % visibleItems.length;
            panel.querySelectorAll('.symbol-suggestion-item').forEach((it, idx) =>
                it.classList.toggle('active', idx === symbol2SuggestionIndex));
        } else if (event.key === 'ArrowUp') {
            event.preventDefault();
            symbol2SuggestionIndex = symbol2SuggestionIndex <= 0 ? visibleItems.length - 1 : symbol2SuggestionIndex - 1;
            panel.querySelectorAll('.symbol-suggestion-item').forEach((it, idx) =>
                it.classList.toggle('active', idx === symbol2SuggestionIndex));
        } else if (event.key === 'Enter') {
            if (symbol2SuggestionIndex >= 0 && symbol2SuggestionIndex < visibleItems.length) {
                event.preventDefault();
                const target = visibleItems[symbol2SuggestionIndex];
                applySymbol2Selection(target.dataset.code || '', target.dataset.name || '');
            }
        } else if (event.key === 'Escape') {
            hideSymbol2Suggestions();
        }
    });

    panel.addEventListener('mousedown', (event) => {
        const target = event.target.closest('.symbol-suggestion-item');
        if (!target) return;
        event.preventDefault();
        applySymbol2Selection(target.dataset.code || '', target.dataset.name || '');
    });

    document.addEventListener('click', (event) => {
        if (!input.contains(event.target) && !panel.contains(event.target)) {
            hideSymbol2Suggestions();
        }
    });
}

async function loadSymbolCatalog(refresh = false) {
    const source = getBacktestDataSource();
    const refreshParam = refresh ? '&refresh=true' : '';
    const { ok, data } = await apiRequest(`/api/data/symbols/catalog?source=${encodeURIComponent(source)}${refreshParam}`);

    if (ok && data && Array.isArray(data.items) && data.items.length > 0) {
        symbolCatalogItems = normalizeSymbolItems(data.items);
        renderSymbolSuggestions($('backtestSymbol')?.value || '');
        symbolCatalogLoaded = true;
        if (data.stale && data.warning && !symbolCatalogWarned) {
            showAlert(`标的目录使用本地缓存：${data.warning}`, 'warning');
            symbolCatalogWarned = true;
        }
        return;
    }

    // 切源失败时保留旧字典，避免建议列表瞬间清空。
    symbolCatalogLoaded = symbolCatalogItems.length > 0;
    if (!symbolCatalogWarned) {
        showAlert((data && data.error) || `${source} 标的列表加载失败，仍可手工输入代码回测`, 'warning');
        symbolCatalogWarned = true;
    }
}

function bindBacktestDataSourceSwitch() {
    const sourceSelect = $('backtestDataSource');
    const symbolInput = $('backtestSymbol');
    if (!sourceSelect || !symbolInput) return;

    sourceSelect.addEventListener('change', async () => {
        const source = getBacktestDataSource();
        const symbol2Input = $('backtestSymbol2');
        if (!symbolInput.value.trim()) {
            if (source === 'baostock') symbolInput.value = 'sz.000001';
            else if (source === 'miniqmt') symbolInput.value = '000001.SZ';
        }
        await loadSymbolCatalog();
        renderSymbolSuggestions(symbolInput.value);
        // 同步刷新标的2的候选面板
        if (symbol2Input) renderSymbol2Suggestions(symbol2Input.value);
    });
}

function clearConsole() {
    const consoleDiv = document.getElementById('liveConsole');
    if (consoleDiv) {
        consoleDiv.innerHTML = '<div class="text-muted italic">控制台已清空...</div>';
    }
}

async function loadStrategies() {
    const { ok, data } = await apiRequest('/api/strategies');
    const select = $('backtestStrategySelect');
    const gridSelect = $('gridStrategySelect');
    if (!select) return;

    if (!ok || !data.strategies || data.strategies.length === 0) {
        select.innerHTML = '<option value="">暂无策略，请先创建策略</option>';
        if (gridSelect) gridSelect.innerHTML = '<option value="">暂无网格策略</option>';
        return;
    }

    // 网格类策略（T+0 ETF）单独放 gridStrategySelect，其余放主下拉框
    const gridIds = ['GridStrategy', 'GridTradeDrivenStrategy'];
    const gridStrats = data.strategies.filter(s => gridIds.includes(s.id));
    const otherStrats = data.strategies.filter(s => !gridIds.includes(s.id));

    select.innerHTML = '<option value="">请选择策略 (data/strategies)</option>' +
        otherStrats.map(s => `<option value="${s.id}">${s.name}</option>`).join('');
    if (gridSelect) {
        gridSelect.innerHTML = '<option value="">请选择网格策略（T+0 ETF）</option>' +
            gridStrats.map(s => `<option value="${s.id}">${s.name}</option>`).join('');
    }

    // 默认选中：优先网格策略（用户主用），否则主下拉框第一个
    const firstGrid = gridStrats[0];
    const firstOther = otherStrats[0];
    if (firstGrid) {
        if (gridSelect) gridSelect.value = firstGrid.id;
        await selectStrategy(firstGrid.id);
        updateStrategyActionButtons(firstGrid.id);
    } else if (firstOther) {
        select.value = firstOther.id;
        await selectStrategy(firstOther.id);
        updateStrategyActionButtons(firstOther.id);
    }
}

// 网格策略下拉框 change：与主策略下拉框互斥，选中后清空主下拉框
function handleGridStrategySelectChange() {
    const sel = $('gridStrategySelect');
    const main = $('backtestStrategySelect');
    if (!sel || !sel.value) {
        currentStrategy = null;
        updateStrategyActionButtons(null);
        syncGridModeSelect();
        return;
    }
    if (main) main.value = '';   // 互斥：选中网格策略时清空主下拉框
    selectStrategy(sel.value);
    updateStrategyActionButtons(sel.value);
}

// 主策略下拉框 change：与网格下拉框互斥，选中后清空网格下拉框
function handleStrategySelectChange() {
    const select = $('backtestStrategySelect');
    const gridSel = $('gridStrategySelect');
    if (!select || !select.value) {
        currentStrategy = null;
        updateStrategyActionButtons(null);
        syncGridModeSelect();
        return;
    }
    if (gridSel) gridSel.value = '';   // 互斥：选中主策略时清空网格下拉框
    selectStrategy(select.value);
    updateStrategyActionButtons(select.value);
}

// "网格类型"下拉框 change：手动切换模式时，若当前策略与新模式不符则自动切换策略
function handleGridModeChange() {
    const sel = $('gridModeSelect');
    if (!sel) return;
    const mode = sel.value;
    const target = mode === 'trade' ? 'GridTradeDrivenStrategy' : 'GridStrategy';
    const stratSel = $('backtestStrategySelect');
    if (stratSel && currentStrategy && currentStrategy.id !== target) {
        // 当前是网格策略但模式与策略不匹配，自动切到匹配的策略
        stratSel.value = target;
        selectStrategy(target);
        updateStrategyActionButtons(target);
    }
}

async function selectStrategy(strategyId) {
    const { ok, data } = await apiRequest(`/api/strategies/${strategyId}`);
    
    if (ok && data.strategy) {
        currentStrategy = data.strategy;
        const card = $('backtestConfigCard');
        if (card) card.style.display = 'block';
        // 选到网格策略（到价触发 GridStrategy / 成交驱动 GridTradeDrivenStrategy）时
        // 显示网格参数面板与标的2输入框
        const gid = currentStrategy && currentStrategy.id;
        const isGrid = gid === 'GridStrategy' || gid === 'GridTradeDrivenStrategy';
        $('gridParamsPanel')?.classList.toggle('d-none', !isGrid);
        $('symbol2Row')?.classList.toggle('d-none', !isGrid);
        // 策略与网格模式联动：成交驱动策略 → trade，到价触发策略 → trigger
        syncGridModeSelect();
    } else {
        showAlert(data.error || '加载策略失败', 'danger');
    }
}

async function loadDataFiles() {
    const { ok, data } = await apiRequest('/api/data/files');
    const list = $('dataFilesList');
    if (!list) return;
    
    if (!ok || !data.files || data.files.length === 0) {
        list.innerHTML = '<div class="empty-state"><i class="fas fa-database"></i><p>暂无数据文件</p></div>';
        return;
    }
    
    // 同时更新回测参数中的 datalist
    if (!symbolCatalogLoaded) {
        symbolCatalogItems = data.files.map(f => {
            const symbol = f.filename.replace('.csv', '');
            return { code: symbol.toUpperCase(), name: '', label: symbol.toUpperCase() };
        });
        renderSymbolSuggestions($('backtestSymbol')?.value || '');
    }
    
    list.innerHTML = data.files.map(file => {
        const safeFilename = file.filename.replace(/'/g, "\\'");
        return `<div class="data-file-item">
            <div class="d-flex justify-content-between align-items-center">
                <div style="flex: 1; min-width: 0; overflow: hidden;">
                    <div class="text-truncate" style="font-size: 12px; font-weight: 500; margin-bottom: 0.2rem;" title="${file.filename}">${file.filename}</div>
                    <small class="text-muted" style="font-size: 10px;">${formatFileSize(file.size)} | ${formatDateTime(file.modified)}</small>
                </div>
                <div class="btn-group">
                    <button class="btn btn-sm btn-outline-success" style="padding: 0.25rem 0.4rem; font-size: 10px;" onclick="event.stopPropagation(); selectDataFileForBacktest('${safeFilename}')" title="使用此数据进行回测">
                        <i class="fas fa-play"></i>
                    </button>
                    <button class="btn btn-sm btn-outline-primary" style="padding: 0.25rem 0.4rem; font-size: 10px;" onclick="event.stopPropagation(); previewData('${safeFilename}')" title="预览数据">
                        <i class="fas fa-eye"></i>
                    </button>
                    <button class="btn btn-sm btn-outline-danger" style="padding: 0.25rem 0.4rem; font-size: 10px;" onclick="event.stopPropagation(); deleteDataFile('${safeFilename}')" title="删除文件">
                        <i class="fas fa-trash-alt"></i>
                    </button>
                </div>
            </div>
        </div>`;
    }).join('');
}

async function selectDataFileForBacktest(filename) {
    const symbol = filename.replace('.csv', '');
    const symbolInput = $('backtestSymbol');
    if (symbolInput) {
        symbolInput.value = symbol;
        symbolInput.classList.add('is-valid');
        setTimeout(() => symbolInput.classList.remove('is-valid'), 1000);
    }
    
    // 获取文件日期信息并填充
    const { ok, data } = await apiRequest(`/api/data/files/${encodeURIComponent(filename)}`);
    if (ok && data.start_date && data.end_date) {
        const startInput = $('backtestStartDate');
        const endInput = $('backtestEndDate');
        if (startInput) startInput.value = data.start_date;
        if (endInput) endInput.value = data.end_date;
    }
    
    $('backtestConfigCard')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    showAlert(`已选择数据文件: ${filename}`, 'info');
}

async function loadBacktestHistory() {
    const { ok, data } = await apiRequest('/api/backtests');
    const list = $('backtestHistoryList');
    if (!list) return;
    
    if (!ok || !data.results || data.results.length === 0) {
        list.innerHTML = '<div class="empty-state"><i class="fas fa-history"></i><p>暂无回测记录</p></div>';
        return;
    }
    
    list.innerHTML = data.results.map(result => {
        const totalReturn = typeof result.total_return === 'number' ? result.total_return : 0;
        const sharpeRatio = typeof result.sharpe_ratio === 'number' ? result.sharpe_ratio : 0;
        
        // 尝试从文件名提取标的（如果旧数据缺失 symbol 字段）
        let symbol = result.symbol;
        if (!symbol && result.data_file) {
            // 兼容新旧格式：000001.SS.csv 或 000001_2025...csv
            symbol = result.data_file.replace('.csv', '').split('_')[0];
        }
        symbol = (symbol || 'ASSET').toUpperCase();

        // 格式化日期范围：YYMMDD-YYMMDD
        const formatDateShort = (dateStr) => {
            if (!dateStr) return '';
            const d = new Date(dateStr);
            return `${String(d.getFullYear()).substring(2)}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`;
        };
        
        const dateRange = (result.start_date && result.end_date) 
            ? `${formatDateShort(result.start_date)}-${formatDateShort(result.end_date)}`
            : '';
            
        return `
            <div class="backtest-item" onclick="viewBacktestResult('${result.id}')" title="${result.id}">
                <div class="d-flex justify-content-between align-items-center">
                    <div style="flex: 1; min-width: 0;">
                        <div class="d-flex align-items-center mb-1">
                            <h6 class="mb-0 text-truncate" style="font-size: 13px; font-weight: 600;">
                                <span class="text-primary">${result.strategy_id || '未知策略'}</span><span class="text-muted">_${symbol}</span>
                            </h6>
                        </div>
                        <div class="d-flex align-items-center text-muted" style="font-size: 10px;">
                            <span class="me-2"><i class="far fa-calendar-alt me-1"></i>${dateRange}</span>
                            <span><i class="far fa-clock me-1"></i>${formatDateTime(result.created_at || '')}</span>
                        </div>
                    </div>
                    <div class="text-end ms-2" style="flex-shrink: 0;">
                        <div class="fw-bold ${totalReturn >= 0 ? 'text-danger' : 'text-success'}" style="font-size: 14px; line-height: 1.2;">
                            ${totalReturn >= 0 ? '+' : ''}${(totalReturn * 100).toFixed(1)}%
                        </div>
                        <div class="text-muted" style="font-size: 10px;">夏普: ${sharpeRatio.toFixed(2)}</div>
                    </div>
                </div>
            </div>
        `;
    }).join('');
}

async function clearBacktestHistory() {
    if (!confirm('确定要清空所有回测历史记录吗？')) {
        return;
    }
    
    const { ok, data } = await apiRequest('/api/backtests', {
        method: 'DELETE'
    });
    
    if (ok) {
        showAlert(data.message || '回测历史已清空', 'success');
        loadBacktestHistory();
    } else {
        showAlert(data.error || '清空失败', 'danger');
    }
}

function getBacktestParams() {
    const symbolInput = $('backtestSymbol')?.value || '';
    // 输入框可能是 "CODE - NAME" 展示格式，回测接口只需要代码。
    const normalizedSymbol = extractSymbolCode(symbolInput);
    return {
        strategyId: currentStrategy?.id,
        symbol: normalizedSymbol,
        dataSource: getBacktestDataSource(),
        interval: $('backtestInterval')?.value || '1d',
        startDate: $('backtestStartDate')?.value || '',
        endDate: $('backtestEndDate')?.value || '',
        initialCapital: parseFloat($('backtestInitialCapital')?.value || 100000),
        commission: parseFloat($('backtestCommission')?.value || 0.001),
        slippage: 0.0005,
        ...getGridParams()
    };
}

// 收集网格参数（仅 GridStrategy 用到），留空的不传，后端按 ATR 自动推算
function getGridParams() {
    const p = {};
    const g = $('gridSizeInput')?.value;
    const l = $('lotSizeInput')?.value;
    const n = $('nGridsInput')?.value;
    const d = $('gridDepthInput')?.value;
    const p0 = $('gridP0Input')?.value;
    if (g) p.grid_size = parseFloat(g);
    if (l) p.lot_size = parseInt(l);
    if (n) p.n_grids = parseInt(n);
    if (d) p.grid_depth_pct = parseFloat(d);
    if (p0) p.p0 = parseFloat(p0);
    return p;
}

// 智能推荐：按最近价格波动推算 g/lot/n 并回填表单
async function recommendGridParams() {
    const symbolInput = $('backtestSymbol')?.value || '';
    const symbol = extractSymbolCode(symbolInput);
    const capital = parseFloat($('backtestInitialCapital')?.value || 100000);
    if (!symbol) {
        showAlert('请先填写投资标的', 'warning');
        return;
    }
    showAlert('正在根据最近价格波动推算网格参数...', 'info');
    try {
        const { ok, data } = await apiRequest('/api/data/grid/recommend', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                symbol,
                capital,
                data_source: getBacktestDataSource(),
                interval: $('backtestInterval')?.value || '1d',
                start_date: $('backtestStartDate')?.value || '',
                end_date: $('backtestEndDate')?.value || ''
            })
        });
        if (!ok) {
            showAlert(data.error || '推算失败', 'danger');
            return;
        }
        const p = data.params;
        $('gridSizeInput').value = p.grid_size;
        $('lotSizeInput').value = p.lot_size;
        $('nGridsInput').value = p.n_grids;
        showAlert(`推荐：g=${p.grid_size}，lot=${p.lot_size}，n=${p.n_grids}，` +
                  `资金耗尽线 ${p.lower_limit}（近期波动 ${(p.range_pct * 100).toFixed(1)}%）`, 'success');
    } catch (e) {
        showAlert('推算失败：' + e.message, 'danger');
    }
}

// 收益率最高推荐：扫 p0(末价±10%) 与 g(ATR倍数)，取最终资金(收益率)最高的组合
async function optimalGridParams() {
    const symbol1 = extractSymbolCode($('backtestSymbol')?.value || '');
    const symbol2 = extractSymbolCode($('backtestSymbol2')?.value || '');
    const capital = parseFloat($('backtestInitialCapital')?.value || 100000);

    // 收集标的：至少 1 个，最多 2 个
    const symbols = [];
    if (symbol1 && !symbols.includes(symbol1)) symbols.push(symbol1);
    if (symbol2 && symbol2 !== symbol1 && !symbols.includes(symbol2)) symbols.push(symbol2);
    if (symbols.length === 0) {
        showAlert('请先填写投资标的', 'warning');
        return;
    }

    const multi = symbols.length > 1;
    showAlert(`正在按收益率优先搜索最优网格参数（${multi ? '双标的，' : ''}扫描数百组合，稍候）...`, 'info');
    try {
        const body = {
            symbols,
            capital,
            data_source: getBacktestDataSource(),
            interval: $('backtestInterval')?.value || '1d',
            start_date: $('backtestStartDate')?.value || '',
            end_date: $('backtestEndDate')?.value || '',
            mode: getGridMode()
        };
        const { ok, data } = await apiRequest('/api/data/grid/optimal', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        if (!ok) {
            showAlert(data.error || '推算失败', 'danger');
            return;
        }

        // 双标的联合优化：一份共享资金池，展示联合最优配置
        if (data.mode === 'joint' && data.combined) {
            showJointOptimal(data.symbols || symbols, data.combined, capital);
            return;
        }

        const results = data.results || (data.params ? [{ symbol: data.symbol, params: data.params }] : []);
        // 把每个标的的推荐结果分别展示
        const summaries = [];
        for (const r of results) {
            const p = r.params || {};
            summaries.push(
                `【${r.symbol}】p0=${p.p0}，g=${p.grid_size}，lot=${p.lot_size}，n=${p.n_grids}，` +
                `预计收益率 ${p.return_pct}%（买${p.n_buys}/卖${p.n_sells}，扫描${p.swept_count}组合）`
            );
        }

        // 默认把第一个标的的参数填入表单；多标的时弹窗让用户选择
        if (results.length > 0) {
            const first = results[0].params || {};
            if (first.p0) $('gridP0Input').value = first.p0;
            $('gridSizeInput').value = first.grid_size;
            $('lotSizeInput').value = first.lot_size;
            $('nGridsInput').value = first.n_grids;
        }

        if (multi && results.length > 1) {
            showMultiOptimalPicker(results, summaries);
        } else {
            showAlert(summaries.join('\n'), 'success');
        }
    } catch (e) {
        showAlert('推算失败：' + e.message, 'danger');
    }
}

// 双标的联合最优推荐：弹窗展示共享资金池下总收益最高的联合配置，两标的参数分别填入表单
function showJointOptimal(symbols, c, capital) {
    const [symA, symB] = symbols;
    const ret = (c.return_pct || 0) >= 0 ? '+' : '';
    const modalDiv = document.createElement('div');
    modalDiv.className = 'modal fade';
    modalDiv.innerHTML = `
        <div class="modal-dialog modal-dialog-centered">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">双标的联合最优配置（共享资金池）</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body">
                    <div class="border rounded p-2 mb-2">
                        <div class="d-flex justify-content-between mb-1">
                            <b>联合总收益</b>
                            <span class="${(c.return_pct||0)>=0?'text-danger':'text-success'}">
                                ${ret}${c.return_pct}%（最终资金 ${formatCurrency(c.final_equity)}，扫描${c.swept_count}组合）
                            </span>
                        </div>
                        <div class="small text-muted">
                            成交 买${c.n_buys}/卖${c.n_sells}；一份总资金同时监控两标的，到达各自网格即交易，资金跨标的共用
                        </div>
                    </div>
                    <div class="border rounded p-2 mb-2" onclick="applyJointPick('A')">
                        <div class="d-flex justify-content-between">
                            <b>标的A ${symA || ''}</b>
                            <span class="text-primary" style="font-size:11px;">载入 →</span>
                        </div>
                        <div class="small text-muted mt-1">
                            p0=${c.p0_A}，g=${c.grid_size_A}，lot=${c.lot_size_A}，n=${c.n_grids}
                        </div>
                    </div>
                    <div class="border rounded p-2 mb-0" onclick="applyJointPick('B')">
                        <div class="d-flex justify-content-between">
                            <b>标的B ${symB || ''}</b>
                            <span class="text-primary" style="font-size:11px;">载入 →</span>
                        </div>
                        <div class="small text-muted mt-1">
                            p0=${c.p0_B}，g=${c.grid_size_B}，lot=${c.lot_size_B}，n=${c.n_grids}
                        </div>
                    </div>
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">关闭</button>
                </div>
            </div>
        </div>`;
    document.body.appendChild(modalDiv);
    const modal = new bootstrap.Modal(modalDiv);
    modal.show();
    modalDiv.addEventListener('hidden.bs.modal', () => document.body.removeChild(modalDiv));
    window._jointCombined = c;
}

// 联合最优弹窗里选择载入标的 A 或 B 的参数到表单
function applyJointPick(which) {
    const c = window._jointCombined || {};
    const p = which === 'A'
        ? { p0: c.p0_A, grid_size: c.grid_size_A, lot_size: c.lot_size_A }
        : { p0: c.p0_B, grid_size: c.grid_size_B, lot_size: c.lot_size_B };
    if (p.p0) $('gridP0Input').value = p.p0;
    $('gridSizeInput').value = p.grid_size;
    $('lotSizeInput').value = p.lot_size;
    $('nGridsInput').value = c.n_grids;
    const sym = which === 'A' ? '标的A' : '标的B';
    showAlert(`已载入 ${sym} 的联合最优参数，可直接点“运行回测”`, 'success');
    const modalDiv = document.querySelector('.modal.fade.show');
    if (modalDiv) {
        const bsModal = bootstrap.Modal.getInstance(modalDiv);
        if (bsModal) bsModal.hide();
    }
}

// 双标的最优推荐：弹窗列出两个标的的推荐，选择要填入表单的标的
function showMultiOptimalPicker(results, summaries) {
    const modalDiv = document.createElement('div');
    modalDiv.className = 'modal fade';
    modalDiv.innerHTML = `
        <div class="modal-dialog modal-dialog-centered">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">双标的最优推荐</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body">
                    <p class="small text-muted mb-3">请选择要载入回测表单的标的参数：</p>
                    ${results.map((r, i) => {
                        const p = r.params || {};
                        const ret = (p.return_pct || 0) >= 0 ? '+' : '';
                        return `<div class="border rounded p-2 mb-2 cursor-pointer" onclick="applyOptimalPick(${i})">
                            <div class="d-flex justify-content-between">
                                <b>${r.symbol}</b>
                                <span class="${(p.return_pct||0)>=0?'text-danger':'text-success'}">${ret}${p.return_pct}%</span>
                            </div>
                            <div class="small text-muted mt-1">
                                p0=${p.p0}，g=${p.grid_size}，lot=${p.lot_size}，n=${p.n_grids}，
                                买${p.n_buys}/卖${p.n_sells}
                            </div>
                        </div>`;
                    }).join('')}
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">关闭</button>
                </div>
            </div>
        </div>`;
    document.body.appendChild(modalDiv);
    const modal = new bootstrap.Modal(modalDiv);
    modal.show();
    modalDiv.addEventListener('hidden.bs.modal', () => document.body.removeChild(modalDiv));

    // 暂存结果，供点击选择时使用
    window._optimalResults = results;
}

// 双标的弹窗里选择某个标的，把其参数填入表单
function applyOptimalPick(idx) {
    const results = window._optimalResults || [];
    const p = (results[idx] && results[idx].params) || {};
    if (p.p0) $('gridP0Input').value = p.p0;
    $('gridSizeInput').value = p.grid_size;
    $('lotSizeInput').value = p.lot_size;
    $('nGridsInput').value = p.n_grids;
    const sym = results[idx] && results[idx].symbol;
    showAlert(`已载入 ${sym} 的最优参数，可直接点“运行回测”`, 'success');
    const modalDiv = document.querySelector('.modal.fade.show');
    if (modalDiv) {
        const bsModal = bootstrap.Modal.getInstance(modalDiv);
        if (bsModal) bsModal.hide();
    }
}

// 根据跳过原因分布生成明确的提示信息
function _buildSkipHint(reasons, total) {
    if (!total) return '无可行 ETF';
    const parts = [];
    if (reasons['no_data']) parts.push(`${reasons['no_data']} 个拉不到数据`);
    if (reasons['constraint']) parts.push(`${reasons['constraint']} 个无有效参数组合（区间过短/无成交）`);
    if (reasons['fetch']) parts.push(`${reasons['fetch']} 个拉数/计算失败`);
    const detail = parts.length ? parts.join('，') : `${total} 个均不可用`;
    return `无可行 ETF（${detail}）。建议：换更长日期区间、检查数据源，或换用其他标的/网格类型。`;
}

// T+0 ETF 收益排行：遍历候选 ETF，按收益率优先算法排序，点击某行载入标的与推荐参数
let _etfRankRunning = false;
// 一键生成排行报告：后台跑 6 组（到价/成交驱动 × 3/5/10 交易日），轮询进度，完成后跳报告页
let _reportGenerating = false;
async function generateRankReport() {
    if (_reportGenerating) {
        showAlert('排行报告正在生成中，请等待完成', 'warning');
        return;
    }
    _reportGenerating = true;
    const params = {
        capital: parseFloat($('backtestInitialCapital')?.value || 100000),
        data_source: getBacktestDataSource(),
        interval: $('backtestInterval')?.value || '5m',
        end_date: $('backtestEndDate')?.value || '',
    };
    showAlert('正在启动排行报告生成（6 组 × 42 个 ETF，约数分钟），完成后会自动打开报告页...', 'info');
    try {
        const { ok, data } = await apiRequest('/api/data/etf-rank-report/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(params),
        });
        if (!ok) {
            if (data.running) showAlert('已有报告任务在运行中，请稍后刷新报告页查看', 'warning');
            else showAlert('启动失败：' + (data.error || '未知错误'), 'danger');
            _reportGenerating = false;
            return;
        }
        // 轮询任务状态，完成（running=false）后跳报告页
        const t0 = Date.now();
        const poll = async () => {
            const { ok: sok, data: sdata } = await apiRequest('/api/data/etf-rank-report/status');
            if (!sok) { _reportGenerating = false; return; }
            const elapsed = ((Date.now() - t0) / 1000).toFixed(0);
            if (sdata.running) {
                showAlert(`排行报告生成中：${sdata.done}/${sdata.total} 组，已耗时 ${elapsed}s`, 'info');
                setTimeout(poll, 5000);
            } else {
                _reportGenerating = false;
                showAlert(`排行报告生成完成（${sdata.done}/${sdata.total} 组），正在打开报告页...`, 'success');
                setTimeout(() => { window.location.href = '/etf-rank-report'; }, 800);
            }
        };
        setTimeout(poll, 2000);
    } catch (e) {
        _reportGenerating = false;
        showAlert('启动失败：' + e.message, 'danger');
    }
}

async function rankGridETFs() {
    // 防止重复触发：流式计算进行中再次点击会重置 ranked 导致榜单忽增忽减
    if (_etfRankRunning) {
        showAlert('收益排行正在计算中，请等待当前计算完成', 'warning');
        return;
    }
    _etfRankRunning = true;
    const modalEl = $('etfRankModal');
    if (!modalEl) { _etfRankRunning = false; return; }
    const body = $('etfRankBody');
    const hint = $('etfRankHint');
    const footer = $('etfRankFooter');
    body.innerHTML = '<tr><td colspan="9" class="text-center text-muted">正在遍历候选 ETF 并计算最优收益，结果将实时增量显示...</td></tr>';
    hint.classList.remove('d-none');
    footer.classList.add('d-none');
    const modal = new bootstrap.Modal(modalEl);
    modal.show();

    const capital = parseFloat($('backtestInitialCapital')?.value || 100000);
    const ranked = [];
    let skippedCount = 0;
    const skipReasons = {};   // reason -> 数量，用于结束时区分"没数据"还是"约束不满足"

    // 渲染当前榜单（按收益率降序增量渲染）
    const renderRank = () => {
        if (ranked.length === 0) return;
        hint.classList.add('d-none');
        const sorted = [...ranked].sort((a, b) => (b.return_pct || -1e9) - (a.return_pct || -1e9));
        body.innerHTML = sorted.map((r, idx) => {
            const ret = r.return_pct >= 0 ? '+' : '';
            const retCls = r.return_pct >= 0 ? 'text-danger' : 'text-success';
            return `<tr style="cursor:pointer" onclick="applyEtfRank('${r.symbol}',${r.p0},${r.grid_size},${r.lot_size},${r.n_grids})">
                <td>${idx + 1}</td>
                <td><b>${r.symbol}</b></td>
                <td>${r.name || '-'}</td>
                <td style="text-right ${retCls}">${ret}${r.return_pct}%</td>
                <td style="text-right">${formatNum(r.p0)}</td>
                <td style="text-right">${formatNum(r.grid_size)}</td>
                <td style="text-right">${r.lot_size}</td>
                <td style="text-right">${r.n_buys || 0}/${r.n_sells || 0}</td>
                <td><span class="text-primary" style="font-size:11px;">载入 →</span></td>
            </tr>`;
        }).join('');
    };

    try {
        const resp = await fetch('/api/data/grid/rank/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                capital,
                data_source: getBacktestDataSource(),
                interval: $('backtestInterval')?.value || '1d',
                start_date: $('backtestStartDate')?.value || '',
                end_date: $('backtestEndDate')?.value || '',
                top: 15,
                mode: getGridMode()
            })
        });
        if (!resp.ok || !resp.body) {
            body.innerHTML = `<tr><td colspan="9" class="text-center text-danger">排行流式接口异常（${resp.status}）</td></tr>`;
            return;
        }

        // 逐行读取 SSE 流，增量解析并渲染
        const reader = resp.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buf = '';
        while (true) {
            const { value, done: streamDone } = await reader.read();
            if (streamDone) break;
            buf += decoder.decode(value, { stream: true });
            // SSE 事件以空行分隔，逐段解析 data: 行
            const parts = buf.split('\n\n');
            buf = parts.pop();
            for (const part of parts) {
                const line = part.split('\n').find(l => l.startsWith('data:'));
                if (!line) continue;
                let evt;
                try { evt = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
                if (evt.type === 'item' && evt.status === 'ranked') {
                    ranked.push(evt.data);
                    renderRank();
                    hint.textContent = `已算出 ${ranked.length} 个，已跳过 ${skippedCount} 个，其余仍在并行计算...`;
                } else if (evt.type === 'item' && evt.status === 'skipped') {
                    skippedCount++;
                    const r = evt.reason || 'fetch';
                    skipReasons[r] = (skipReasons[r] || 0) + 1;
                } else if (evt.type === 'done') {
                    hint.classList.add('d-none');
                    renderRank();
                    if (ranked.length === 0) {
                        body.innerHTML = '<tr><td colspan="9" class="text-center text-muted">' + _buildSkipHint(skipReasons, skippedCount) + '</td></tr>';
                    }
                    footer.classList.remove('d-none');
                    footer.textContent = `资金 ${formatCurrency(capital)}，有效 ETF ${evt.total || ranked.length} 个，跳过 ${(evt.skipped || []).length} 个。点击行可载入该标的及推荐参数。`;
                } else if (evt.type === 'error') {
                    body.innerHTML = `<tr><td colspan="9" class="text-center text-danger">排行失败：${evt.message || '未知错误'}</td></tr>`;
                }
            }
        }
        // 流结束：若始终没有结果，提示空状态
        if (ranked.length === 0 && footer.classList.contains('d-none')) {
            body.innerHTML = '<tr><td colspan="9" class="text-center text-muted">计算结束，但无可行 ETF 结果</td></tr>';
        }
    } catch (e) {
        body.innerHTML = `<tr><td colspan="9" class="text-center text-danger">排行失败：${e.message}</td></tr>`;
    } finally {
        // 无论成功、失败或流中断，都释放运行锁，允许下次重新发起排行
        _etfRankRunning = false;
    }
}

// 点击排行行：把标的和推荐参数填入回测表单
function applyEtfRank(symbol, p0, gridSize, lotSize, nGrids) {
    if ($('backtestSymbol')) $('backtestSymbol').value = symbol;
    if (p0 !== null && p0 !== undefined && p0 !== '') $('gridP0Input').value = p0;
    if (gridSize !== null && gridSize !== undefined) $('gridSizeInput').value = gridSize;
    if (lotSize !== null && lotSize !== undefined) $('lotSizeInput').value = lotSize;
    if (nGrids !== null && nGrids !== undefined) $('nGridsInput').value = nGrids;
    showAlert(`已载入 ${symbol} 的推荐参数，可直接点“运行回测”`, 'success');
    const modalEl = $('etfRankModal');
    if (modalEl) {
        const bsModal = bootstrap.Modal.getInstance(modalEl);
        if (bsModal) bsModal.hide();
    }
}

async function syncMarketData(symbol, startDate, endDate, dataSource = 'yfinance', silent = false, interval = '1d') {
    // 传了数据源时走后端强制刷新，确保按当前选中源拉取最新数据。
    const shouldForceRefresh = !!dataSource;

    // 首先检查本地文件是否存在，以及日期范围是否已包含所需数据
    if (!shouldForceRefresh) {
        const { ok, data } = await apiRequest(`/api/data/symbols/${symbol}/files?interval=${encodeURIComponent(interval)}`, {
            method: 'GET'
        });
        
        // 如果文件存在，检查日期范围
        if (ok && data && data.filename) {
            // 获取文件详细信息，检查日期范围
            const fileInfo = await apiRequest(`/api/data/files/${data.filename}`);
            if (fileInfo.ok && fileInfo.data.start_date && fileInfo.data.end_date) {
                const fileStartDate = new Date(fileInfo.data.start_date);
                const fileEndDate = new Date(fileInfo.data.end_date);
                const requiredStartDate = new Date(startDate);
                const requiredEndDate = new Date(endDate);
                
                // 检查文件的日期范围是否包含所需的日期范围
                if (fileStartDate <= requiredStartDate && fileEndDate >= requiredEndDate) {
                    // 日期范围已存在，无需重新下载
                    if (!silent) {
                        showAlert(`${symbol} 数据已存在，无需下载`, 'info');
                    }
                    return data.filename;
                }
            }
        }
    }
    
    // 文件不存在或日期范围不完整，需要全量重新下载
    const fetchResult = await apiRequest(`/api/data/symbols/${symbol}/files`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            start_date: startDate,
            end_date: endDate,
            data_source: dataSource,
            force_refresh: shouldForceRefresh,
            interval: interval
        })
    });
    
    if (!fetchResult.ok) {
        if (!silent) showAlert(fetchResult.data?.error || '获取数据失败', 'danger');
        return null;
    }
    
    if (!silent) {
        const statusMsg = fetchResult.data.status === 'exists' ? '数据已存在' : '全量数据下载完成';
        showAlert(`${symbol} ${statusMsg}`, 'success');
        loadDataFiles();
    }
    
    return fetchResult.data.filename || fetchResult.data.id;
}

async function runBacktest() {
    if (!currentStrategy) {
        showAlert('请先选择策略', 'warning');
        return;
    }
    
    const params = getBacktestParams();
    if (!params.symbol || !params.startDate || !params.endDate) {
        showAlert('请填写必填字段（策略、投资标的、日期区间）', 'warning');
        return;
    }
    
    const filename = await syncMarketData(params.symbol, params.startDate, params.endDate, params.dataSource, false, params.interval);
    if (!filename) return;

    const result = await apiRequest('/api/backtests', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            strategy_id: params.strategyId,
            symbol: params.symbol,
            data_file: filename,
            data_source: params.dataSource,
            interval: params.interval,
            start_date: params.startDate,
            end_date: params.endDate,
            initial_capital: params.initialCapital,
            commission: params.commission,
            slippage: params.slippage,
            mode: getGridMode(),
            ...getGridParams()
        })
    });
    
    if (!result.ok) {
        showAlert(result.data.error || '回测失败', 'danger');
        return;
    }
    
    showAlert('回测运行成功', 'success');
    
    try {
        const { portfolioValues, dates, rawDates } = parseValuesDf(result.data.values_df);
        const resultsWithParams = {
            metrics: result.data.metrics || {},
            portfolio_values: portfolioValues,
            dates,
            rawDates: rawDates || dates,
            trades: result.data.trades_df || [],
            initial_capital: params.initialCapital,
            start_date: params.startDate,
            end_date: params.endDate,
            symbol: params.symbol,
            data_source: params.dataSource,
            interval: params.interval,
            is_grid: result.data.is_grid,
            grid_metrics: result.data.grid_metrics,
            grid_params: result.data.grid_params
        };
        showBacktestResult(resultsWithParams);
        // 保存本次回测结果，返回时可完整还原指标卡片与图表
        try { localStorage.setItem('lastBacktestResult', JSON.stringify(resultsWithParams)); } catch (e) {}
        if (result.data.is_grid) {
            const gm = result.data.grid_metrics || {};
            const gp = result.data.grid_params || {};
            showAlert(
                `网格回测：起始 ${formatCurrency(gm.initial_capital)} → 结束 ${formatCurrency(gm.final_equity)}，` +
                `成交 ${gm.n_trades} 笔（买${gm.n_buys}/卖${gm.n_sells}），资金耗尽失败 ${gm.n_lost_fills} 次；` +
                `g=${gp.grid_size}，lot=${gp.lot_size}，n=${gp.n_grids}，资金耗尽线 ${gp.lower_limit}`,
                'info'
            );
            // 保存 result_id 并显示“查看分时明细”入口
            currentGridResultId = result.data.result_id;
            const link = $('gridResultLink');
            if (link) link.classList.remove('d-none');
        }
        loadBacktestHistory();
    } catch (error) {
        console.error('Error displaying results:', error);
        showAlert('数据解析失败，请查看调试信息', 'warning');
    }
}

// 跳转到网格分时明细页
function openGridResult() {
    if (!currentGridResultId) {
        showAlert('暂无网格回测结果，请先运行网格回测', 'warning');
        return;
    }
    // 保存当前回测参数，返回时可完整还原
    saveBacktestState();
    window.location.href = `/grid/results/${encodeURIComponent(currentGridResultId)}`;
}

// 保存回测页当前状态到 localStorage
function saveBacktestState() {
    try {
        // 取当前选中的 strategyId：主下拉框或网格下拉框（互斥，只会有一个有值）
        const activeStrategyId = $('backtestStrategySelect')?.value || $('gridStrategySelect')?.value || '';
        const state = {
            strategyId: activeStrategyId,
            symbol: $('backtestSymbol')?.value || '',
            dataSource: $('backtestDataSource')?.value || '',
            interval: $('backtestInterval')?.value || '1d',
            startDate: $('backtestStartDate')?.value || '',
            endDate: $('backtestEndDate')?.value || '',
            initialCapital: $('backtestInitialCapital')?.value || '',
            commission: $('backtestCommission')?.value || '',
            grid_p0: $('gridP0Input')?.value || '',
            grid_size: $('gridSizeInput')?.value || '',
            lot_size: $('lotSizeInput')?.value || '',
            n_grids: $('nGridsInput')?.value || '',
            grid_depth_pct: $('gridDepthInput')?.value || '',
            gridResultId: currentGridResultId,
            gridMode: getGridMode()
        };
        localStorage.setItem('backtestState', JSON.stringify(state));
    } catch (e) { console.error('保存回测状态失败', e); }
}

// 从 localStorage 恢复回测页状态（在策略列表加载后调用）
function restoreBacktestState() {
    try {
        const raw = localStorage.getItem('backtestState');
        if (!raw) return;
        const s = JSON.parse(raw);
        if (!s || !s.strategyId) return;

        // 恢复策略选择并触发加载（含网格面板显隐）；网格策略在 gridStrategySelect，其余在主下拉框
        const gridSel = $('gridStrategySelect');
        const mainSel = $('backtestStrategySelect');
        const targetSel = (gridSel && [...gridSel.options].some(o => o.value === s.strategyId))
            ? gridSel : mainSel;
        if (targetSel && [...targetSel.options].some(o => o.value === s.strategyId)) {
            targetSel.value = s.strategyId;
            if (targetSel === gridSel) handleGridStrategySelectChange();
            else handleStrategySelectChange();
        }
        // 恢复后同步"网格类型"下拉框，保证与当前策略一致
        syncGridModeSelect();
        // 恢复表单字段
        const set = (id, v) => { const el = $(id); if (el && v) el.value = v; };
        set('backtestSymbol', s.symbol);
        set('backtestDataSource', s.dataSource);
        set('backtestInterval', s.interval);
        set('backtestStartDate', s.startDate);
        set('backtestEndDate', s.endDate);
        set('backtestInitialCapital', s.initialCapital);
        set('backtestCommission', s.commission);
        set('gridP0Input', s.grid_p0);
        set('gridSizeInput', s.grid_size);
        set('lotSizeInput', s.lot_size);
        set('nGridsInput', s.n_grids);
        set('gridDepthInput', s.grid_depth_pct);
        // 恢复“查看分时明细”入口
        if (s.gridResultId) {
            currentGridResultId = s.gridResultId;
            const link = $('gridResultLink');
            if (link) link.classList.remove('d-none');
        }
        // 重放上次的回测结果：还原右边指标卡片与图表
        replayLastResult();
    } catch (e) { console.error('恢复回测状态失败', e); }
}

// 从 localStorage 重放上次回测结果（指标卡片 + 图表）
function replayLastResult() {
    try {
        const raw = localStorage.getItem('lastBacktestResult');
        if (!raw) return;
        const r = JSON.parse(raw);
        if (!r || !r.metrics) return;
        // 图表绘制依赖 benchmark 数据，异步重绘
        setTimeout(() => showBacktestResult(r), 200);
    } catch (e) { console.error('重放回测结果失败', e); }
}

function showBacktestResult(results) {
    const m = results.metrics || {};
    // 起始资金优先用用户传入的 initial_capital。
    // 注意：网格策略的 metrics.start_capital 是权益曲线首根 bar 的净值（已扣首笔买入成本），
    // 并非真实初始资金，用它会让总盈亏虚高，故仅作兜底。
    const initialCapital = results.initial_capital || m.start_capital ||
        parseFloat($('backtestInitialCapital')?.value || 100000);
    const endingCapital = m.end_capital || initialCapital;
    const growth = endingCapital - initialCapital;
    const growthPercent = initialCapital > 0 ? (growth / initialCapital * 100) : 0;
    
    // 配置化指标映射
    const indicatorConfig = [
        { id: 'resultTotalTradingDays', val: m.total_trading_days || 0 },
        { id: 'resultProfitableDays', val: m.profitable_days || 0, cls: 'text-danger' },
        { id: 'resultLossDays', val: m.losing_days || 0, cls: 'text-success' },
        { id: 'resultInitialCapital', val: formatCurrency(initialCapital) },
        { id: 'resultEndingCapital', val: formatCurrency(endingCapital) },
        { id: 'resultCapitalGrowth', val: `${growthPercent >= 0 ? '+' : ''}${growthPercent.toFixed(2)}%`, cls: growth >= 0 ? 'text-danger' : 'text-success' },
        { id: 'resultTotalReturn', val: `${((m.total_return || 0) * 100).toFixed(2)}%`, cls: (m.total_return || 0) >= 0 ? 'text-danger' : 'text-success' },
        { id: 'resultAnnualizedReturn', val: `${((m.annualized_return || 0) * 100).toFixed(2)}%`, cls: (m.annualized_return || 0) >= 0 ? 'text-danger' : 'text-success' },
        { id: 'resultDailyAvgReturn', val: `${((m.avg_daily_return || 0) * 100).toFixed(2)}%`, cls: (m.avg_daily_return || 0) >= 0 ? 'text-danger' : 'text-success' },
        { id: 'resultMaxDrawdown', val: `${((m.max_drawdown || 0) * 100).toFixed(2)}%` },
        { id: 'resultStdDev', val: `${((m.return_std || 0) * 100).toFixed(2)}%` },
        { id: 'resultVolatility', val: `${((m.volatility || 0) * 100).toFixed(2)}%` },
        { id: 'resultSharpeRatio', val: (m.sharpe_ratio || 0).toFixed(2) },
        { id: 'resultReturnDrawdownRatio', val: (m.return_drawdown_ratio || 0).toFixed(2) },
        { id: 'resultWinRate', val: `${((m.win_rate || 0) * 100).toFixed(2)}%` },
        { id: 'resultProfitLossRatio', val: m.profit_loss_ratio === Infinity ? 'inf' : (m.profit_loss_ratio || 0).toFixed(2) },
        { id: 'resultAvgProfit', val: formatCurrency(m.avg_win || 0), cls: 'text-danger' },
        { id: 'resultAvgLoss', val: formatCurrency(Math.abs(m.avg_loss || 0)), cls: 'text-success' },
        { id: 'resultTotalPnL', val: formatCurrency(growth), cls: growth >= 0 ? 'text-danger' : 'text-success' },
        { id: 'resultTotalCommission', val: formatCurrency(m.total_commission || 0) },
        { id: 'resultTotalTurnover', val: formatCurrency(m.total_turnover || 0) },
        { id: 'resultTotalTrades', val: m.total_trade_count || 0 },
        { id: 'resultDailyAvgPnL', val: formatCurrency(m.avg_daily_pnl || 0), cls: (m.avg_daily_pnl || 0) >= 0 ? 'text-danger' : 'text-success' },
        { id: 'resultDailyAvgCommission', val: formatCurrency(m.avg_daily_commission || 0) },
        { id: 'resultDailyAvgTurnover', val: formatCurrency(m.avg_daily_turnover || 0) },
        { id: 'resultDailyAvgTrades', val: (m.avg_daily_trade_count || 0).toFixed(2) }
    ];
    
    indicatorConfig.forEach(item => setElementText(item.id, item.val, item.cls));
    
    setTimeout(() => {
        if (results.portfolio_values?.length > 0) {
            drawBacktestCharts(results);
        }
    }, 100);
}

function setElementText(id, text, className = '') {
    const element = $(id);
    if (element) {
        element.textContent = text;
        if (className) element.className = className;
    }
}

function formatCurrency(value) {
    if (value === null || value === undefined || isNaN(value)) return '-';
    return value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function formatNum(value, digits = 4) {
    if (value === null || value === undefined || isNaN(value)) return '-';
    return Number(value).toFixed(digits);
}

let charts = { priceTrend: null, equity: null, drawdown: null, dailyReturn: null, pnlDist: null };

async function getBenchmarkNormalizedData(symbol, rawDates, dataSource = 'yfinance', interval = '1d') {
    if (!rawDates || rawDates.length === 0) return null;

    const startDate = rawDates[0];
    const endDate = rawDates[rawDates.length - 1];

    try {
        // 1. 直接复用同步逻辑 (开启静默模式)，确保本地有基准数据
        const filename = await syncMarketData(symbol, startDate, endDate, dataSource, true, interval);
        if (!filename) return null;
        
        // 2. 获取完整数据内容
        const { ok, data } = await apiRequest(`/api/data/files/${filename}?full=true`);
        if (!ok || !data.data || data.data.length === 0) return null;
        
        // 3. 将基准数据转为 Map 以便快速对齐日期
        const priceMap = new Map();
        data.data.forEach(row => {
            const dateVal = row['Date'];
            // 优先使用 Close，否则使用 Price，最后使用第二列
            const priceVal = parseFloat(row['Close'] || row['Price'] || row[Object.keys(row)[1]]);
            
            if (dateVal && !isNaN(priceVal)) {
                const cleanDate = formatDateToYYYYMMDD(dateVal);
                priceMap.set(cleanDate, priceVal);
            }
        });
        
        // 4. 按照回测的日期序列提取基准价格并归一化
        let firstPrice = null;
        const normalizedBenchmark = rawDates.map(date => {
            const cleanTargetDate = formatDateToYYYYMMDD(date);
            const price = priceMap.get(cleanTargetDate);
            
            if (price !== undefined && price !== null) {
                if (firstPrice === null) firstPrice = price;
                return price / firstPrice;
            }
            return null; 
        });
        
        // 5. 线性填充缺失值：确保曲线连续
        for (let i = 0; i < normalizedBenchmark.length; i++) {
            if (normalizedBenchmark[i] === null && i > 0) {
                normalizedBenchmark[i] = normalizedBenchmark[i-1];
            }
        }
        // 反向填充第一天可能缺失的情况
        if (normalizedBenchmark[0] === null) {
            const firstValid = normalizedBenchmark.find(v => v !== null);
            if (firstValid) {
                for (let i = 0; i < normalizedBenchmark.length && normalizedBenchmark[i] === null; i++) {
                    normalizedBenchmark[i] = firstValid;
                }
            }
        }
        
        return normalizedBenchmark;
    } catch (e) {
        console.error("Fetch benchmark failed:", e);
        return null;
    }
}

// 辅助函数：标准化日期数据（优化）
function normalizeBacktestDates(results, portfolioValues) {
    // 如果已有 rawDates，直接使用
    if (results.rawDates?.length > 0) {
        const dates = results.dates?.some(d => d?.match(/^\d{2}\/\d{1,2}$/)) 
            ? results.dates 
            : generateMonthLabels(results.rawDates);
        return { rawDates: results.rawDates, dates };
    }
    
    // 如果有 dates 且是月份格式
    if (results.dates?.length > 0 && results.dates[0]?.includes('/')) {
        const rawDates = generateDateSequence(results.start_date, portfolioValues.length);
        return { rawDates, dates: results.dates };
    }
    
    // 其他情况
    const rawDates = results.dates?.length > 0 && !results.dates[0]?.includes('/')
        ? (results.start_date ? generateDateSequence(results.start_date, portfolioValues.length) : results.dates)
        : generateDateSequence(results.start_date, portfolioValues.length);
    
    const dates = results.dates?.length > 0 ? results.dates : generateMonthLabels(rawDates);
    return { rawDates, dates };
}

async function drawBacktestCharts(results) {
    if (!results.portfolio_values?.length) return;
    
    const portfolioValues = results.portfolio_values;
    const { rawDates, dates } = normalizeBacktestDates(results, portfolioValues);
    
    const initialCapital = results.initial_capital || portfolioValues[0] || 100000;
    const dataSource = results.data_source || $('backtestDataSource')?.value || 'yfinance';
    const dailyReturnRawDates = rawDates.slice(1);
    const dailyReturnDates = generateMonthLabels(dailyReturnRawDates);
    
    // 获取 000001.SS 作为 Benchmark
    const benchmarkData = await getBenchmarkNormalizedData('000001.SS', rawDates, dataSource, results.interval || '1d');

    // 获取投资标的本身的归一化价格 (Underlying Asset)
    let underlyingData = null;
    if (results.symbol && results.symbol.toUpperCase() !== '000001.SS') {
        underlyingData = await getBenchmarkNormalizedData(results.symbol, rawDates, dataSource, results.interval || '1d');
    }
    
    drawPriceTrendChart(dates, rawDates, benchmarkData, underlyingData, results.symbol);
    drawEquityChart(dates, portfolioValues, initialCapital, rawDates);
    drawDrawdownChart(dates, portfolioValues, rawDates);
    drawDailyReturnChart(dailyReturnDates, portfolioValues, dailyReturnRawDates);
    drawPnlDistChart(portfolioValues);
}

function calculateDailyReturns(portfolioValues) {
    const returns = [];
    for (let i = 1; i < portfolioValues.length; i++) {
        returns.push((portfolioValues[i] - portfolioValues[i-1]) / portfolioValues[i-1] * 100);
    }
    return returns;
}

function getChartTooltipCallbacks(originalDates) {
    return {
        title: function(context) {
            const index = context[0].dataIndex;
            const dateStr = originalDates?.[index] || context[0].label;
            return dateStr ? (formatDateToYYYYMMDD(dateStr) || dateStr) : '';
        },
        label: function(ctx) {
            const label = ctx.dataset.label || '';
            const value = ctx.parsed.y;
            const format = label.includes('收益率') || label.includes('回撤') ? 2 : 4;
            return `${label}: ${value.toFixed(format)}%`;
        }
    };
}

function updateHeaderLegend(elementId, datasets) {
    const container = $(elementId);
    if (!container) return;
    
    container.innerHTML = datasets.map(ds => {
        const color = ds.borderColor;
        const lastValue = ds.data && ds.data.length > 0 ? ds.data[ds.data.length - 1] : null;
        const displayValue = lastValue !== null ? ` <span class="fw-bold ms-1">${lastValue.toFixed(4)}</span>` : '';
        return `<span class="d-flex align-items-center"><i class="fas fa-minus me-1" style="color: ${color}; width: 12px;"></i>${ds.label}${displayValue}</span>`;
    }).join('');
}

function drawPriceTrendChart(dates, rawDates = null, benchmarkData = null, underlyingData = null, symbol = '') {
    const canvas = $('priceTrendChart');
    if (!canvas) return;
    
    if (charts.priceTrend) charts.priceTrend.destroy();
    
    const baseOptions = getChartBaseOptions();
    const originalDates = rawDates || dates;
    
    const datasets = [];

    // 如果投资标的不是上证指数，增加标的自身的价格线
    if (underlyingData) {
        datasets.push({
            label: `标的 (${symbol})`,
            data: underlyingData,
            borderColor: 'rgba(255, 193, 7, 0.7)', // 降低饱和度的琥珀色
            borderWidth: 1.5,
            pointRadius: 0,
            pointHoverRadius: 4,
            tension: 0.1,
            fill: false,
            spanGaps: true
        });
    }

    // 增加基准线 (上证指数)
    datasets.push({
        label: benchmarkData ? '基准 (000001.SS)' : '基准',
        data: benchmarkData || dates.map(() => 1),
        borderColor: 'rgba(108, 117, 125, 0.5)', // 降低饱和度的灰色
        borderWidth: 1.5,
        pointRadius: 0,
        pointHoverRadius: 4,
        tension: 0,
        fill: false,
        spanGaps: true
    });
    
    // 更新标题栏 Legend
    updateHeaderLegend('priceTrendLegend', datasets);

    charts.priceTrend = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
            labels: dates,
            datasets: datasets
        },
        options: {
            ...baseOptions,
            plugins: {
                ...baseOptions.plugins,
                legend: {
                    display: false // 隐藏内置 Legend
                },
                tooltip: {
                    ...baseOptions.plugins.tooltip,
                    displayColors: true,
                    callbacks: getChartTooltipCallbacks(originalDates)
                }
            },
            scales: {
                y: getStandardYAxisConfig(v => v.toFixed(3), false),
                x: getStandardXAxisConfig()
            }
        }
    });
}

function drawEquityChart(dates, portfolioValues, initialCapital, rawDates = null) {
    const canvas = $('equityChart');
    if (!canvas) return;
    
    if (charts.equity) charts.equity.destroy();
    
    const normalizedValues = portfolioValues.map(v => v / initialCapital);
    const baseOptions = getChartBaseOptions();
    const originalDates = rawDates || dates;
    
    const datasets = [{
        label: '策略净值',
        data: normalizedValues,
        borderColor: '#dc3545',
        backgroundColor: 'rgba(220, 53, 69, 0.1)',
        borderWidth: 2,
        pointRadius: 0,
        pointHoverRadius: 4,
        tension: 0.1,
        fill: false
    }];

    // 更新标题栏 Legend
    updateHeaderLegend('equityLegend', datasets);

    charts.equity = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
            labels: dates,
            datasets: datasets
        },
        options: {
            ...baseOptions,
            plugins: {
                ...baseOptions.plugins,
                legend: {
                    display: false // 隐藏内置 Legend
                },
                tooltip: {
                    ...baseOptions.plugins.tooltip,
                    displayColors: true,
                    callbacks: getChartTooltipCallbacks(originalDates)
                }
            },
            scales: {
                y: getStandardYAxisConfig(v => v.toFixed(3), false),
                x: getStandardXAxisConfig()
            }
        }
    });
}

function drawDrawdownChart(dates, portfolioValues, rawDates = null) {
    const canvas = $('drawdownChart');
    if (!canvas) return;
    
    if (charts.drawdown) charts.drawdown.destroy();
    
    let maxPeak = portfolioValues[0];
    const drawdowns = portfolioValues.map(value => {
        if (value > maxPeak) maxPeak = value;
        return (value - maxPeak) / maxPeak * 100;
    });
    
    const baseOptions = getChartBaseOptions();
    const originalDates = rawDates || dates;
    
    charts.drawdown = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
            labels: dates,
            datasets: [{
                label: '回撤',
                data: drawdowns,
                borderColor: '#28a745',
                backgroundColor: 'rgba(40, 167, 69, 0.3)',
                borderWidth: 2,
                pointRadius: 0,
                pointHoverRadius: 4,
                fill: true,
                tension: 0.1
            }]
        },
        options: {
            ...baseOptions,
            plugins: {
                ...baseOptions.plugins,
                legend: { display: false },
                tooltip: {
                    ...baseOptions.plugins.tooltip,
                    callbacks: getChartTooltipCallbacks(originalDates)
                }
            },
            scales: {
                y: getStandardYAxisConfig(v => `${v.toFixed(2)}%`, false),
                x: getStandardXAxisConfig()
            }
        }
    });
}

function drawDailyReturnChart(dates, portfolioValues, rawDates = null) {
    const canvas = $('dailyReturnChart');
    if (!canvas) return;
    
    if (charts.dailyReturn) charts.dailyReturn.destroy();
    
    const dailyReturns = calculateDailyReturns(portfolioValues);
    const colors = dailyReturns.map(r => r >= 0 ? '#dc3545' : '#28a745');
    const baseOptions = getChartBaseOptions();
    const originalDates = rawDates || dates;
    
    charts.dailyReturn = new Chart(canvas.getContext('2d'), {
        type: 'bar',
        data: {
            labels: dates,
            datasets: [{
                label: '收益率',
                data: dailyReturns,
                backgroundColor: colors,
                borderColor: colors,
                borderWidth: 1.5,
                borderRadius: 2
            }]
        },
        options: {
            ...baseOptions,
            plugins: {
                ...baseOptions.plugins,
                legend: { display: false },
                tooltip: {
                    ...baseOptions.plugins.tooltip,
                    callbacks: getChartTooltipCallbacks(originalDates)
                }
            },
            scales: {
                y: getStandardYAxisConfig(v => `${v.toFixed(2)}%`, true),
                x: getStandardXAxisConfig()
            }
        }
    });
}

function drawPnlDistChart(portfolioValues) {
    const canvas = $('pnlDistChart');
    if (!canvas) return;
    
    if (charts.pnlDist) charts.pnlDist.destroy();
    
    let dailyReturns = calculateDailyReturns(portfolioValues);
    // 过滤掉日收益率为 0 的样本（空仓或无波动日），使分布图更聚焦于实际盈亏分布
    dailyReturns = dailyReturns.filter(r => r !== 0);
    
    if (dailyReturns.length === 0) return;
    
    const bins = 50;
    const min = Math.min(...dailyReturns);
    const max = Math.max(...dailyReturns);
    const binSize = (max - min) / bins;
    const frequency = new Array(bins).fill(0);
    
    dailyReturns.forEach(r => {
        const binIndex = Math.min(Math.floor((r - min) / binSize), bins - 1);
        frequency[binIndex]++;
    });
    
    const binLabels = Array.from({ length: bins }, (_, i) => (min + i * binSize).toFixed(2));
    const baseOptions = getChartBaseOptions();
    
    charts.pnlDist = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
            labels: binLabels,
            datasets: [{
                label: '频数',
                data: frequency,
                borderColor: '#007bff',
                backgroundColor: 'rgba(0, 123, 255, 0.3)',
                borderWidth: 2,
                fill: true,
                tension: 0.4,
                pointRadius: 0,
                pointHoverRadius: 4
            }]
        },
        plugins: [{
            id: 'zeroLine',
            beforeDraw: (chart) => {
                const {ctx, chartArea: {top, bottom, left, right}} = chart;
                if (min <= 0 && max >= 0) {
                    const ratio = (0 - min) / (max - min);
                    const zeroX = left + ratio * (right - left);
                    ctx.save();
                    ctx.beginPath();
                    ctx.lineWidth = 1.5;
                    ctx.strokeStyle = 'rgba(220, 53, 69, 0.6)';
                    ctx.setLineDash([4, 4]);
                    ctx.moveTo(zeroX, top);
                    ctx.lineTo(zeroX, bottom);
                    ctx.stroke();
                    ctx.restore();
                }
            }
        }],
        options: {
            ...baseOptions,
            plugins: {
                ...baseOptions.plugins,
                legend: { display: false },
                tooltip: {
                    ...baseOptions.plugins.tooltip,
                    callbacks: { label: ctx => `频数: ${ctx.parsed.y}` }
                }
            },
            scales: {
                ...baseOptions.scales,
                y: {
                    ...baseOptions.scales.y,
                    beginAtZero: true,
                    title: { display: false },
                    ticks: { font: { size: 12 }, stepSize: 1 }
                },
                x: {
                    ...baseOptions.scales.x,
                    title: { display: false },
                    ticks: { font: { size: 11 }, maxRotation: 0, minRotation: 0 }
                }
            }
        }
    });
}

async function viewBacktestResult(resultId) {
    const { ok, data } = await apiRequest(`/api/backtests/${resultId}`);
    
    if (!ok || !data.result) {
        showAlert(data.error || '加载回测结果失败', 'danger');
        return;
    }
    
    const resultData = data.result;
    const results = resultData.result || resultData.results || {};
    const { portfolioValues, dates, rawDates } = parseValuesDf(results.values_df);
    
    const resultsWithParams = {
        metrics: results.metrics || {},
        portfolio_values: portfolioValues,
        dates,
        rawDates: rawDates || dates, // 保存原始日期数组
        trades: results.trades_df || [],
        initial_capital: resultData.initial_capital || 100000,
        start_date: resultData.start_date || '',
        end_date: resultData.end_date || '',
        symbol: resultData.symbol || '',
        data_source: resultData.data_source || ''
    };
    
    showBacktestResult(resultsWithParams);
}

async function previewData(filename) {
    const { ok, data } = await apiRequest(`/api/data/files/${encodeURIComponent(filename)}`);
    
    if (!ok) {
        showAlert(data.error || '预览数据失败', 'danger');
        return;
    }
    
    const modalDiv = document.createElement('div');
    modalDiv.className = 'modal fade';
    
    // 生成表格行
    let tableRows = '';
    const columns = data.columns || [];
    const records = data.data || [];
    
    if (records.length > 0) {
        records.forEach((row, index) => {
            // 如果有截断，在第 50 条后插入一个分割行
            if (data.is_truncated && index === 50) {
                tableRows += `
                    <tr class="table-light">
                        <td colspan="${columns.length}" class="text-center text-muted" style="padding: 10px; background: #f8f9fa;">
                            <i class="fas fa-ellipsis-h me-2"></i> 中间省略了 ${data.total_rows - 100} 条数据 <i class="fas fa-ellipsis-h ms-2"></i>
                        </td>
                    </tr>
                `;
            }
            
            tableRows += `<tr>${columns.map(col => `<td>${row[col] !== null && row[col] !== undefined ? row[col] : '-'}</td>`).join('')}</tr>`;
        });
    } else {
        tableRows = '<tr><td colspan="100%" class="text-center text-muted">暂无数据</td></tr>';
    }

    modalDiv.innerHTML = `
        <div class="modal-dialog modal-xl">
            <div class="modal-content">
                <div class="modal-header">
                    <div>
                        <h5 class="modal-title" style="font-size: 14px;">数据预览 - ${filename}</h5>
                        <div class="mt-1">
                            <span class="badge bg-primary me-2">数据区间: ${data.start_date} 至 ${data.end_date}</span>
                            <span class="badge bg-secondary">共 ${data.total_rows} 行</span>
                        </div>
                    </div>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body" style="max-height: 70vh; overflow-y: auto; padding-top: 0;">
                    <div class="table-responsive">
                        <table class="table table-sm table-striped table-hover" style="font-size: 12px;">
                            <thead class="table-light" style="position: sticky; top: 0; z-index: 1;">
                                <tr>${columns.map(col => `<th style="font-size: 11px; font-weight: 500;">${col}</th>`).join('')}</tr>
                            </thead>
                            <tbody>
                                ${tableRows}
                            </tbody>
                        </table>
                    </div>
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn btn-sm btn-secondary" data-bs-dismiss="modal">关闭</button>
                </div>
            </div>
        </div>
    `;
    
    document.body.appendChild(modalDiv);
    const modal = new bootstrap.Modal(modalDiv);
    modal.show();
    
    modalDiv.addEventListener('hidden.bs.modal', () => document.body.removeChild(modalDiv));
}

// =========================
// 数据管理辅助函数
// =========================

async function uploadDataFile(input) {
    if (!input.files || input.files.length === 0) return;
    
    const file = input.files[0];
    const formData = new FormData();
    formData.append('file', file);
    
    showAlert('正在上传文件...', 'info');
    
    const { ok, data } = await apiRequest('/api/data/files', {
        method: 'POST',
        body: formData
    });
    
    if (ok) {
        showAlert('文件上传成功', 'success');
        loadDataFiles();
    } else {
        showAlert(data.error || '上传失败', 'danger');
    }
    input.value = ''; // 清空选择
}

async function deleteDataFile(filename) {
    if (!confirm(`确定要删除数据文件 ${filename} 吗？`)) return;
    
    const { ok, data } = await apiRequest(`/api/data/files/${encodeURIComponent(filename)}`, {
        method: 'DELETE'
    });
    
    if (ok) {
        showAlert('文件已删除', 'success');
        loadDataFiles();
    } else {
        showAlert(data.error || '删除失败', 'danger');
    }
}

