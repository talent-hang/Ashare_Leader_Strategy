/* 第四部分：题材内多股分时联动叠加图与上涨顺序时间轴 */
(function () {
  const App = window.ReviewApp;

  const OVERLAY_PALETTE = [
    "#ef4444", "#f59e0b", "#3b82f6", "#10b981",
    "#a855f7", "#06b6d4", "#ec4899", "#84cc16",
  ];

  function _hhmmToTradeMin(hhmm) {
    const s = String(hhmm || "").trim();
    const parts = s.split(":");
    if (parts.length < 2) return null;
    const h = Number(parts[0]), m = Number(parts[1]);
    if (Number.isNaN(h) || Number.isNaN(m)) return null;
    const tot = h * 60 + m;
    if (tot <= 690) return Math.max(0, Math.min(120, tot - 570));
    if (tot < 780) return 120;
    return Math.max(120, Math.min(240, 120 + (tot - 780)));
  }

  function _tradeMinToHhmm(tMin) {
    const v = Math.max(0, Math.min(240, Math.round(tMin)));
    const tot = v <= 120 ? (570 + v) : (780 + (v - 120));
    return `${String(Math.floor(tot / 60)).padStart(2, "0")}:${String(tot % 60).padStart(2, "0")}`;
  }

  function _launchTimeHhmm(c, ip) {
    const ft = ip && ip.first_touch_time && ip.first_touch_time !== "-" ? String(ip.first_touch_time).slice(0, 5) : "";
    const sf = c && c.seal_fmt && c.seal_fmt !== "-" ? String(c.seal_fmt).slice(0, 5) : "";
    if (sf && ft) return sf < ft ? sf : ft;
    return sf || ft || "15:00";
  }

  function _pickDefaultOverlayCodes(sortedCards, maxN = 5) {
    const rolePrio = { "连板总龙头": 0, "趋势中军": 1, "日内先锋": 2, "补涨龙头": 3, "梯队涨停": 4 };
    const chosen = [];
    const chosenSet = new Set();
    // 1. 先各角色挑 1 只代表（覆盖总龙头 / 中军 / 先锋 / 补涨的梯度对比）
    ["连板总龙头", "趋势中军", "日内先锋", "补涨龙头"].forEach(roleName => {
      if (chosen.length >= maxN) return;
      const hit = sortedCards.find(c => c.role === roleName && !chosenSet.has(c.code));
      if (hit) {
        chosen.push(hit.code);
        chosenSet.add(hit.code);
      }
    });
    // 2. 剩余名额按时间先手排序补齐
    for (const c of sortedCards) {
      if (chosen.length >= maxN) break;
      if (!chosenSet.has(c.code)) {
        chosen.push(c.code);
        chosenSet.add(c.code);
      }
    }
    return chosen;
  }

  const OVERLAY_TIME_WINDOWS = {
    all: {
      label: "全天",
      tStart: 0,
      tEnd: 240,
      ticks: [
        { m: 0, lbl: "09:30" },
        { m: 60, lbl: "10:30" },
        { m: 120, lbl: "11:30/13:00" },
        { m: 180, lbl: "14:00" },
        { m: 240, lbl: "15:00" },
      ],
    },
    open60: {
      label: "早盘1h",
      tStart: 0,
      tEnd: 60,
      ticks: [
        { m: 0, lbl: "09:30" },
        { m: 15, lbl: "09:45" },
        { m: 30, lbl: "10:00" },
        { m: 45, lbl: "10:15" },
        { m: 60, lbl: "10:30" },
      ],
    },
    am: {
      label: "上午",
      tStart: 0,
      tEnd: 120,
      ticks: [
        { m: 0, lbl: "09:30" },
        { m: 30, lbl: "10:00" },
        { m: 60, lbl: "10:30" },
        { m: 90, lbl: "11:00" },
        { m: 120, lbl: "11:30" },
      ],
    },
    pm: {
      label: "午后",
      tStart: 120,
      tEnd: 240,
      ticks: [
        { m: 120, lbl: "13:00" },
        { m: 150, lbl: "13:30" },
        { m: 180, lbl: "14:00" },
        { m: 210, lbl: "14:30" },
        { m: 240, lbl: "15:00" },
      ],
    },
  };

  const BENCH_META = {
    sh000001: { label: "上证基准", shortName: "上证指数" },
    sz399006: { label: "创业板基准", shortName: "创业板指" },
  };

  function _pickPresetOverlayCodes(ordered, preset) {
    if (preset === "early8") {
      return ordered.slice(0, 8).map(c => c.code);
    }
    if (preset === "bigAmt") {
      return [...ordered]
        .sort((a, b) => (Number(b.amount_yi || 0) - Number(a.amount_yi || 0)) || ((b.lb_days || 0) - (a.lb_days || 0)))
        .slice(0, 5)
        .map(c => c.code);
    }
    if (preset === "highLb") {
      return [...ordered]
        .sort((a, b) => ((b.lb_days || 0) - (a.lb_days || 0)) || (Number(b.amount_yi || 0) - Number(a.amount_yi || 0)))
        .slice(0, 5)
        .map(c => c.code);
    }
    return _pickDefaultOverlayCodes(ordered, 5);
  }

  function renderThemeLinkagePanel(cards, intradayMap, indexSparklines, D) {
    const withSpark = (cards || []).filter(c => {
      const ip = intradayMap[c.code];
      return ip && Array.isArray(ip.sparkline) && ip.sparkline.length >= 2;
    });
    if (withSpark.length < 2) return { html: "", ordered: [], selectedCards: [], colorMap: {} };

    const ordered = [...withSpark].sort((a, b) => {
      const ta = _launchTimeHhmm(a, intradayMap[a.code]);
      const tb = _launchTimeHhmm(b, intradayMap[b.code]);
      if (ta !== tb) return ta.localeCompare(tb);
      if ((b.lb_days || 0) !== (a.lb_days || 0)) return (b.lb_days || 0) - (a.lb_days || 0);
      return (b.pct_chg || 0) - (a.pct_chg || 0);
    });

    const preset = App.state.overlayPreset || "top5";
    const validSet = new Set(ordered.map(c => c.code));
    let selectedCodes = null;
    if (preset === "custom" && Array.isArray(App.state.overlaySelectedCodes)) {
      selectedCodes = App.state.overlaySelectedCodes.filter(code => validSet.has(code));
    } else if (preset !== "custom") {
      selectedCodes = _pickPresetOverlayCodes(ordered, preset);
    }
    if (!selectedCodes || !selectedCodes.length) {
      selectedCodes = _pickDefaultOverlayCodes(ordered, 5);
    }

    const colorMap = {};
    selectedCodes.forEach((code, idx) => {
      colorMap[code] = OVERLAY_PALETTE[idx % OVERLAY_PALETTE.length];
    });

    const selectedCards = selectedCodes
      .map(code => ordered.find(c => c.code === code))
      .filter(Boolean);

    const winKey = OVERLAY_TIME_WINDOWS[App.state.overlayTimeWindow] ? App.state.overlayTimeWindow : "all";
    const winCfg = OVERLAY_TIME_WINDOWS[winKey];
    const tWinStart = winCfg.tStart;
    const tWinEnd = winCfg.tEnd;
    const tWinSpan = Math.max(1, tWinEnd - tWinStart);

    const W = 680, H = 244, pl = 44, pr = 14, pt = 14, pb = 22;
    const cw = W - pl - pr, ch = H - pt - pb;
    const sx = (tMin) => pl + ((tMin - tWinStart) / tWinSpan) * cw;

    const allPcts = [0];
    selectedCards.forEach(c => {
      let hasInWin = false;
      intradayMap[c.code].sparkline.forEach(p => {
        const tm = _hhmmToTradeMin(p[2]);
        if (tm !== null && tm >= tWinStart && tm <= tWinEnd) {
          allPcts.push(Number(p[0] || 0));
          hasInWin = true;
        }
      });
      if (!hasInWin) {
        intradayMap[c.code].sparkline.forEach(p => allPcts.push(Number(p[0] || 0)));
      }
    });

    const benchSym = App.state.overlayBenchmark === undefined ? "sh000001" : App.state.overlayBenchmark;
    const refMap = (benchSym && indexSparklines && indexSparklines[benchSym]) || null;
    const refEntries = refMap ? Object.entries(refMap).sort((a, b) => a[0].localeCompare(b[0])) : [];
    if (refEntries.length >= 2) {
      refEntries.forEach(([hhmm, val]) => {
        const tm = _hhmmToTradeMin(hhmm);
        if (tm !== null && tm >= tWinStart && tm <= tWinEnd) {
          allPcts.push(Number(val || 0));
        }
      });
    }
    let minV = Math.min(...allPcts), maxV = Math.max(...allPcts);
    const span = Math.max(3.5, maxV - minV);
    minV -= span * 0.06;
    maxV += span * 0.08;
    const sy = (v) => pt + ch - ((v - minV) / (maxV - minV)) * ch;

    const ticks = [maxV, maxV / 2, 0, minV < -0.5 ? minV : null].filter(v => v !== null);
    const gridHtml = ticks.map(tv => {
      const y = sy(tv).toFixed(1);
      const isZero = Math.abs(tv) < 0.01;
      return `<line x1="${pl}" y1="${y}" x2="${W - pr}" y2="${y}" stroke="${isZero ? 'var(--text-dim)' : 'var(--border)'}" stroke-dasharray="${isZero ? '4,3' : '2,3'}" stroke-opacity="${isZero ? 0.65 : 0.45}"/>` +
        `<text x="${pl - 5}" y="${Number(y) + 3}" text-anchor="end" fill="${tv > 0.05 ? 'var(--up)' : tv < -0.05 ? 'var(--down)' : 'var(--text-dim)'}" font-size="9.5">${tv >= 0 ? '+' : ''}${tv.toFixed(1)}%</text>`;
    }).join("");

    const xAxisHtml = winCfg.ticks.map(xt => {
      const x = sx(xt.m).toFixed(1);
      return `<line x1="${x}" y1="${pt}" x2="${x}" y2="${pt + ch}" stroke="var(--border)" stroke-opacity="0.32" stroke-dasharray="2,3"/>` +
        `<text x="${x}" y="${H - 5}" text-anchor="middle" fill="var(--text-dim)" font-size="9.5">${xt.lbl}</text>`;
    }).join("");

    let refPathHtml = "";
    if (refEntries.length >= 2) {
      let rp = "";
      refEntries.forEach(([hhmm, val]) => {
        const tm = _hhmmToTradeMin(hhmm);
        if (tm === null) return;
        rp += `${rp ? "L" : "M"}${sx(tm).toFixed(1)},${sy(Number(val)).toFixed(1)} `;
      });
      if (rp) {
        refPathHtml = `<path d="${rp}" fill="none" stroke="var(--text-dim)" stroke-width="1.3" stroke-dasharray="4,3" stroke-opacity="0.78"/>`;
      }
    }

    const curvesHtml = selectedCards.map((c, idx) => {
      const ip = intradayMap[c.code];
      const color = colorMap[c.code];
      let d = "";
      ip.sparkline.forEach(p => {
        const tm = _hhmmToTradeMin(p[2]);
        if (tm === null) return;
        d += `${d ? "L" : "M"}${sx(tm).toFixed(1)},${sy(Number(p[0] || 0)).toFixed(1)} `;
      });
      const touchHhmm = _launchTimeHhmm(c, ip);
      const touchMin = _hhmmToTradeMin(touchHhmm);
      let touchDot = "";
      if (touchMin !== null && touchMin >= tWinStart && touchMin <= tWinEnd) {
        let bestPt = ip.sparkline[0];
        let bestDist = 999;
        ip.sparkline.forEach(p => {
          const pm = _hhmmToTradeMin(p[2]);
          if (pm !== null && Math.abs(pm - touchMin) < bestDist) {
            bestDist = Math.abs(pm - touchMin);
            bestPt = p;
          }
        });
        const tx = sx(touchMin).toFixed(1);
        const ty = sy(Number(bestPt[0] || 0)).toFixed(1);
        touchDot = `<circle cx="${tx}" cy="${ty}" r="3.6" fill="${color}" stroke="var(--bg-card)" stroke-width="1.2"/>`;
      }
      const sw = idx === 0 ? 2.3 : 1.75;
      return `<g class="ov-curve-group" data-ov-curve="${c.code}"><path d="${d}" fill="none" stroke="${color}" stroke-width="${sw}" stroke-opacity="0.92"/>${touchDot}</g>`;
    }).join("");

    const legendPills = selectedCards.map(c => {
      const color = colorMap[c.code];
      const tHhmm = _launchTimeHhmm(c, intradayMap[c.code]);
      return `<span class="ov-legend-item" data-ov-legend="${c.code}" data-open-stock="${c.code}" title="${c.role} · ${c.lb_days}板 · 启动 ${tHhmm} · 点击查看7周期交互图"><i class="ov-dot" style="background:${color}"></i><b>${c.name}</b><small>${tHhmm}</small></span>`;
    }).join("");

    const timelineRowsHtml = ordered.map((c, idx) => {
      const ip = intradayMap[c.code];
      const tHhmm = _launchTimeHhmm(c, ip);
      const tMin = _hhmmToTradeMin(tHhmm) ?? 0;
      const pctPos = Math.max(2, Math.min(98, (tMin / 240) * 100));
      const isChecked = !!colorMap[c.code];
      const color = colorMap[c.code] || "var(--text-dim)";
      const phaseTag = tMin <= 1 ? "竞价" : (tMin <= 20 ? "早盘先手" : (tMin <= 120 ? "上午发酵" : "午后联动"));
      const phaseCls = tMin <= 20 ? "tl-early" : (tMin <= 120 ? "tl-mid" : "tl-late");
      return `
        <div class="tl-row ${isChecked ? 'tl-selected' : ''}" data-tl-code="${c.code}">
          <button type="button" class="tl-check ${isChecked ? 'active' : ''}" data-overlay-toggle="${c.code}" style="--tl-col:${color}" title="${isChecked ? '点击从叠加图移除' : '点击加入叠加图'}">${isChecked ? '✓' : '+'}</button>
          <span class="tl-rank mono">#${idx + 1}</span>
          <span class="tl-time mono ${phaseCls}">${tHhmm}</span>
          <div class="tl-main">
            <div class="tl-name-row">
              <span class="tl-name clickable" data-open-stock="${c.code}" title="点击查看7周期交互图">${c.name}</span>
              <span class="tl-lb">${c.lb_days >= 2 ? c.lb_days + "板" : "首板"}</span>
              <span class="tl-role-txt">${c.role} · ${Number(c.amount_yi || 0).toFixed(1)}亿</span>
            </div>
            <div class="tl-bar-track" title="${phaseTag} · 成交 ${Number(c.amount_yi || 0).toFixed(1)}亿">
              <span class="tl-bar-marker" style="left:${pctPos.toFixed(1)}%;background:${isChecked ? color : 'var(--accent)'}"></span>
            </div>
          </div>
          <span class="tl-pct mono ${Number(c.pct_chg || 0) >= 0 ? 'up' : 'down'}">${Number(c.pct_chg || 0) >= 0 ? '+' : ''}${Number(c.pct_chg || 0).toFixed(1)}%</span>
        </div>
      `;
    }).join("");

    // 计算题材内联动节奏摘要（最早先手 / 最大成交中军 / 分时段梯度分布）
    const firstCard = ordered[0];
    const lastCard = ordered[ordered.length - 1];
    const firstTime = _launchTimeHhmm(firstCard, intradayMap[firstCard.code]);
    const lastTime = _launchTimeHhmm(lastCard, intradayMap[lastCard.code]);
    const maxAmtCard = [...ordered].sort((a, b) => Number(b.amount_yi || 0) - Number(a.amount_yi || 0))[0];
    let earlyCnt = 0, amCnt = 0, pmCnt = 0;
    ordered.forEach(c => {
      const m = _hhmmToTradeMin(_launchTimeHhmm(c, intradayMap[c.code])) ?? 0;
      if (m <= 20) earlyCnt++;
      else if (m <= 120) amCnt++;
      else pmCnt++;
    });

    const benchMeta = benchSym ? BENCH_META[benchSym] : null;
    const defaultStrip = `悬停左侧分时图可同步对比该分钟各股涨幅排序 · 实心圆点标示首触涨停时间点 · 点击图例可看7周期详情`;

    const html = `
      <div class="card linkage-card">
        <div class="linkage-head">
          <div class="linkage-title-wrap">
            <span class="linkage-title">题材内个股分时叠加与上涨顺序联动</span>
            <span class="muted" style="font-size:11.5px">共 ${ordered.length} 只带分时标的 · 已叠加 <b class="mono">${selectedCards.length}</b> 只</span>
          </div>
          <div class="linkage-toolbar">
            <div class="linkage-actions">
              <button type="button" class="hl-btn ${preset === 'top5' ? 'active' : ''}" data-overlay-preset="top5" title="自动选取总龙头/中军/先锋/补涨前5只">前5核心梯度</button>
              <button type="button" class="hl-btn ${preset === 'early8' ? 'active' : ''}" data-overlay-preset="early8" title="按启动先后叠加前8只">最早启动前8</button>
              <button type="button" class="hl-btn ${preset === 'bigAmt' ? 'active' : ''}" data-overlay-preset="bigAmt" title="按全天成交额排序叠加前5只中军标的">大额中军前5</button>
              <button type="button" class="hl-btn ${preset === 'highLb' ? 'active' : ''}" data-overlay-preset="highLb" title="按连板高度优先叠加前5只高标">高标梯队前5</button>
            </div>
            <span class="linkage-actions-sep"></span>
            <div class="linkage-actions">
              <button type="button" class="hl-btn ${benchSym === 'sh000001' ? 'active' : ''}" data-overlay-bench="sh000001" title="叠加/隐藏上证指数分时虚线对照">上证基准</button>
              <button type="button" class="hl-btn ${benchSym === 'sz399006' ? 'active' : ''}" data-overlay-bench="sz399006" title="叠加/隐藏创业板指分时虚线对照">创业板基准</button>
            </div>
          </div>
        </div>
        <div class="linkage-rhythm-bar">
          <div class="rhythm-chip clickable" data-open-stock="${firstCard.code}" title="点击查看最早先手股 7 周期交互图">
            <span class="rhythm-k">最早先手</span>
            <span class="rhythm-v"><span class="mono up">${firstTime}</span> ${firstCard.name} · ${firstCard.role}</span>
          </div>
          <div class="rhythm-chip clickable" data-open-stock="${maxAmtCard.code}" title="点击查看最大成交中军 7 周期交互图">
            <span class="rhythm-k">最大中军</span>
            <span class="rhythm-v">${maxAmtCard.name} <span class="mono">${Number(maxAmtCard.amount_yi || 0).toFixed(1)}亿</span></span>
          </div>
          <div class="rhythm-chip">
            <span class="rhythm-k">启动节奏</span>
            <span class="rhythm-v mono">先手${earlyCnt} / 上午${amCnt} / 午后${pmCnt}</span>
          </div>
          <div class="rhythm-chip">
            <span class="rhythm-k">扩散跨度</span>
            <span class="rhythm-v mono">${firstTime} → ${lastTime}</span>
          </div>
        </div>
        <div class="linkage-body">
          <div class="linkage-chart-col">
            <div class="ov-chart-top">
              <div class="ov-legend-bar">${legendPills}${benchMeta && refEntries.length >= 2 ? `<span class="ov-legend-item muted"><i class="ov-dot ov-dot-dash"></i>${benchMeta.shortName}</span>` : ""}</div>
              <div class="ov-win-group">
                ${Object.entries(OVERLAY_TIME_WINDOWS).map(([wk, wv]) =>
                  `<button type="button" class="ov-win-btn ${winKey === wk ? 'active' : ''}" data-overlay-win="${wk}">${wv.label}</button>`
                ).join("")}
              </div>
            </div>
            <div class="ov-readout-strip mono" id="ovReadoutStrip" data-default="${defaultStrip}">${defaultStrip}</div>
            <svg class="ov-svg" id="themeOverlaySvg" viewBox="0 0 ${W} ${H}" data-w="${W}" data-pl="${pl}" data-pr="${pr}" data-pt="${pt}" data-ch="${ch}" data-tmin-start="${tWinStart}" data-tmin-end="${tWinEnd}" data-bench-sym="${benchSym}" data-bench-name="${benchMeta ? benchMeta.shortName : ''}">
              <defs><clipPath id="ovPlotClip"><rect x="${pl}" y="${pt - 2}" width="${cw}" height="${ch + 4}"/></clipPath></defs>
              ${gridHtml}
              ${xAxisHtml}
              <g clip-path="url(#ovPlotClip)">
                ${refPathHtml}
                ${curvesHtml}
              </g>
              <line class="ch-line ov-vx" x1="0" y1="${pt}" x2="0" y2="${pt + ch}" style="display:none"/>
            </svg>
          </div>
          <div class="linkage-tl-col">
            <div class="tl-head">
              <span>上涨 / 封板时间顺序</span>
              <span class="muted">点击 ✓/+ 增减叠加 (${selectedCards.length}/8)</span>
            </div>
            <div class="tl-list">${timelineRowsHtml}</div>
          </div>
        </div>
      </div>
    `;
    return { html, ordered, selectedCards, colorMap, benchSym };
  }


  function bindLinkageInteractions(D, ctx, onOverlayUpdate) {
    const svg = document.getElementById("themeOverlaySvg");
    const readout = document.getElementById("ovReadoutStrip");
    const idxSparklines = (D && D.index_sparklines) || {};
    if (svg && readout) {
      const defTxt = readout.getAttribute("data-default") || "";
      const pl = Number(svg.getAttribute("data-pl") || 44);
      const pr = Number(svg.getAttribute("data-pr") || 14);
      const W = Number(svg.getAttribute("data-w") || 680);
      const tWinStart = Number(svg.getAttribute("data-tmin-start") || 0);
      const tWinEnd = Number(svg.getAttribute("data-tmin-end") || 240);
      const tWinSpan = Math.max(1, tWinEnd - tWinStart);
      const benchSym = svg.getAttribute("data-bench-sym") || "";
      const benchName = svg.getAttribute("data-bench-name") || "";
      const cw = Math.max(1, W - pl - pr);
      const vx = svg.querySelector ? svg.querySelector(".ov-vx") : null;
      const intradayMap = ctx.intradayMap || {};
      const selCodes = Array.from(svg.querySelectorAll ? svg.querySelectorAll("[data-ov-curve]") : [])
        .map(g => g.getAttribute("data-ov-curve"));
      const cardByCode = {};
      (ctx.filteredCards || []).forEach(c => { cardByCode[c.code] = c; });
      const legendColors = {};
      document.querySelectorAll("[data-ov-legend]").forEach(el => {
        const c = el.getAttribute("data-ov-legend");
        const dot = el.querySelector && el.querySelector(".ov-dot");
        if (c && dot && dot.style) legendColors[c] = dot.style.background;
      });
      const refEntries = (benchSym && idxSparklines[benchSym])
        ? Object.entries(idxSparklines[benchSym]).sort((a, b) => a[0].localeCompare(b[0]))
        : [];

      svg.onmousemove = (e) => {
        const rect = typeof svg.getBoundingClientRect === "function" ? svg.getBoundingClientRect() : null;
        if (!rect || rect.width <= 0) return;
        const relX = ((e.clientX - rect.left) / rect.width) * W;
        const ratio = Math.max(0, Math.min(1, (relX - pl) / cw));
        const tMin = tWinStart + ratio * tWinSpan;
        const xSvg = pl + ratio * cw;
        if (vx) {
          vx.setAttribute("x1", xSvg.toFixed(1));
          vx.setAttribute("x2", xSvg.toFixed(1));
          if (vx.style) vx.style.display = "block";
        }
        const rows = [];
        selCodes.forEach(code => {
          const ip = intradayMap[code];
          if (!ip || !ip.sparkline || !ip.sparkline.length) return;
          let best = ip.sparkline[0];
          let bestD = 999;
          ip.sparkline.forEach(p => {
            const pm = _hhmmToTradeMin(p[2]);
            if (pm !== null && Math.abs(pm - tMin) < bestD) {
              bestD = Math.abs(pm - tMin);
              best = p;
            }
          });
          const card = cardByCode[code];
          rows.push({
            name: (card && card.name) || code,
            val: Number(best[0] || 0),
            col: legendColors[code] || "var(--accent)",
          });
        });
        rows.sort((a, b) => b.val - a.val);
        let benchHtml = "";
        if (refEntries.length >= 2 && benchName) {
          let bestB = refEntries[0];
          let bestBd = 999;
          refEntries.forEach(pair => {
            const pm = _hhmmToTradeMin(pair[0]);
            if (pm !== null && Math.abs(pm - tMin) < bestBd) {
              bestBd = Math.abs(pm - tMin);
              bestB = pair;
            }
          });
          const bv = Number(bestB[1] || 0);
          benchHtml = `<span style="margin-left:4px;opacity:0.85">| ${benchName} <b class="${bv >= 0 ? 'up' : 'down'}">${bv >= 0 ? '+' : ''}${bv.toFixed(2)}%</b></span>`;
        }
        readout.innerHTML = `<b>${_tradeMinToHhmm(tMin)}</b> ｜ ` + rows.map(r =>
          `<span style="margin-right:8px"><i class="ov-dot" style="background:${r.col}"></i>${r.name} <b class="${r.val >= 0 ? 'up' : 'down'}">${r.val >= 0 ? '+' : ''}${r.val.toFixed(2)}%</b></span>`
        ).join("") + benchHtml;
      };
      svg.onmouseleave = () => {
        if (vx && vx.style) vx.style.display = "none";
        readout.innerHTML = defTxt;
      };
    }

    document.querySelectorAll(".tl-row[data-tl-code], [data-ov-legend]").forEach(el => {
      const code = el.getAttribute("data-tl-code") || el.getAttribute("data-ov-legend");
      el.onmouseenter = () => {
        document.querySelectorAll("[data-ov-curve]").forEach(g => {
          if (g.style) g.style.opacity = g.getAttribute("data-ov-curve") === code ? "1" : "0.20";
        });
      };
      el.onmouseleave = () => {
        document.querySelectorAll("[data-ov-curve]").forEach(g => {
          if (g.style) g.style.opacity = "1";
        });
      };
    });

    document.querySelectorAll("[data-overlay-toggle]").forEach(btn => {
      btn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const code = btn.getAttribute("data-overlay-toggle");
        if (!code) return;
        const curSel = Array.from(document.querySelectorAll("[data-ov-curve]")).map(g => g.getAttribute("data-ov-curve"));
        const nextSet = new Set(curSel);
        if (nextSet.has(code)) {
          if (nextSet.size > 1) nextSet.delete(code);
        } else {
          if (nextSet.size >= 8) {
            const first = nextSet.values().next().value;
            nextSet.delete(first);
          }
          nextSet.add(code);
        }
        App.state.overlayPreset = "custom";
        App.state.overlaySelectedCodes = Array.from(nextSet);
        if (onOverlayUpdate) onOverlayUpdate();
      };
    });

    document.querySelectorAll("[data-overlay-preset]").forEach(btn => {
      btn.onclick = () => {
        const mode = btn.getAttribute("data-overlay-preset") || "top5";
        App.state.overlayPreset = mode;
        App.state.overlaySelectedCodes = null;
        if (onOverlayUpdate) onOverlayUpdate();
      };
    });

    document.querySelectorAll("[data-overlay-bench]").forEach(btn => {
      btn.onclick = () => {
        const sym = btn.getAttribute("data-overlay-bench") || "";
        App.state.overlayBenchmark = (App.state.overlayBenchmark === sym) ? "" : sym;
        if (onOverlayUpdate) onOverlayUpdate();
      };
    });

    document.querySelectorAll("[data-overlay-win]").forEach(btn => {
      btn.onclick = () => {
        App.state.overlayTimeWindow = btn.getAttribute("data-overlay-win") || "all";
        if (onOverlayUpdate) onOverlayUpdate();
      };
    });
  }


  App.sections.renderThemeLinkagePanel = renderThemeLinkagePanel;
  App.interactions.bindLinkageInteractions = bindLinkageInteractions;
})();
