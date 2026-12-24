/* 第一部分：一、大盘总览（情绪结论与诊断 / 指数结构与可拖动K线 / 市场情绪与20日趋势 / 560px指数悬浮图） */
(function () {
  const App = window.ReviewApp;
  const Charts = window.ReportCharts;

  function stageToneClass(stage) {
    const cls = (App.utils && App.utils.stageClass) ? App.utils.stageClass(stage) : "stage-chaos";
    return cls.replace(/^stage-/, "stage-tone-");
  }

  function classifyDiagPolarity(raw) {
    const txt = String(raw || "");
    if (/亏钱效应出清|骤降至\s*\d+\s*家|回暖|回升|修复至|转正至|一致加速|全面高潮|做多情绪火热|赚钱效应活跃|大幅升温|零炸板零跌停|晋级率高达|强势反包|主线题材具备持续性|主线具备持续性|共振发酵|普涨共振|主线确立|良性分歧转一致|强普涨共振|新周期启动试错窗口|放量承接活跃/.test(txt)) {
      return "good";
    }
    if (/亏钱效应(持续扩散|大面积蔓延|仍在释放)|跌停(?!仅\s*[0-5]\s*家)|未充分出清|承压|压缩至|缩量博弈|坍塌|负反馈|压制明显|普跌|分歧(明显)?加大|偏高|掉队|仅剩|仅\s*\d|跌至|骤降|回落|重伤大面|重挫|低迷(?!弱修复)|冰点防守|硬压至冰点|封顶为低迷|缺乏持续|电风扇|一日游|避险|退潮|谨防|严防|警惕|强制压降|风控减仓|急杀|高位降温/.test(txt)) {
      return "risk";
    }
    return "neutral";
  }

  function highlightDiagText(raw) {
    const src = String(raw || "");
    const polarity = classifyDiagPolarity(src);
    const numCls = polarity === "risk" ? "hl-diag-down" : polarity === "good" ? "hl-diag-up" : "hl-num";
    const tokenRe = /(\d+(?:\.\d+)?\s*→\s*\d+(?:\.\d+)?\s*(?:家|只|亿|板|分|%))|([+-]?\d+(?:\.\d+)?%)|(\d+(?:\.\d+)?\s*(?:家|只|亿|板|分|日|天))|(亏钱效应持续扩散|亏钱效应大面积蔓延|梯队承接坍塌|接力全面负反馈|空间压制明显|普跌特征明显|普跌共振|高标\/接力负反馈较重|盘中分歧明显加大|活跃中分歧加大|跟风杂毛(?:开始掉队|加速掉队|承压)|仍未充分出清|高位接力承压|压缩至|缩量博弈|缺乏持续大主线引领|电风扇特征|防范一日游|退潮确认|冰点急杀|低迷急杀|高位降温回落|冰点防守区间|由冰点大幅修复|低迷弱修复|情绪偏冷走弱|硬压至冰点|封顶为低迷|转入退潮首日|主动退潮释放期|持续冰点出清|冰点出清|冰点转折先手|冰点转折启动\/修复窗口|新周期启动试错窗口|亏钱效应出清|大幅升温|赚钱效应活跃|做多情绪火热|全面高潮|一致加速|持筹盛宴|分歧转一致聚焦核心|良性分歧转一致|强普涨共振|普涨共振|强势反包|主线题材具备持续性|主线具备持续性|去弱留强|共振发酵|情绪局部回暖|放量承接活跃|防次日分歧)/g;
    const html = src.replace(tokenRe, (m, arrow, pct, unit, kw) => {
      if (arrow) return `<b class="${numCls} hl-mono">${arrow}</b>`;
      if (pct) {
        const cls = pct.startsWith("-") ? "hl-diag-down" : pct.startsWith("+") ? "hl-diag-up" : numCls;
        return `<b class="${cls} hl-mono">${pct}</b>`;
      }
      if (unit) {
        const uCls = unit.trim().endsWith("亿") ? "hl-num" : numCls;
        return `<b class="${uCls} hl-mono">${unit}</b>`;
      }
      if (kw) {
        const isRiskKw = /亏钱效应持续扩散|亏钱效应大面积蔓延|梯队承接坍塌|接力全面负反馈|空间压制明显|普跌特征明显|普跌共振|高标\/接力负反馈较重|盘中分歧明显加大|活跃中分歧加大|跟风杂毛|仍未充分出清|高位接力承压|压缩至|缩量博弈|缺乏持续大主线引领|电风扇特征|防范一日游|退潮确认|冰点急杀|低迷急杀|高位降温回落|冰点防守区间|情绪偏冷走弱|硬压至冰点|封顶为低迷|转入退潮首日|主动退潮释放期|防次日分歧/.test(kw);
        return `<span class="${isRiskKw ? "hl-diag-key-risk" : "hl-diag-key"}">${kw}</span>`;
      }
      return m;
    });
    return { html, polarity };
  }

  function renderScoreSparkChart(series, currentDate, accentColor) {
    const viewSeries = (series || []).slice(-30);
    if (viewSeries.length < 2) return "";
    const valid = viewSeries.filter(d => d.score !== null && d.score !== undefined);
    if (valid.length < 2) return "";
    const W = 400, H = 54, pt = 5, pb = 4;
    const ch = H - pt - pb;
    const n = viewSeries.length;
    const sx = i => (n > 1 ? (i / (n - 1)) * W : W / 2);
    const sy = s => pt + ch - (Math.max(0, Math.min(100, Number(s || 0))) / 100) * ch;

    const pts = [];
    let hits = "";
    const hitW = W / n;
    viewSeries.forEach((d, i) => {
      hits += `<rect class="series-hit" data-series-idx="${i}" x="${(i * hitW).toFixed(2)}" y="0" width="${hitW.toFixed(2)}" height="${H}" fill="transparent"/>`;
      if (d.score !== null && d.score !== undefined) {
        pts.push({ x: sx(i), y: sy(d.score), s: Number(d.score), d: d.trade_date });
      }
    });
    const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(" ");
    const areaPath = pts.length >= 2
      ? `${linePath} L${pts[pts.length - 1].x.toFixed(2)},${(pt + ch).toFixed(2)} L${pts[0].x.toFixed(2)},${(pt + ch).toFixed(2)} Z`
      : "";
    // 用绿->黄->红纵向渐变描绘近 30 日情绪温度起伏，圆点同步各日档位色
    const scoreToColor = (s) => {
      const v = Number(s || 0);
      if (v >= 88) return "var(--temp-climax)";
      if (v >= 70) return "var(--temp-hot)";
      if (v >= 45) return "var(--temp-active)";
      if (v >= 20) return "var(--temp-slump)";
      return "var(--temp-ice)";
    };
    const dots = pts.map(p => {
      const isCur = p.d === currentDate;
      const dotColor = isCur ? (accentColor || scoreToColor(p.s)) : scoreToColor(p.s);
      return `<path d="M${p.x.toFixed(2)},${p.y.toFixed(2)} h0.01" fill="none" stroke="${dotColor}" stroke-width="${isCur ? 7.5 : 4.2}" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`;
    }).join("");

    const firstD = viewSeries[0].trade_date.slice(5);
    const midD = viewSeries[Math.floor(n / 2)].trade_date.slice(5);
    const lastD = viewSeries[n - 1].trade_date.slice(5);
    const scores = pts.map(p => p.s);
    const minS = Math.min(...scores).toFixed(0);
    const maxS = Math.max(...scores).toFixed(0);

    return `
      <div class="temp-trend-box">
        <div class="temp-trend-head">
          <span>近 ${n} 日情绪温度走势</span>
          <span class="mono muted">区间 ${minS} ~ ${maxS}</span>
        </div>
        <svg class="temp-trend-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
          <defs>
            <linearGradient id="tempLineGrad" x1="0" y1="${(pt + ch).toFixed(1)}" x2="0" y2="${pt.toFixed(1)}" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="var(--temp-ice)"/>
              <stop offset="32%" stop-color="var(--temp-slump)"/>
              <stop offset="57%" stop-color="var(--temp-active)"/>
              <stop offset="79%" stop-color="var(--temp-hot)"/>
              <stop offset="100%" stop-color="var(--temp-climax)"/>
            </linearGradient>
            <linearGradient id="tempAreaGrad" x1="0" y1="${(pt + ch).toFixed(1)}" x2="0" y2="${pt.toFixed(1)}" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="var(--temp-ice)" stop-opacity="0.16"/>
              <stop offset="50%" stop-color="var(--temp-active)" stop-opacity="0.13"/>
              <stop offset="100%" stop-color="var(--temp-climax)" stop-opacity="0.22"/>
            </linearGradient>
          </defs>
          <line x1="0" y1="${sy(100).toFixed(1)}" x2="${W}" y2="${sy(100).toFixed(1)}" stroke="var(--border)" stroke-dasharray="2,2" stroke-opacity="0.45" vector-effect="non-scaling-stroke"/>
          <line x1="0" y1="${sy(50).toFixed(1)}" x2="${W}" y2="${sy(50).toFixed(1)}" stroke="var(--border)" stroke-dasharray="3,2" stroke-opacity="0.7" vector-effect="non-scaling-stroke"/>
          <line x1="0" y1="${(pt + ch).toFixed(1)}" x2="${W}" y2="${(pt + ch).toFixed(1)}" stroke="var(--border)" vector-effect="non-scaling-stroke"/>
          ${areaPath ? `<path d="${areaPath}" fill="url(#tempAreaGrad)"/>` : ""}
          <path d="${linePath}" fill="none" stroke="url(#tempLineGrad)" stroke-width="2" vector-effect="non-scaling-stroke"/>
          ${dots}
          ${hits}
        </svg>
        <div class="temp-trend-foot">
          <span>${firstD}</span>
          <span>${midD}</span>
          <span>${lastD}</span>
        </div>
      </div>
    `;
  }

  function renderSeriesCharts(series, currentDate) {
    const viewSeries = (series || []).slice(-30);
    if (viewSeries.length < 2) return "";
    const W = 620, H = 200, pl = 38, pr1 = 14, pr2 = 44, pt = 14, pb = 28;
    const cw1 = W - pl - pr1, cw2 = W - pl - pr2, ch = H - pt - pb;
    const n = viewSeries.length;
    const stepW1 = cw1 / n;
    const stepW2 = cw2 / n;
    const xAt1 = i => pl + (i + 0.5) * stepW1;
    const xAt2 = i => pl + (i + 0.5) * stepW2;
    const barW1 = Math.max(6, Math.min(20, stepW1 * 0.45));
    const barW2 = Math.max(6, Math.min(18, stepW2 * 0.45));

    const maxCnt = Math.max(60, ...viewSeries.map(d => Math.max(d.zt_count || 0, d.dt_count || 0)));
    const yCnt = v => pt + ch - (v / maxCnt) * ch;

    let bars1 = "", labels1 = "", hits1 = "";
    viewSeries.forEach((d, i) => {
      const x = xAt1(i);
      const ztY = yCnt(d.zt_count || 0);
      const dtY = yCnt(d.dt_count || 0);
      const isCur = d.trade_date === currentDate;
      bars1 += `<rect x="${(x - barW1 * 0.65).toFixed(1)}" y="${ztY.toFixed(1)}" width="${(barW1 * 0.65).toFixed(1)}" height="${(pt + ch - ztY).toFixed(1)}" fill="var(--up)" opacity="${isCur ? 0.95 : 0.45}" rx="2"/>`;
      bars1 += `<rect x="${(x + 1).toFixed(1)}" y="${dtY.toFixed(1)}" width="${(barW1 * 0.55).toFixed(1)}" height="${(pt + ch - dtY).toFixed(1)}" fill="var(--down)" opacity="${isCur ? 0.95 : 0.55}" rx="2"/>`;
      hits1 += `<rect class="series-hit" data-series-idx="${i}" x="${(x - stepW1 / 2).toFixed(1)}" y="${pt}" width="${stepW1.toFixed(1)}" height="${ch}" fill="transparent"/>`;
      if (i % Math.max(1, Math.floor(n / 6)) === 0 || i === n - 1) {
        labels1 += `<text x="${x.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="var(--text-dim)" font-size="10">${d.trade_date.slice(5)}</text>`;
      }
    });

    const maxLb = Math.max(6, ...viewSeries.map(d => d.max_lb || 0));
    const maxMulti = Math.max(10, ...viewSeries.map(d => d.multi_lb_count || 0));
    const yLb = v => pt + ch - (v / maxLb) * ch;
    const yMulti = v => pt + ch - (v / maxMulti) * ch;

    let lbBars = "", multiPts = [], labels2 = "", hits2 = "";
    viewSeries.forEach((d, i) => {
      const x = xAt2(i);
      const ly = yLb(d.max_lb || 0);
      const isCur = d.trade_date === currentDate;
      lbBars += `<rect x="${(x - barW2 * 0.45).toFixed(1)}" y="${ly.toFixed(1)}" width="${(barW2 * 0.9).toFixed(1)}" height="${(pt + ch - ly).toFixed(1)}" fill="var(--accent)" opacity="${isCur ? 0.85 : 0.35}" rx="2"/>`;
      hits2 += `<rect class="series-hit" data-series-idx="${i}" x="${(x - stepW2 / 2).toFixed(1)}" y="${pt}" width="${stepW2.toFixed(1)}" height="${ch}" fill="transparent"/>`;
      if (d.multi_lb_count !== null && d.multi_lb_count !== undefined) {
        multiPts.push({ x, y: yMulti(d.multi_lb_count), v: d.multi_lb_count, d: d.trade_date });
      }
      if (i % Math.max(1, Math.floor(n / 6)) === 0 || i === n - 1) {
        labels2 += `<text x="${x.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="var(--text-dim)" font-size="10">${d.trade_date.slice(5)}</text>`;
      }
    });
    const multiPath = multiPts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const multiDots = multiPts.map(p => `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${p.d === currentDate ? 4 : 2.5}" fill="var(--warn)"/>`).join("");

    return `<div class="charts-grid">
      <div class="card">
        <div class="chart-title">
          <span>近 ${n} 日全市场涨跌停生态 ${Charts.renderHelpBtn("悬停柱状可查看当日涨停、跌停家数与温度详情")}</span>
          <div class="chart-legend">
            <span><i class="legend-dot" style="background:var(--up)"></i>涨停</span>
            <span><i class="legend-dot" style="background:var(--down)"></i>跌停</span>
          </div>
        </div>
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}">
          <line x1="${pl}" y1="${pt + ch}" x2="${W - pr1}" y2="${pt + ch}" stroke="var(--border)"/>
          <text x="4" y="${pt + 10}" fill="var(--text-dim)" font-size="10">${maxCnt}</text>
          <text x="4" y="${pt + ch}" fill="var(--text-dim)" font-size="10">0</text>
          ${bars1}
          ${labels1}
          ${hits1}
        </svg>
      </div>
      <div class="card">
        <div class="chart-title">
          <span>连板空间高度 & 连板家数 ${Charts.renderHelpBtn("悬停可查看当日最高连板与连板家数详情")}</span>
          <div class="chart-legend">
            <span><i class="legend-dot" style="background:var(--accent)"></i>最高连板</span>
            <span><i class="legend-dot" style="background:var(--warn)"></i>连板家数</span>
          </div>
        </div>
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}">
          <line x1="${pl}" y1="${pt + ch}" x2="${W - pr2}" y2="${pt + ch}" stroke="var(--border)"/>
          <text x="4" y="${pt + 10}" fill="var(--text-dim)" font-size="10">${maxLb}板</text>
          <text x="4" y="${pt + ch}" fill="var(--text-dim)" font-size="10">0</text>
          <text x="${W - pr2 + 6}" y="${pt + 10}" fill="var(--text-dim)" font-size="10">${maxMulti}家</text>
          <text x="${W - pr2 + 6}" y="${pt + ch}" fill="var(--text-dim)" font-size="10">0</text>
          ${lbBars}
          <path d="${multiPath}" fill="none" stroke="var(--warn)" stroke-width="2"/>
          ${multiDots}
          ${labels2}
          ${hits2}
        </svg>
      </div>
    </div>`;
  }

  function renderReturnDistBars(returnDist, upCount, downCount, flatCount) {
    if (!returnDist || !returnDist.length) {
      return (upCount !== null && upCount !== undefined)
        ? `<div class="dist-box"><div class="kpi-sub">全A 上涨 <b class="up">${upCount}</b> 家 / 下跌 <b class="down">${downCount}</b> 家</div></div>`
        : `<div class="dist-box muted" style="font-size:12px">暂无涨跌幅区间分布</div>`;
    }
    const maxCnt = Math.max(10, ...returnDist.map(x => Number(x.count || 0)));
    const totalCnt = returnDist.reduce((acc, x) => acc + Number(x.count || 0), 0) ||
      (Number(upCount || 0) + Number(flatCount || 0) + Number(downCount || 0));
    const maxScaled = Math.pow(maxCnt, 0.42);
    const barWrapH = 56;

    let breadthHtml = "";
    if (upCount !== null && upCount !== undefined) {
      const upN = Number(upCount || 0);
      const flatN = Number(flatCount || 0);
      const downN = Number(downCount || 0);
      const tot = Math.max(1, upN + flatN + downN);
      const upPct = (upN / tot) * 100;
      const flatPct = (flatN / tot) * 100;
      const downPct = Math.max(0, 100 - upPct - flatPct);
      breadthHtml = `
        <div class="dist-head">
          <span>上涨 <b class="up">${upN}</b> 家 (${upPct.toFixed(0)}%)</span>
          <span>平盘 ${flatCount ?? "-"} 家</span>
          <span>下跌 <b class="down">${downN}</b> 家 (${downPct.toFixed(0)}%)</span>
        </div>
        <div class="dist-breadth-bar" title="全市场涨/平/跌家数占比：${upPct.toFixed(1)}% / ${flatPct.toFixed(1)}% / ${downPct.toFixed(1)}%">
          <span class="dbb-up" style="width:${upPct.toFixed(2)}%"></span>
          <span class="dbb-flat" style="width:${flatPct.toFixed(2)}%"></span>
          <span class="dbb-down" style="width:${downPct.toFixed(2)}%"></span>
        </div>
      `;
    }

    const colsHtml = returnDist.map(x => {
      const cnt = Number(x.count || 0);
      const h = cnt > 0 ? Math.max(4, Math.round((Math.pow(cnt, 0.42) / maxScaled) * barWrapH)) : 2;
      const barCls = x.kind === "up" ? "bar-up" : (x.kind === "down" ? "bar-down" : "bar-flat");
      const cntCls = x.kind === "up" ? "up" : (x.kind === "down" ? "down" : "muted");
      const shareTxt = totalCnt > 0 ? ` (${(cnt / totalCnt * 100).toFixed(1)}%)` : "";
      const isExtreme = x.label === "涨停" || x.label === "跌停";
      return `
        <div class="dist-col ${isExtreme ? 'dist-extreme' : ''}" title="${x.label}: ${cnt} 家${shareTxt}">
          <span class="dist-cnt ${cntCls}">${cnt}</span>
          <div class="dist-bar-wrap"><div class="dist-bar ${barCls}" style="height:${h}px"></div></div>
          <span class="dist-lbl">${x.label}</span>
        </div>
      `;
    }).join("");
    return `<div class="dist-box">${breadthHtml}<div class="dist-bars">${colsHtml}</div></div>`;
  }

  function renderMiniKlineSvg(allBars, offset) {
    const list = allBars || [];
    if (list.length < 2) {
      return `<div class="muted" style="font-size:10px;line-height:38px;text-align:center">暂无日K线</div>`;
    }
    const win = Charts.getMiniKlineWindow(list, offset, 32);
    const vis = win.vis;
    const w = 200, h = 38, padY = 2;
    const n = vis.length;
    const stepW = w / n;
    const cw = Math.max(2.4, stepW * 0.74);
    const highs = vis.map(x => Number(x.h ?? x.c));
    const lows = vis.map(x => Number(x.l ?? x.c));
    let minP = Math.min(...lows), maxP = Math.max(...highs);
    const span = Math.max(0.5, maxP - minP);
    minP -= span * 0.05;
    maxP += span * 0.05;
    const sx = i => (i + 0.5) * stepW;
    const sy = v => h - padY - ((v - minP) / (maxP - minP)) * (h - padY * 2);

    const candles = vis.map((x, i) => {
      const op = Number(x.o ?? x.c), cl = Number(x.c);
      const hi = Number(x.h ?? Math.max(op, cl)), lo = Number(x.l ?? Math.min(op, cl));
      const color = cl >= op ? "var(--up)" : "var(--down)";
      const cx = sx(i).toFixed(1);
      const yOp = sy(op), yCl = sy(cl);
      return `<line x1="${cx}" y1="${sy(hi).toFixed(1)}" x2="${cx}" y2="${sy(lo).toFixed(1)}" stroke="${color}" stroke-width="1" vector-effect="non-scaling-stroke"/>` +
        `<rect x="${(sx(i) - cw / 2).toFixed(1)}" y="${Math.min(yOp, yCl).toFixed(1)}" width="${cw.toFixed(1)}" height="${Math.max(1.3, Math.abs(yOp - yCl)).toFixed(1)}" fill="${color}"/>`;
    }).join("");

    const buildMa = (period) => {
      let path = "";
      for (let i = 0; i < n; i++) {
        const gIdx = win.start + i;
        if (gIdx + 1 < period) continue;
        let sum = 0;
        for (let j = gIdx - period + 1; j <= gIdx; j++) sum += Number(list[j].c);
        path += `${path ? "L" : "M"}${sx(i).toFixed(1)},${sy(sum / period).toFixed(1)}`;
      }
      return path;
    };
    const ma5 = buildMa(5);
    const ma10 = buildMa(10);

    return `<svg class="idx-spark-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
      ${candles}
      ${ma10 ? `<path d="${ma10}" fill="none" stroke="#38bdf8" stroke-width="1" stroke-opacity="0.8" vector-effect="non-scaling-stroke"/>` : ""}
      ${ma5 ? `<path d="${ma5}" fill="none" stroke="var(--warn)" stroke-width="1.1" stroke-opacity="0.9" vector-effect="non-scaling-stroke"/>` : ""}
    </svg>`;
  }

  function renderIndexMiniSpark(seriesMap, pctChg, sym, label, summary, allDailyBars, panOffset, tradeDate) {
    const entries = seriesMap ? Object.entries(seriesMap).sort((a, b) => a[0].localeCompare(b[0])) : [];
    const daily = allDailyBars || [];
    const info = Object.assign({}, summary || {});
    if ((info.close === null || info.close === undefined || info.pct_chg === null || info.pct_chg === undefined) && tradeDate && daily.length) {
      const idx = daily.findIndex(b => b && b.t === tradeDate);
      if (idx >= 0) {
        const bar = daily[idx];
        if (info.close === null || info.close === undefined) info.close = bar.c;
        if (info.pct_chg === null || info.pct_chg === undefined) info.pct_chg = bar.p;
        if ((info.amount_yi === null || info.amount_yi === undefined) && bar.a !== null && bar.a !== undefined) {
          info.amount_yi = bar.a;
          const prevBar = idx > 0 ? daily[idx - 1] : null;
          if (prevBar && prevBar.a !== null && prevBar.a !== undefined) {
            const pAmt = Number(prevBar.a);
            info.amount_delta_yi = Number(bar.a) - pAmt;
            info.amount_delta_pct = pAmt > 0 ? ((Number(bar.a) / pAmt - 1) * 100) : null;
          }
        }
      }
    }
    const rawPct = (info.pct_chg !== null && info.pct_chg !== undefined)
      ? info.pct_chg
      : (pctChg !== null && pctChg !== undefined ? pctChg : null);
    const hasPct = rawPct !== null && rawPct !== undefined && !Number.isNaN(Number(rawPct));
    const pctNum = hasPct ? Number(rawPct) : null;
    const pctStr = hasPct ? `${pctNum > 0 ? "+" : ""}${pctNum.toFixed(2)}%` : "-";
    const pctCls = !hasPct ? "muted" : pctNum > 0 ? "up" : pctNum < 0 ? "down" : "muted";
    const closeStr = info.close !== null && info.close !== undefined ? Number(info.close).toFixed(2) : "-";

    let amtLine = "";
    if (info.amount_yi !== null && info.amount_yi !== undefined) {
      const amtStr = `${Number(info.amount_yi).toFixed(0)}亿`;
      if (info.amount_delta_yi !== null && info.amount_delta_yi !== undefined) {
        const dy = Number(info.amount_delta_yi);
        const dp = Number(info.amount_delta_pct || 0);
        const dCls = dy >= 0 ? "up" : "down";
        amtLine = `<div class="idx-mini-sub">成交额 ${amtStr}<span class="${dCls}">${dy >= 0 ? "+" : ""}${dy.toFixed(0)}亿(${dp >= 0 ? "+" : ""}${dp.toFixed(1)}%)</span></div>`;
      } else {
        amtLine = `<div class="idx-mini-sub">成交额 ${amtStr}</div>`;
      }
    }

    let innerChartHtml;
    if (daily.length >= 2) {
      innerChartHtml = renderMiniKlineSvg(daily, panOffset || 0);
    } else if (entries.length >= 2) {
      const w = 200, h = 38;
      const vals = entries.map(e => Number(e[1]));
      let minV = Math.min(0, ...vals), maxV = Math.max(0, ...vals);
      if (maxV - minV < 0.4) { maxV += 0.2; minV -= 0.2; }
      const sx = i => (i / (entries.length - 1)) * w;
      const sy = v => h - 2 - ((v - minV) / (maxV - minV)) * (h - 4);
      const path = entries.map((e, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(Number(e[1])).toFixed(1)}`).join(" ");
      const stroke = (pctNum ?? 0) >= 0 ? "var(--up)" : "var(--down)";
      innerChartHtml = `<svg class="idx-spark-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path d="${path}" fill="none" stroke="${stroke}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
    } else {
      innerChartHtml = `<div class="muted" style="font-size:10px;line-height:38px;text-align:center">暂无日K线</div>`;
    }
    return `
      <div class="idx-mini-item" data-idx-sym="${sym}" data-idx-label="${label}" title="左右拖动查看历史日K · 悬停 500ms 展开分时/5分钟与多周期K线">
        <div class="idx-mini-top">
          <span class="idx-mini-name">${label}</span>
          <span class="idx-mini-pts">${closeStr} <span class="${pctCls}">${pctStr}</span></span>
        </div>
        ${amtLine}
        <div class="idx-mini-kline-wrap" data-kline-sym="${sym}">${innerChartHtml}</div>
      </div>
    `;
  }

  function renderIndexHoverCardContent(sym, label, seriesMap, summary, klineByTf, activeTab, tfOffset, tradeDate) {
    const info = summary || {};
    const entries = seriesMap ? Object.entries(seriesMap).sort((a, b) => a[0].localeCompare(b[0])) : [];
    const kmap = Object.assign({}, klineByTf || {});
    if ((!kmap["5m"] || kmap["5m"].length < 2) && entries.length >= 4) {
      const baseC = (info.close && info.pct_chg !== undefined)
        ? Number(info.close) / (1 + Number(info.pct_chg) / 100)
        : 100;
      kmap["5m"] = Charts.resampleEntriesTo5mBars(entries, baseC);
    }
    const tfDefs = [
      { key: "intraday", label: "当日分时", has: entries.length >= 2 },
      { key: "5m", label: "5分钟", has: (kmap["5m"] || []).length >= 2 },
      { key: "15m", label: "15分钟", has: (kmap["15m"] || []).length >= 2 },
      { key: "60m", label: "60分钟", has: (kmap["60m"] || []).length >= 2 },
      { key: "daily", label: "日线", has: (kmap.daily || []).length >= 2 },
      { key: "weekly", label: "周线", has: (kmap.weekly || []).length >= 2 },
      { key: "monthly", label: "月线", has: (kmap.monthly || []).length >= 2 },
    ];
    let tab = activeTab;
    if (!tab || !tfDefs.some(t => t.key === tab && t.has)) {
      tab = entries.length >= 2 ? "intraday" : ((tfDefs.find(t => t.has) || {}).key || "intraday");
    }

    const pctNum = info.pct_chg !== null && info.pct_chg !== undefined ? Number(info.pct_chg) : 0;
    const pctStr = `${pctNum > 0 ? "+" : ""}${pctNum.toFixed(2)}%`;
    const pctCls = pctNum > 0 ? "up" : pctNum < 0 ? "down" : "muted";
    const closeStr = info.close !== null && info.close !== undefined ? Number(info.close).toFixed(2) : "-";
    const amtStr = info.amount_yi !== null && info.amount_yi !== undefined ? `${Number(info.amount_yi).toFixed(0)}亿` : "-";
    const deltaHtml = (info.amount_delta_yi !== null && info.amount_delta_yi !== undefined)
      ? `<span class="${Number(info.amount_delta_yi) >= 0 ? 'up' : 'down'}">${Number(info.amount_delta_yi) >= 0 ? '+' : ''}${Number(info.amount_delta_yi).toFixed(0)}亿 (${Number(info.amount_delta_pct || 0) >= 0 ? '+' : ''}${Number(info.amount_delta_pct || 0).toFixed(1)}%)</span>`
      : "-";

    let chartBody = `<div class="muted" style="padding:24px;text-align:center;font-size:12px">暂无走势数据</div>`;
    let kvHtml = "";
    let defaultReadout = "悬停图表查看精确读数";

    const W = 740, pl = 52, pr = 14, pt = 14;
    const priceH = 160, gapH = 8, volH = 50, macdH = 58, kdjH = 58;
    const cw = W - pl - pr;
    const startTop = pt + priceH + gapH;

    if (tab === "intraday" && entries.length >= 2) {
      const H = 382;
      const vals = entries.map(e => Number(e[1]));
      let minV = Math.min(0, ...vals), maxV = Math.max(0, ...vals);
      const span = Math.max(0.5, maxV - minV);
      minV -= span * 0.08;
      maxV += span * 0.08;
      const sx = i => pl + (i / (entries.length - 1)) * cw;
      const sy = v => pt + priceH - ((v - minV) / (maxV - minV)) * priceH;
      const zeroY = sy(0);
      const stroke = (pctNum ?? 0) >= 0 ? "var(--up)" : "var(--down)";
      const linePath = entries.map((e, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(Number(e[1])).toFixed(1)}`).join(" ");
      const areaPath = `${linePath} L${sx(entries.length - 1).toFixed(1)},${(pt + priceH).toFixed(1)} L${pl},${(pt + priceH).toFixed(1)} Z`;

      const intraPrices = vals.map(v => 100 * (1 + v / 100));
      const intraVols = Charts.align5mVolsToIntraday(entries, kmap["5m"], tradeDate);
      const hasRealVol = !!(kmap["5m"] && kmap["5m"].length);
      const isUpArr = vals.map((v, i) => (i === 0 ? v >= 0 : v >= vals[i - 1]));
      const stacked = Charts.renderStackedSubPanels({
        allCloses: intraPrices, allHighs: intraPrices, allLows: intraPrices, allVols: intraVols, isUpArr,
        visStart: 0, visLen: entries.length, pl, pr, cw, W,
        startTop, volH, macdH, kdjH, gapH,
        xMode: "point",
        volUnit: hasRealVol ? "亿" : "",
      });

      let tLabels = "";
      entries.forEach((e, i) => {
        if (i === 0 || i === entries.length - 1 || i === Math.floor(entries.length / 2)) {
          tLabels += `<text x="${sx(i).toFixed(1)}" y="${H - 4}" text-anchor="${i === 0 ? 'start' : i === entries.length - 1 ? 'end' : 'middle'}" fill="var(--text-dim)" font-size="9.5">${e[0]}</text>`;
        }
      });

      const hiV = Math.max(...vals), loV = Math.min(...vals), opV = vals[0];
      defaultReadout = `收盘 <span class="${pctCls}">${pctStr}</span>`;
      chartBody = `
        <div class="lhc-chart-legend">
          <span>当日分时 (${entries.length}点)</span>
          <span class="lhc-live-readout" id="ihcLiveReadout">${defaultReadout}</span>
        </div>
        <svg class="ihc-chart-svg" viewBox="0 0 ${W} ${H}" data-w="${W}" data-pl="${pl}" data-pr="${pr}" data-pt="${pt}" data-ph="${priceH}" data-pb="${stacked.bottomY}" data-minv="${minV}" data-maxv="${maxV}">
          <line x1="${pl}" y1="${zeroY.toFixed(1)}" x2="${W - pr}" y2="${zeroY.toFixed(1)}" stroke="var(--text-dim)" stroke-dasharray="3,2" stroke-opacity="0.65"/>
          <line x1="${pl}" y1="${pt + priceH}" x2="${W - pr}" y2="${pt + priceH}" stroke="var(--border)" stroke-dasharray="2,2" stroke-opacity="0.6"/>
          <text x="${pl - 4}" y="${pt + 8}" text-anchor="end" fill="var(--up)" font-size="9.5">${maxV >= 0 ? '+' : ''}${maxV.toFixed(2)}%</text>
          <text x="${pl - 4}" y="${(zeroY + 3).toFixed(1)}" text-anchor="end" fill="var(--text-dim)" font-size="9.5">0%</text>
          <text x="${pl - 4}" y="${pt + priceH}" text-anchor="end" fill="var(--down)" font-size="9.5">${minV >= 0 ? '+' : ''}${minV.toFixed(2)}%</text>
          <path d="${areaPath}" fill="${stroke}" fill-opacity="0.10"/>
          <path d="${linePath}" fill="none" stroke="${stroke}" stroke-width="1.9"/>
          ${stacked.svg}
          ${tLabels}
          ${Charts.crosshairGroupHtml(stroke, { rPrice: 3.3, rVwap: 0, strokeWidth: 1.3 })}
        </svg>
      `;
      kvHtml = `
        <div class="lhc-kv"><div class="lhc-kv-k">开盘涨跌</div><div class="lhc-kv-v">${opV >= 0 ? '+' : ''}${opV.toFixed(2)}%</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">最高 / 最低</div><div class="lhc-kv-v">${hiV >= 0 ? '+' : ''}${hiV.toFixed(2)}% / ${loV >= 0 ? '+' : ''}${loV.toFixed(2)}%</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">成交额 / 较昨</div><div class="lhc-kv-v">${amtStr} · ${deltaHtml}</div></div>
      `;
    } else if (kmap[tab] && kmap[tab].length >= 2) {
      const allBars = kmap[tab];
      const tfName = (tfDefs.find(t => t.key === tab) || {}).label || tab;
      const kRes = Charts.renderKlinePanelHtml({
        allBars,
        tab,
        tfLabel: tfName,
        offset: tfOffset || 0,
        winSize: 64,
        priceDecimals: 0,
        volUnit: "亿",
        svgClass: "ihc-chart-svg ihc-kline-svg",
        hitClass: "ihc-daily-hit",
        readoutId: "ihcLiveReadout",
        W, H: 388, pl, pr, pt, priceH, gapH, volH, macdH, kdjH,
      });
      defaultReadout = kRes.defaultReadout;
      chartBody = kRes.html;
      kvHtml = `
        <div class="lhc-kv"><div class="lhc-kv-k">视窗最高点</div><div class="lhc-kv-v">${Math.max(...kRes.highs).toFixed(2)}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">视窗最低点</div><div class="lhc-kv-v">${Math.min(...kRes.lows).toFixed(2)}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">视窗涨跌幅</div><div class="lhc-kv-v"><span class="${kRes.chgSpanPct >= 0 ? 'up' : 'down'}">${kRes.chgSpanPct >= 0 ? '+' : ''}${kRes.chgSpanPct.toFixed(2)}%</span></div></div>
      `;
    }

    const isThs = /^ths(\d+)$/i.test(String(sym || ""));
    const thsMatch = String(sym || "").match(/^ths(\d+)$/i);
    const quoteHref = /^s[hz]\d{6}$/i.test(String(sym || ""))
      ? `https://quote.eastmoney.com/zs${String(sym).slice(2)}.html`
      : (thsMatch ? `https://q.10jqka.com.cn/gn/detail/code/${thsMatch[1]}/` : "");
    const quoteLabel = isThs ? "同花顺行情 ↗" : "东财行情 ↗";

    return `
      <div class="ihc-head">
        <div class="ihc-title-row">
          <span class="ihc-name">${label}</span>
          <span class="ihc-code">${sym}</span>
          ${quoteHref ? `<a class="ihc-em-link" href="${quoteHref}" target="_blank" rel="noopener noreferrer" title="查看完整K线行情">${quoteLabel}</a>` : ""}
        </div>
        <div class="lhc-price-wrap">
          <span class="lhc-pct ${pctCls}">${pctStr}</span>
          <span class="lhc-close">${closeStr}</span>
          <button type="button" class="ihc-close-btn" id="ihcCloseBtn" title="关闭悬浮图">✕</button>
        </div>
      </div>
      <div class="ihc-tabs">
        ${tfDefs.map(t => `<button type="button" class="ihc-tab ${tab === t.key ? 'active' : ''}" data-ihc-tab="${t.key}" ${t.has ? "" : "disabled"}>${t.label}</button>`).join("")}
      </div>
      <div class="lhc-chart-box">${chartBody}</div>
      ${kvHtml ? `<div class="lhc-kv-grid">${kvHtml}</div>` : ""}
      <div class="lhc-foot">
        <span>各副图内实时显示对应量能 / MACD / KDJ</span>
        <span>点击卡片可固定 · 点击✕或空白收起</span>
      </div>
    `;
  }

  let indexDwellTimer = null;
  let indexHideTimer = null;
  let indexPinnedByClick = false;
  function cancelIndexHoverTimers() {
    if (indexDwellTimer) { clearTimeout(indexDwellTimer); indexDwellTimer = null; }
    if (indexHideTimer) { clearTimeout(indexHideTimer); indexHideTimer = null; }
  }
  function hideIndexHoverCard() {
    cancelIndexHoverTimers();
    indexPinnedByClick = false;
    const card = document.getElementById("indexHoverCard");
    if (card) card.style.display = "none";
  }

  function bindIndexMiniHover(idxSparklines, indexSummary, indexHistory, tradeDate) {
    const sparkTooltip = App.dom.sparkTooltip;
    const cardEl = document.getElementById("indexHoverCard");
    if (!sparkTooltip || !idxSparklines) return;

    const getKlineMap = (sym) => {
      const fb = (indexHistory && indexHistory[sym]) || [];
      return {
        "5m": App.data.getIndexTfBars(sym, "5m", tradeDate, fb),
        "15m": App.data.getIndexTfBars(sym, "15m", tradeDate, fb),
        "60m": App.data.getIndexTfBars(sym, "60m", tradeDate, fb),
        daily: App.data.getIndexTfBars(sym, "daily", tradeDate, fb),
        weekly: App.data.getIndexTfBars(sym, "weekly", tradeDate, fb),
        monthly: App.data.getIndexTfBars(sym, "monthly", tradeDate, fb),
      };
    };

    const tfOffsets = {};
    let isDraggingMini = false;
    let suppressNextMiniClick = false;

    if (cardEl) {
      cardEl.onmouseenter = () => { if (indexHideTimer) { clearTimeout(indexHideTimer); indexHideTimer = null; } };
      cardEl.onmouseleave = () => { if (!indexPinnedByClick) hideIndexHoverCard(); };
    }
    if (typeof document !== "undefined" && document.addEventListener && !App._boundIndexOutsideDismiss) {
      App._boundIndexOutsideDismiss = true;
      document.addEventListener("click", (e) => {
        if (!indexPinnedByClick) return;
        const card = document.getElementById("indexHoverCard");
        if (!card || card.style.display === "none") return;
        const t = e && e.target;
        if (t && card.contains && card.contains(t)) return;
        if (t && t.closest && t.closest(".idx-mini-item[data-idx-sym]")) return;
        hideIndexHoverCard();
      });
      document.addEventListener("keydown", (e) => {
        if (e && e.key === "Escape") hideIndexHoverCard();
      });
    }

    const renderFloatingIndexCard = (el, sym, label, tab) => {
      if (!cardEl) return;
      const seriesMap = idxSparklines[sym] || {};
      const summary = (indexSummary && indexSummary[sym]) || {};
      const kmap = getKlineMap(sym);
      if ((!kmap["5m"] || kmap["5m"].length < 2) && Object.keys(seriesMap).length >= 4) {
        const ents = Object.entries(seriesMap).sort((a, b) => a[0].localeCompare(b[0]));
        const baseC = (summary.close && summary.pct_chg !== undefined)
          ? Number(summary.close) / (1 + Number(summary.pct_chg) / 100)
          : 100;
        kmap["5m"] = Charts.resampleEntriesTo5mBars(ents, baseC);
      }
      const offKey = `${sym}:${tab}`;
      cardEl.innerHTML = renderIndexHoverCardContent(sym, label, seriesMap, summary, kmap, tab, tfOffsets[offKey] || 0, tradeDate);
      cardEl.style.display = "block";
      App.ui.positionFloatingCard(cardEl, el, 780, 720);

      const closeBtn = cardEl.querySelector("#ihcCloseBtn");
      if (closeBtn) {
        closeBtn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          hideIndexHoverCard();
        };
      }
      cardEl.querySelectorAll("[data-ihc-tab]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          if (btn.disabled) return;
          renderFloatingIndexCard(el, sym, label, btn.getAttribute("data-ihc-tab"));
        };
      });

      const readout = cardEl.querySelector("#ihcLiveReadout");
      const defaultReadout = readout ? readout.innerHTML : "";
      const entries = Object.entries(seriesMap).sort((a, b) => a[0].localeCompare(b[0]));
      const chartSvg = cardEl.querySelector(".ihc-chart-svg");
      if (chartSvg && tab === "intraday" && entries.length >= 2) {
        const fakeIp = { sparkline: entries.map(([t, v]) => [Number(v), Number(v), t]) };
        const intraCloses = entries.map(e => 100 * (1 + Number(e[1]) / 100));
        const intraInd = Charts.calcSeriesIndicators(intraCloses);
        const intraVols = Charts.align5mVolsToIntraday(entries, kmap["5m"], tradeDate);
        const hasRealVol = !!(kmap["5m"] && kmap["5m"].length);
        chartSvg.onmousemove = (e) => {
          const info = App.ui.updateIntradayCrosshair(chartSvg, e.clientX, fakeIp, null);
          if (!info) return;
          const v = Number(info.pt[0]);
          if (readout) readout.innerHTML = `<b>${info.hhmm}</b> <span class="${v >= 0 ? 'up' : 'down'}">${v >= 0 ? '+' : ''}${v.toFixed(2)}%</span>`;
          const volV = intraVols[info.idx];
          const volTxt = (hasRealVol && volV > 0) ? `${Number(volV).toFixed(1)}亿` : (volV > 0 ? String(Math.round(volV)) : "-");
          App.ui.updateSubPanelReadouts(chartSvg, intraInd, info.idx, volTxt);
        };
        chartSvg.onmouseleave = () => {
          App.ui.hideIntradayCrosshair(chartSvg);
          App.ui.resetSubPanelReadouts(chartSvg);
          if (readout) readout.innerHTML = defaultReadout;
        };
      } else if (tab !== "intraday" && kmap[tab] && kmap[tab].length >= 2) {
        Charts.bindKlinePanelInteractions({
          containerEl: cardEl,
          chartSvg,
          bars: kmap[tab],
          tab,
          winSize: 64,
          priceDecimals: 0,
          volUnit: "亿",
          hitSelector: ".ihc-daily-hit[data-vis-idx]",
          readoutEl: readout,
          defaultReadout,
          offsetMap: tfOffsets,
          offKey,
          onRedraw: () => renderFloatingIndexCard(el, sym, label, tab),
        });
      }
    };

    document.querySelectorAll(".idx-mini-item[data-idx-sym]").forEach(el => {
      const sym = el.getAttribute("data-idx-sym");
      const label = el.getAttribute("data-idx-label") || sym;
      const entries = idxSparklines[sym] ? Object.entries(idxSparklines[sym]).sort((a, b) => a[0].localeCompare(b[0])) : [];
      const fb = (indexHistory && indexHistory[sym]) || [];
      const dailyBars = App.data.getIndexTfBars(sym, "daily", tradeDate, fb);
      const klineWrap = el.querySelector ? el.querySelector(".idx-mini-kline-wrap") : null;

      const updateMiniOffset = (nextOff) => {
        if (dailyBars.length <= 32) return;
        const win = Charts.getMiniKlineWindow(dailyBars, nextOff, 32);
        App.state.miniKlineOffsets[sym] = win.off;
        if (klineWrap) klineWrap.innerHTML = renderMiniKlineSvg(dailyBars, win.off);
      };

      if (klineWrap && dailyBars.length > 32) {
        klineWrap.onmousedown = (e) => {
          if (!e || e.button !== 0) return;
          if (e.preventDefault) e.preventDefault();
          if (e.stopPropagation) e.stopPropagation();
          cancelIndexHoverTimers();
          sparkTooltip.style.display = "none";
          isDraggingMini = true;
          let movedPx = 0;
          const startX = e.clientX;
          const startOff = App.state.miniKlineOffsets[sym] || 0;
          const rectW = (klineWrap.getBoundingClientRect && klineWrap.getBoundingClientRect().width) || 180;
          const pxPerBar = Math.max(4, rectW / 32);
          if (klineWrap.classList) klineWrap.classList.add("dragging");

          const onMove = (me) => {
            movedPx = Math.max(movedPx, Math.abs(me.clientX - startX));
            const deltaBars = Math.round((me.clientX - startX) / pxPerBar);
            updateMiniOffset(startOff + deltaBars);
          };
          const onUp = () => {
            isDraggingMini = false;
            if (movedPx >= 3) {
              suppressNextMiniClick = true;
              setTimeout(() => { suppressNextMiniClick = false; }, 120);
            }
            if (klineWrap.classList) klineWrap.classList.remove("dragging");
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
          };
          if (typeof window.addEventListener === "function") {
            window.addEventListener("mousemove", onMove);
            window.addEventListener("mouseup", onUp);
          }
        };

        klineWrap.onwheel = (e) => {
          const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : (e.shiftKey ? e.deltaY : 0);
          if (!delta) return;
          if (e.preventDefault) e.preventDefault();
          cancelIndexHoverTimers();
          const curOff = App.state.miniKlineOffsets[sym] || 0;
          const step = delta > 0 ? -3 : 3;
          updateMiniOffset(curOff + step);
        };
      }

      el.onclick = (e) => {
        if (suppressNextMiniClick || isDraggingMini) {
          suppressNextMiniClick = false;
          return;
        }
        if (e && e.stopPropagation) e.stopPropagation();
        cancelIndexHoverTimers();
        sparkTooltip.style.display = "none";
        indexPinnedByClick = true;
        renderFloatingIndexCard(el, sym, label, entries.length >= 2 ? "intraday" : "daily");
      };

      el.onmouseenter = () => {
        if (isDraggingMini || indexPinnedByClick) return;
        if (indexHideTimer) { clearTimeout(indexHideTimer); indexHideTimer = null; }
        if (indexDwellTimer) clearTimeout(indexDwellTimer);
        indexDwellTimer = setTimeout(() => {
          if (isDraggingMini) return;
          sparkTooltip.style.display = "none";
          indexPinnedByClick = false;
          renderFloatingIndexCard(el, sym, label, entries.length >= 2 ? "intraday" : "daily");
        }, 500);
      };

      el.onmousemove = (e) => {
        if (isDraggingMini) return;
        const rect = typeof el.getBoundingClientRect === "function" ? el.getBoundingClientRect() : null;
        if (!rect || rect.width <= 0) return;
        const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        if (dailyBars.length >= 2) {
          const win = Charts.getMiniKlineWindow(dailyBars, App.state.miniKlineOffsets[sym] || 0, 32);
          const idx = Math.min(win.vis.length - 1, Math.max(0, Math.round(ratio * (win.vis.length - 1))));
          const d = win.vis[idx];
          const p = d.p !== null && d.p !== undefined ? Number(d.p) : null;
          const pTxt = p !== null ? ` <span class="${p >= 0 ? 'up' : 'down'}">${p >= 0 ? '+' : ''}${p.toFixed(2)}%</span>` : "";
          sparkTooltip.innerHTML = `<b>${label}</b> ${String(d.t).slice(5)} ｜ 收<b>${Number(d.c).toFixed(2)}</b>${pTxt} <span class="muted">· 拖动平移 · 点击或悬停500ms打开</span>`;
        } else if (entries.length >= 2) {
          const idx = Math.min(entries.length - 1, Math.max(0, Math.round(ratio * (entries.length - 1))));
          const [hhmm, val] = entries[idx];
          sparkTooltip.innerHTML = `<b>${label}</b> ${hhmm} ｜ <span class="${val >= 0 ? 'up' : 'down'}">${val >= 0 ? '+' : ''}${Number(val).toFixed(2)}%</span> <span class="muted">· 点击或悬停500ms打开</span>`;
        } else {
          return;
        }
        sparkTooltip.style.display = "block";
        sparkTooltip.style.left = `${Math.min(e.clientX + 12, (window.innerWidth || 1200) - 340)}px`;
        sparkTooltip.style.top = `${Math.max(8, e.clientY - 34)}px`;
      };

      el.onmouseleave = () => {
        sparkTooltip.style.display = "none";
        if (indexDwellTimer) { clearTimeout(indexDwellTimer); indexDwellTimer = null; }
        if (!indexPinnedByClick) {
          indexHideTimer = setTimeout(hideIndexHoverCard, 150);
        }
      };
    });
  }

  function bindSeriesHover(series) {
    const sparkTooltip = App.dom.sparkTooltip;
    const viewSeries = (series || []).slice(-30);
    if (!sparkTooltip || !viewSeries.length) return;
    document.querySelectorAll(".series-hit[data-series-idx]").forEach(el => {
      const idx = Number(el.getAttribute("data-series-idx"));
      const d = viewSeries[idx];
      if (!d) return;
      const showTip = (e) => {
        sparkTooltip.innerHTML =
          `<b>${d.trade_date}</b> ｜ 涨停 <span class="up">${d.zt_count}</span> 家 ｜ 跌停 <span class="down">${d.dt_count}</span> 家` +
          ` ｜ 最高 <b>${d.max_lb}板</b> ｜ 连板 <span style="color:var(--warn)">${d.multi_lb_count ?? "-"}</span> 家 ｜ 温度 <span style="color:var(--warn)">${d.score ?? "-"}</span>`;
        sparkTooltip.style.display = "block";
        const cx = (e && e.clientX) || 200;
        const cy = (e && e.clientY) || 200;
        sparkTooltip.style.left = `${Math.min(cx + 12, (window.innerWidth || 1200) - 420)}px`;
        sparkTooltip.style.top = `${Math.max(8, cy - 38)}px`;
      };
      el.onmousemove = showTip;
      el.onmouseenter = showTip;
      el.onmouseleave = () => { sparkTooltip.style.display = "none"; };
    });
  }

  App.sections.renderOverview = function (D) {
    const { fmtDelta, stageClass, fmtPct } = App.utils;
    const ms = D.market_sentiment;
    const m = ms.metrics;
    const adv = D.position_advice || {};
    const deltas = ms.deltas || {};
    const idxSum = D.index_summary || {};
    const idxSparks = D.index_sparklines || {};
    const idxHist = D.index_history || {};
    const getDailyBars = (sym) => App.data.getIndexTfBars(sym, "daily", D.trade_date, idxHist[sym]);
    const getMiniOff = (sym) => (App.state.miniKlineOffsets && App.state.miniKlineOffsets[sym]) || 0;
    const amt30Series = (D.market_series || [])
      .filter(d => d.sh_sz_amount_yi !== null && d.sh_sz_amount_yi !== undefined && Number(d.sh_sz_amount_yi) > 0)
      .slice(-30);
    const amtAvg30Fallback = amt30Series.length
      ? amt30Series.reduce((acc, d) => acc + Number(d.sh_sz_amount_yi), 0) / amt30Series.length
      : null;
    const amtAvg30 = (D.amt_avg_30_yi !== null && D.amt_avg_30_yi !== undefined)
      ? Number(D.amt_avg_30_yi)
      : amtAvg30Fallback;
    const amtAvgDiff = amtAvg30 !== null ? (Number(m.sh_sz_amount_yi || 0) - amtAvg30) : null;
    const amtAvgPct = (amtAvg30 && amtAvg30 > 0 && amtAvgDiff !== null) ? (amtAvgDiff / amtAvg30) * 100 : null;
    const amtDeltaNum = Number(m.amount_delta_yi || 0);
    const amtValueCls = amtDeltaNum >= 0 ? "up" : "down";
    const amtDeltaTxt = `${amtDeltaNum >= 0 ? "+" : ""}${amtDeltaNum.toFixed(0)}亿 (${m.amount_delta_pct >= 0 ? "+" : ""}${m.amount_delta_pct.toFixed(1)}%)`;
    const amtAvgTxt = amtAvgDiff !== null
      ? `${amtAvgDiff >= 0 ? "+" : ""}${amtAvgDiff.toFixed(0)}亿${amtAvgPct !== null ? ` (${amtAvgPct >= 0 ? "+" : ""}${amtAvgPct.toFixed(1)}%)` : ""}`
      : "";
    const szSum = idxSum.sz399001 || {};
    const microSum = idxSum.ths883418 || {};
    const scoreColorVar = ms.score >= 88
      ? "var(--temp-climax)"
      : ms.score >= 70
      ? "var(--temp-hot)"
      : ms.score >= 45
      ? "var(--temp-active)"
      : ms.score >= 20
      ? "var(--temp-slump)"
      : "var(--temp-ice)";

    const stageTone = stageToneClass(ms.stage);
    const isDefensive = /冰点|退潮/.test(ms.stage || "");
    const isSlump = /低迷/.test(ms.stage || "");
    const isAttack = /活跃|火热|发酵|启动/.test(ms.stage || "");
    const stanceText = adv.stance || (isDefensive ? "冰点防守" : isSlump ? "控仓观望" : isAttack ? "聚焦前排核心" : "高潮忌追高");

    const fmtThemeTag = (item) => {
      if (!item || !item.concept) return "";
      const stShort = String(item.stage || "").replace(/期$/, "");
      const metaParts = [];
      if (stShort) metaParts.push(stShort);
      if (item.zt_count !== undefined && item.zt_count !== null) metaParts.push(`${item.zt_count}家`);
      return metaParts.length
        ? `<b class="hl-entity">${item.concept}</b><span class="hl-meta">(${metaParts.join("·")})</span>`
        : `<b class="hl-entity">${item.concept}</b>`;
    };

    const allThemes = D.themes || [];
    const activeCluster = (D.clusters || []).find(c => c && c.concept && c.stage !== "退潮期" && Number(c.zt_count || 0) > 0) || null;
    const activeThemes = allThemes.filter(t => t && t.concept && t.stage !== "退潮期" && Number(t.zt_count || 0) > 0).slice(0, 2);
    const ebbNameSet = new Set();
    const ebbNames = [];
    const pushEbb = (nm) => {
      if (nm && !ebbNameSet.has(nm)) {
        ebbNameSet.add(nm);
        ebbNames.push(nm);
      }
    };
    allThemes.filter(t => t && t.stage === "退潮期").forEach(t => pushEbb(t.concept));
    (D.ebb_mainlines || []).forEach(e => pushEbb(e && e.concept));
    const ebbDisplay = ebbNames.slice(0, 3);

    const topLvl = (D.ladder && D.ladder.levels && D.ladder.levels.length) ? D.ladder.levels[0] : null;
    const topLeaders = topLvl && Array.isArray(topLvl.stocks)
      ? topLvl.stocks.map(s => s.name).filter(Boolean).slice(0, 2)
      : [];
    const maxLb = m.max_lb || (topLvl && topLvl.lb_days);

    const summaryClauses = [];
    const dirTags = [];
    if (activeCluster) dirTags.push(fmtThemeTag(activeCluster));
    activeThemes.forEach(t => {
      if (!activeCluster || t.concept !== activeCluster.concept) dirTags.push(fmtThemeTag(t));
    });
    if (dirTags.length) {
      const dirLabel = isDefensive ? "逆势方向仅剩" : isSlump ? "局部活跃" : isAttack ? "聚焦主线" : "活跃方向";
      summaryClauses.push(`${dirLabel} ${dirTags.slice(0, 3).join("、")}`);
    }
    if (maxLb !== null && maxLb !== undefined && Number(maxLb) > 0) {
      const leaderTxt = topLeaders.length
        ? `<b class="hl-entity">${topLeaders.join(" / ")}</b><span class="hl-meta">(${maxLb}板)</span>`
        : `<b class="hl-entity">${maxLb}板</b>`;
      if (isDefensive) {
        summaryClauses.push(`最高板 ${leaderTxt} 仅作情绪风向标`);
      } else if (isAttack) {
        summaryClauses.push(`盯紧最高板 ${leaderTxt} 弱转强承接`);
      } else {
        summaryClauses.push(`观察最高板 ${leaderTxt} 承接`);
      }
    }
    if (ebbDisplay.length) {
      summaryClauses.push(`规避退潮 <b class="hl-ebb">${ebbDisplay.join(" / ")}</b>`);
    }
    const avoidLine = adv.avoid_warning ? `${String(adv.avoid_warning).replace(/[。；\s]+$/, "")}` : "";
    const secondSentenceParts = [];
    if (summaryClauses.length) secondSentenceParts.push(`${summaryClauses.join("；")}。`);
    if (avoidLine) secondSentenceParts.push(`<span class="hl-avoid">${avoidLine}。</span>`);

    const posTxt = adv.max_total_position_pct !== undefined && adv.max_total_position_pct !== null
      ? `建议 总仓 ≤ ${adv.max_total_position_pct}%${adv.max_single_position_pct ? ` ｜ 单票 ≤ ${adv.max_single_position_pct}%` : ""}`
      : "";
    const diagPoints = [...(ms.reasons || []), ...(adv.risk_overrides || [])].map(highlightDiagText);

    const html = `
      <div class="section" id="sec-overview">
        <div class="section-head">
          <div class="section-title">一、大盘总览 ${Charts.renderHelpBtn(`${D.trade_date} 盘后大盘结论诊断、指数结构（日K缩略图左右占满且支持拖动）与量能对照、市场情绪及近20日连板高度演变；悬停 500ms 展开放大悬浮图（分时/5m/15m/60m/日/周/月，底部依次展示量能/MACD/KDJ）。`)}</div>
        </div>

        <div class="subhead" id="sub-conclusion">1.1 情绪结论与诊断</div>
        <div class="card diag-strip-card overview-conclusion-card ${stageTone}">
          <div class="conclusion-head">
            <b class="conclusion-verdict ${stageTone}">${stanceText}</b>
            ${posTxt ? `<span class="conclusion-pos-pill">${posTxt}</span>` : ""}
          </div>
          ${secondSentenceParts.length ? `<div class="conclusion-line">${secondSentenceParts.join(" ")}</div>` : ""}
          ${diagPoints.length ? `
            <ul class="diag-points">
              ${diagPoints.map(dp => `<li class="dp-${dp.polarity}">${dp.html}</li>`).join("")}
            </ul>
          ` : ""}
        </div>

        <div class="subhead" id="sub-index">1.2 指数结构（近30个交易日）</div>
        <div class="kpi-grid">
          <div class="card kpi-card">
            <div class="kpi-head-group">
              <div class="kpi-label">
                <span>沪深两市总成交额</span>
                <span class="tag">大盘指数对照</span>
              </div>
              <div class="amt-hero-row">
                <div class="amt-hero-left">
                  <div class="kpi-value"><span class="${amtValueCls}">${m.sh_sz_amount_yi.toFixed(0)}</span><span class="kpi-unit">亿</span></div>
                  <div class="amt-hero-sub"><span class="amt-lbl">较昨日成交量</span> <span class="amt-val ${amtValueCls}">${amtDeltaTxt}</span></div>
                  ${amtAvgDiff !== null ? `<div class="amt-hero-sub"><span class="amt-lbl">较30日均量能</span> <span class="amt-val ${amtAvgDiff >= 0 ? 'up' : 'down'}">${amtAvgTxt}</span></div>` : ""}
                </div>
                ${renderIndexMiniSpark(idxSparks.sh000001, m.sh_pct_chg, "sh000001", "上证指数", idxSum.sh000001, getDailyBars("sh000001"), getMiniOff("sh000001"), D.trade_date)}
              </div>
            </div>
            <div class="idx-mini-grid">
              ${renderIndexMiniSpark(idxSparks.sz399001, szSum.pct_chg ?? null, "sz399001", "深证成指", idxSum.sz399001, getDailyBars("sz399001"), getMiniOff("sz399001"), D.trade_date)}
              ${renderIndexMiniSpark(idxSparks.sz399006, m.cyb_pct_chg, "sz399006", "创业板指", idxSum.sz399006, getDailyBars("sz399006"), getMiniOff("sz399006"), D.trade_date)}
            </div>
          </div>

          <div class="card kpi-card">
            <div class="kpi-head-group">
              <div class="kpi-label"><span>市场中位数 & 平均股价涨幅</span><span class="tag">中小盘指数对照</span></div>
              <div class="amt-hero-row">
                <div class="amt-hero-left median-hero-left">
                  <div class="median-item">
                    <span class="kpi-dual-lbl">中位数涨幅</span>
                    <div class="kpi-value median-val">${m.market_median_pct !== null && m.market_median_pct !== undefined ? fmtPct(m.market_median_pct) : '<span class="muted">-</span>'}</div>
                  </div>
                  <div class="median-item">
                    <span class="kpi-dual-lbl">平均股价涨幅</span>
                    <div class="kpi-value median-val">${m.market_avg_pct !== null && m.market_avg_pct !== undefined ? fmtPct(m.market_avg_pct) : '<span class="muted">-</span>'}</div>
                  </div>
                </div>
                ${renderIndexMiniSpark(idxSparks.ths883418, microSum.pct_chg ?? null, "ths883418", "微盘股 (883418)", idxSum.ths883418, getDailyBars("ths883418"), getMiniOff("ths883418"), D.trade_date)}
              </div>
            </div>
            <div class="idx-mini-grid">
              ${renderIndexMiniSpark(idxSparks.sh000852, m.csi1000_pct_chg, "sh000852", "中证1000", idxSum.sh000852, getDailyBars("sh000852"), getMiniOff("sh000852"), D.trade_date)}
              ${renderIndexMiniSpark(idxSparks.sz399303, m.small_cap_pct_chg, "sz399303", "国证2000 (小盘)", idxSum.sz399303, getDailyBars("sz399303"), getMiniOff("sz399303"), D.trade_date)}
            </div>
          </div>
        </div>

        <div class="subhead" id="sub-emotion">1.3 市场情绪与短线连板高度</div>
        <div class="kpi-grid">
          <div class="card kpi-card">
            <div class="kpi-head-group">
              <div class="kpi-label"><span>涨停 / 跌停生态</span><span class="tag">涨跌幅区间分布</span></div>
              <div class="kpi-value">
                涨停 <span class="up">${m.zt_count}</span> ${fmtDelta(deltas.zt_delta, "家")}
                <span class="kpi-sep">｜</span>
                跌停 <span class="down">${m.dt_count}</span> ${fmtDelta(deltas.dt_delta, "家", true)}
              </div>
            </div>
            ${renderReturnDistBars(m.return_dist, m.up_count, m.down_count, m.flat_count)}
          </div>

          <div class="card kpi-card">
            <div class="kpi-head-group">
              <div class="kpi-label"><span>全市场情绪温度</span><span class="tag">短线情绪与连板</span></div>
              <div class="kpi-value temp-hero-val" style="color:${scoreColorVar}">
                <span>${ms.score}<span class="kpi-unit">/ 100</span></span>
                <span class="badge ${stageClass(ms.stage)}">${ms.stage}</span>
                ${fmtDelta(deltas.score_delta, "分")}
              </div>
              ${renderScoreSparkChart(D.market_series, D.trade_date, scoreColorVar) || `<div class="progress-track"><div class="progress-fill" style="width:${ms.score}%;background:${scoreColorVar}"></div></div>`}
            </div>
            <div class="temp-sub-grid">
              <div class="temp-kv">
                <span class="temp-kv-k">最高连板</span>
                <span class="temp-kv-v">${m.max_lb}板</span>
                <span class="temp-kv-d">${fmtDelta(deltas.max_lb_delta, "板") || "-"}</span>
              </div>
              <div class="temp-kv">
                <span class="temp-kv-k">昨涨停均溢价</span>
                <span class="temp-kv-v">${fmtPct(m.prev_zt_avg_pct)}</span>
                <span class="temp-kv-d">${fmtDelta(deltas.prev_zt_avg_delta_pct, "%") || "-"}</span>
              </div>
              <div class="temp-kv">
                <span class="temp-kv-k">一进二晋级率</span>
                <span class="temp-kv-v">${m.promo_rate_1to2_pct.toFixed(1)}%</span>
                <span class="temp-kv-d">${fmtDelta(deltas.promo_1to2_delta_pct, "%") || `高位 ${m.promo_rate_high_pct.toFixed(1)}%`}</span>
              </div>
            </div>
          </div>
        </div>
        ${renderSeriesCharts(D.market_series, D.trade_date)}
      </div>
    `;

    return { html };
  };

  Object.assign(Charts, {
    renderSeriesCharts,
    renderReturnDistBars,
    renderMiniKlineSvg,
    renderIndexMiniSpark,
    renderIndexHoverCardContent,
  });
  App.interactions.bindIndexMiniHover = bindIndexMiniHover;
  App.interactions.bindSeriesHover = bindSeriesHover;
})();
