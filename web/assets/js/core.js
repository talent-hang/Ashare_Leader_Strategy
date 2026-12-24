/* 前端共享状态、DOM 引用、格式化工具与双模式数据加载器 */
(function () {
  const STAR_STORAGE_KEY = "ashare_watch_codes_v1";
  const THEME_STORAGE_KEY = "ashare_theme_mode_v1";
  const RESULTS_BASE = "../results/daily";
  const isFileProtocol = window.location.protocol === "file:";

  window.__DAILY_REPORTS__ = window.__DAILY_REPORTS__ || {};
  window.__STOCK_KLINES__ = window.__STOCK_KLINES__ || {};

  function loadStarredCodes() {
    try {
      const raw = localStorage.getItem(STAR_STORAGE_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(arr) ? arr : []);
    } catch (_) {
      return new Set();
    }
  }

  const state = {
    manifest: [],
    currentDate: null,
    currentData: null,
    calYear: null,
    calMonth: null,
    activeThemeKey: null,
    activeStageFilter: "全部",
    activeRoleFilter: "全部",
    ladderHighlightConcept: "",
    firstBoardMode: "all",
    onlyWatchFilter: false,
    roleSortCol: "default",
    roleSortAsc: false,
    showLinkagePanel: true,
    overlaySelectedCodes: null,
    overlayPreset: "top5",
    overlayBenchmark: "sh000001",
    overlayTimeWindow: "all",
    starredCodes: loadStarredCodes(),
    indexKlines: null,
    stockKlines: {},
    stockKlineFetchedDates: {},
    miniKlineOffsets: {},
  };

  const dom = {
    appEl: document.getElementById("app"),
    tocSidebar: document.getElementById("tocSidebar"),
    boardTitle: document.getElementById("boardTitle"),
    sparkTooltip: document.getElementById("sparkTooltip"),
    helpPopover: document.getElementById("helpPopover"),
    ladderHoverCard: document.getElementById("ladderHoverCard"),
    intradayModal: document.getElementById("intradayModal"),
    backToTopBtn: document.getElementById("backToTopBtn"),
    datePickerWrap: document.getElementById("datePickerWrap"),
    datePickerBtn: document.getElementById("datePickerBtn"),
    datePickerText: document.getElementById("datePickerText"),
    datePickerWeekday: document.getElementById("datePickerWeekday"),
    calendarPopover: document.getElementById("calendarPopover"),
    stageBadge: document.getElementById("stageBadge"),
    prevDayBtn: document.getElementById("prevDayBtn"),
    nextDayBtn: document.getElementById("nextDayBtn"),
    mdLink: document.getElementById("mdLink"),
    themeDockWrap: document.getElementById("themeDockWrap"),
    themeDockBtn: document.getElementById("themeDockBtn"),
    themeDockIcon: document.getElementById("themeDockIcon"),
    themeDockMenu: document.getElementById("themeDockMenu"),
    calcDockWrap: document.getElementById("calcDockWrap"),
    calcDockBtn: document.getElementById("calcDockBtn"),
    calcDockPanel: document.getElementById("calcDockPanel"),
    calcCloseBtn: document.getElementById("calcCloseBtn"),
    calcDisplay: document.getElementById("calcDisplay"),
    calcExpr: document.getElementById("calcExpr"),
    calcVal: document.getElementById("calcVal"),
    calcGrid: document.getElementById("calcGrid"),
    dockPrevDayBtn: document.getElementById("dockPrevDayBtn"),
    dockNextDayBtn: document.getElementById("dockNextDayBtn"),
  };

  function toggleStarCode(code) {
    if (!code) return;
    if (state.starredCodes.has(code)) state.starredCodes.delete(code);
    else state.starredCodes.add(code);
    try {
      localStorage.setItem(STAR_STORAGE_KEY, JSON.stringify(Array.from(state.starredCodes)));
    } catch (_) {}
  }

  function fmtDelta(val, unit, invertColor) {
    if (val === null || val === undefined || Number.isNaN(val)) return "";
    const num = Number(val);
    const sign = num > 0 ? "+" : "";
    let cls = "";
    if (num > 0) cls = invertColor ? "d-down" : "d-up";
    else if (num < 0) cls = invertColor ? "d-up" : "d-down";
    const text = Number.isInteger(num) ? `${sign}${num}${unit || ""}` : `${sign}${num.toFixed(1)}${unit || ""}`;
    return `<span class="delta-pill ${cls}" title="较上一交易日变化">较昨 ${text}</span>`;
  }

  function stageClass(stage) {
    if (!stage) return "stage-chaos";
    const s = String(stage).trim();
    // 大盘五档温度渐变色：冰点(最绿) -> 低迷(黄绿) -> 活跃(金黄) -> 火热(橙) -> 高潮(最红)
    if (s === "冰点") return "stage-temp-ice";
    if (s === "低迷") return "stage-temp-slump";
    if (s === "活跃") return "stage-temp-active";
    if (s === "火热") return "stage-temp-hot";
    if (s === "高潮") return "stage-temp-climax";
    // 细分题材生命周期：启动期/发酵期/高潮期/分化期/退潮期
    if (s.includes("高潮")) return "stage-climax";
    if (s.includes("发酵")) return "stage-ferment";
    if (s.includes("启动")) return "stage-startup";
    if (s.includes("分化")) return "stage-diverge";
    if (s.includes("退潮")) return "stage-ebb";
    if (s.includes("冰点")) return "stage-ice";
    return "stage-chaos";
  }

  function roleBadge(role) {
    if (role === "连板总龙头") return '<span class="badge stage-climax">连板总龙头</span>';
    if (role === "趋势中军") return '<span class="badge stage-startup">趋势中军</span>';
    if (role === "日内先锋") return '<span class="badge stage-ferment">日内先锋</span>';
    if (role === "补涨龙头") return '<span class="badge stage-diverge">补涨龙头</span>';
    if (role === "梯队涨停") return '<span class="badge stage-observe">梯队涨停</span>';
    return '<span class="badge stage-ebb">退潮警示</span>';
  }

  function fmtPct(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return "-";
    const cls = v > 0 ? "up" : v < 0 ? "down" : "muted";
    return `<span class="${cls}">${v > 0 ? "+" : ""}${Number(v).toFixed(2)}%</span>`;
  }

  function scoreColor(s) {
    if (s === null || s === undefined) return "var(--text-dim)";
    if (s >= 85) return "var(--up)";
    if (s >= 70) return "var(--warn)";
    if (s >= 45) return "var(--accent)";
    return "var(--down)";
  }

  function formatCnWeekday(dateStr) {
    if (!dateStr || !/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return "";
    const [y, m, d] = dateStr.split("-").map(Number);
    const names = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
    return names[new Date(y, m - 1, d).getDay()] || "";
  }

  function formatCnReviewTitle(dateStr) {
    if (dateStr && /^\d{4}-\d{2}-\d{2}$/.test(dateStr)) {
      const [y, m, d] = dateStr.split("-");
      return `${y}年${m}月${d}日A股龙头战法复盘`;
    }
    return "A股龙头战法复盘";
  }

  function loadScriptOnce(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src + "?t=" + Date.now();
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("加载脚本失败: " + src));
      document.head.appendChild(s);
    });
  }

  async function loadManifest() {
    if (!isFileProtocol) {
      const resp = await fetch(`${RESULTS_BASE}/manifest.json?t=${Date.now()}`);
      if (resp.ok) {
        const obj = await resp.json();
        return obj.dates || [];
      }
    }
    await loadScriptOnce(`${RESULTS_BASE}/manifest.js`);
    return (window.__REPORT_MANIFEST__ && window.__REPORT_MANIFEST__.dates) || [];
  }

  async function loadDayReport(entry) {
    const d = entry.trade_date;
    if (!isFileProtocol) {
      const resp = await fetch(`${RESULTS_BASE}/${entry.data_json}?t=${Date.now()}`);
      if (!resp.ok) throw new Error("无法加载 " + entry.data_json);
      return await resp.json();
    }
    if (!window.__DAILY_REPORTS__[d]) {
      await loadScriptOnce(`${RESULTS_BASE}/${entry.data_js}`);
    }
    if (!window.__DAILY_REPORTS__[d]) throw new Error("未找到当日复盘数据: " + d);
    return window.__DAILY_REPORTS__[d];
  }

  async function loadIndexKlines() {
    if (state.indexKlines) return state.indexKlines;
    try {
      if (!isFileProtocol) {
        const resp = await fetch(`${RESULTS_BASE}/indices_kline.json?t=${Date.now()}`);
        if (resp.ok) {
          state.indexKlines = await resp.json();
          return state.indexKlines;
        }
      }
      if (!window.__INDEX_KLINES__) {
        await loadScriptOnce(`${RESULTS_BASE}/indices_kline.js`);
      }
      state.indexKlines = window.__INDEX_KLINES__ || null;
      return state.indexKlines;
    } catch (_) {
      return null;
    }
  }

  function _isoWeekKey(dateStr) {
    const parts = String(dateStr || "").split("-").map(Number);
    if (parts.length !== 3) return String(dateStr || "");
    const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    const dayNum = dt.getUTCDay() || 7;
    dt.setUTCDate(dt.getUTCDate() + 4 - dayNum);
    const yearStart = new Date(Date.UTC(dt.getUTCFullYear(), 0, 1));
    const weekNo = Math.ceil((((dt - yearStart) / 86400000) + 1) / 7);
    return `${dt.getUTCFullYear()}-W${String(weekNo).padStart(2, "0")}`;
  }

  function _resampleBars(dailyBars, keyFn) {
    if (!dailyBars || !dailyBars.length) return [];
    const groups = [];
    let curKey = null;
    let cur = null;
    dailyBars.forEach(b => {
      const k = keyFn(b.t);
      if (k !== curKey) {
        curKey = k;
        cur = { t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, a: Number(b.a || 0), p: null };
        groups.push(cur);
      } else {
        cur.t = b.t;
        cur.h = Math.max(cur.h, b.h);
        cur.l = Math.min(cur.l, b.l);
        cur.c = b.c;
        cur.a = Math.round((cur.a + Number(b.a || 0)) * 10) / 10;
      }
    });
    for (let i = 1; i < groups.length; i++) {
      const prevC = groups[i - 1].c;
      groups[i].p = prevC > 0 ? Math.round(((groups[i].c - prevC) / prevC) * 10000) / 100 : null;
    }
    return groups;
  }

  function getIndexTfBars(sym, tf, upToDate, fallbackHist) {
    const kEntry = state.indexKlines && state.indexKlines[sym];
    const cutoff = upToDate || "9999-12-31";
    const normDailyFallback = () => (fallbackHist || [])
      .filter(x => String(x.trade_date || "") <= cutoff)
      .map(x => ({
        t: String(x.trade_date),
        o: Number(x.open ?? x.close),
        h: Number(x.high ?? x.close),
        l: Number(x.low ?? x.close),
        c: Number(x.close),
        p: x.pct_chg !== undefined ? x.pct_chg : null,
        a: Number(x.amount_yi || 0),
      }));

    if (tf === "5m" || tf === "15m" || tf === "60m") {
      const raw = (kEntry && Array.isArray(kEntry[tf])) ? kEntry[tf] : [];
      return raw.filter(b => String(b.t || "").slice(0, 10) <= cutoff);
    }

    const dailyRaw = (kEntry && Array.isArray(kEntry.daily) && kEntry.daily.length)
      ? kEntry.daily.filter(b => String(b.t || "") <= cutoff)
      : normDailyFallback();

    if (tf === "weekly") return _resampleBars(dailyRaw, _isoWeekKey);
    if (tf === "monthly") return _resampleBars(dailyRaw, t => String(t || "").slice(0, 7));
    return dailyRaw;
  }

  const _stockKlineInflight = {};
  const _stockKlineAttempted = {};

  function needsStockKlineRefresh(code, upToDate) {
    if (!code) return false;
    const d = upToDate || state.currentDate || "";
    const cur = state.stockKlines[code] || (window.__STOCK_KLINES__ && window.__STOCK_KLINES__[code]);
    if (!cur || !Array.isArray(cur.daily) || !cur.daily.length) return true;
    const lastDailyT = String(cur.daily[cur.daily.length - 1].t || "");
    const m5 = Array.isArray(cur["5m"]) ? cur["5m"] : [];
    const last5mT = m5.length ? String(m5[m5.length - 1].t || "").slice(0, 10) : "";
    if (!d) return false;
    if (lastDailyT >= d && last5mT >= d) return false;
    if (_stockKlineAttempted[`${code}:${d}`]) return false;
    return true;
  }

  async function loadDayStockKlines(entry) {
    if (!entry || !entry.trade_date) return null;
    // HTTP 模式（web/server.py）改为纯按需通过 /api/stock_kline 读取 kline_cache，避免切换日期预拉数 MB 整包
    if (!isFileProtocol) return state.stockKlines;
    const d = entry.trade_date;
    const monthStr = d.slice(0, 7);
    if (state.stockKlineFetchedDates[d]) return state.stockKlines;
    try {
      await loadScriptOnce(`${RESULTS_BASE}/${monthStr}/${d}/stock_klines.js`);
      if (window.__STOCK_KLINES__) {
        Object.assign(state.stockKlines, window.__STOCK_KLINES__);
      }
      state.stockKlineFetchedDates[d] = true;
      return state.stockKlines;
    } catch (_) {}
    return null;
  }

  async function ensureStockKline(code, upToDate) {
    if (!code || isFileProtocol) return state.stockKlines[code] || null;
    const d = upToDate || state.currentDate || "";
    const cur = state.stockKlines[code];
    if (cur && cur.daily && cur.daily.length) {
      const lastDailyT = String(cur.daily[cur.daily.length - 1].t || "");
      const m5 = Array.isArray(cur["5m"]) ? cur["5m"] : [];
      const last5mT = m5.length ? String(m5[m5.length - 1].t || "").slice(0, 10) : "";
      if (!d || (lastDailyT >= d && last5mT >= d)) return cur;
    }
    const reqKey = `${code}:${d}`;
    if (_stockKlineAttempted[reqKey]) return cur || null;
    if (_stockKlineInflight[reqKey]) return _stockKlineInflight[reqKey];
    _stockKlineInflight[reqKey] = (async () => {
      try {
        const qs = `code=${encodeURIComponent(code)}${d ? `&date=${encodeURIComponent(d)}` : ""}`;
        const resp = await fetch(`/api/stock_kline?${qs}`);
        if (!resp.ok) return null;
        const obj = await resp.json();
        if (obj && (obj.daily || obj["5m"])) {
          state.stockKlines[code] = obj;
          return obj;
        }
      } catch (_) {}
      return null;
    })().finally(() => {
      _stockKlineAttempted[reqKey] = true;
      delete _stockKlineInflight[reqKey];
    });
    return _stockKlineInflight[reqKey];
  }

  function getStockTfBars(code, tf, upToDate) {
    const kEntry = state.stockKlines[code] || (window.__STOCK_KLINES__ && window.__STOCK_KLINES__[code]);
    if (!kEntry) return [];
    const cutoff = upToDate || "9999-12-31";
    if (tf === "5m" || tf === "15m" || tf === "60m") {
      const raw = Array.isArray(kEntry[tf]) ? kEntry[tf] : [];
      return raw.filter(b => String(b.t || "").slice(0, 10) <= cutoff);
    }
    const dailyRaw = Array.isArray(kEntry.daily)
      ? kEntry.daily.filter(b => String(b.t || "") <= cutoff)
      : [];
    if (tf === "weekly") return _resampleBars(dailyRaw, _isoWeekKey);
    if (tf === "monthly") return _resampleBars(dailyRaw, t => String(t || "").slice(0, 7));
    return dailyRaw;
  }

  function getSavedThemeMode() {
    try {
      const v = localStorage.getItem(THEME_STORAGE_KEY);
      return (v === "light" || v === "dark" || v === "system") ? v : "system";
    } catch (_) {
      return "system";
    }
  }

  window.ReviewApp = {
    RESULTS_BASE,
    state,
    dom,
    sections: {},
    interactions: {},
    utils: {
      toggleStarCode,
      fmtDelta,
      stageClass,
      roleBadge,
      fmtPct,
      scoreColor,
      formatCnWeekday,
      formatCnReviewTitle,
      getSavedThemeMode,
    },
    data: {
      loadManifest,
      loadDayReport,
      loadIndexKlines,
      getIndexTfBars,
      loadDayStockKlines,
      needsStockKlineRefresh,
      ensureStockKline,
      getStockTfBars,
    },
  };
})();
