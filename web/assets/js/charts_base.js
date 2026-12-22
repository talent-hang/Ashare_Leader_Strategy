/* 公共图表基础设施：技术指标(量能/MACD/KDJ堆叠副图)、分时5分钟聚合、十字线与帮助气泡 */
(function () {
  const App = window.ReviewApp || {};
  const Charts = (window.ReportCharts = window.ReportCharts || {});

  function escAttr(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function renderHelpBtn(text) {
    if (!text) return "";
    return `<button type="button" class="help-btn" data-help="${escAttr(text)}" aria-label="功能说明">?</button>`;
  }

  function crosshairGroupHtml(strokeColor, opts) {
    const o = opts || {};
    const pr = o.rPrice || 3.4;
    const vr = o.rVwap || 2.5;
    const ir = o.rIdx || 2.4;
    const sw = o.strokeWidth || 1.3;
    return `<g class="ch-overlay" style="display:none">
      <line class="ch-line ch-vx" x1="0" y1="0" x2="0" y2="0"/>
      <line class="ch-line ch-hy" x1="0" y1="0" x2="0" y2="0"/>
      ${o.hasIdx ? `<circle class="ch-dot ch-dot-idx" cx="0" cy="0" r="${ir}" fill="#38bdf8" stroke="var(--bg-card)" stroke-width="${sw}" style="display:none"/>` : ""}
      ${vr > 0 ? `<circle class="ch-dot ch-dot-vwap" cx="0" cy="0" r="${vr}" fill="var(--warn)" stroke="var(--bg-card)" stroke-width="${sw}"/>` : ""}
      <circle class="ch-dot ch-dot-price" cx="0" cy="0" r="${pr}" fill="${strokeColor}" stroke="var(--bg-card)" stroke-width="${sw}"/>
    </g>`;
  }

  function calcEma(vals, period) {
    const out = [];
    if (!vals || !vals.length) return out;
    const k = 2 / (period + 1);
    let ema = Number(vals[0] || 0);
    for (let i = 0; i < vals.length; i++) {
      const v = Number(vals[i] || 0);
      ema = i === 0 ? v : v * k + ema * (1 - k);
      out.push(ema);
    }
    return out;
  }

  function calcMacdSeries(closes, fast = 12, slow = 26, sig = 9) {
    const eFast = calcEma(closes, fast);
    const eSlow = calcEma(closes, slow);
    const dif = closes.map((_, i) => eFast[i] - eSlow[i]);
    const dea = calcEma(dif, sig);
    return closes.map((_, i) => ({
      dif: dif[i],
      dea: dea[i],
      macd: (dif[i] - dea[i]) * 2,
    }));
  }

  function calcKdjSeries(highs, lows, closes, n = 9) {
    const out = [];
    let k = 50;
    let d = 50;
    for (let i = 0; i < closes.length; i++) {
      const st = Math.max(0, i - n + 1);
      let hi = -Infinity;
      let lo = Infinity;
      for (let j = st; j <= i; j++) {
        if (highs[j] > hi) hi = highs[j];
        if (lows[j] < lo) lo = lows[j];
      }
      const c = closes[i];
      const rsv = (hi - lo) > 1e-9 ? ((c - lo) / (hi - lo)) * 100 : 50;
      k = (2 / 3) * k + (1 / 3) * rsv;
      d = (2 / 3) * d + (1 / 3) * k;
      out.push({ k, d, j: 3 * k - 2 * d });
    }
    return out;
  }

  function calcSeriesIndicators(barsOrCloses) {
    const list = barsOrCloses || [];
    const closes = list.map(x => Number(typeof x === "number" ? x : (x.c ?? x.close ?? 0)));
    const highs = list.map((x, i) => Number(typeof x === "number" ? x : (x.h ?? closes[i])));
    const lows = list.map((x, i) => Number(typeof x === "number" ? x : (x.l ?? closes[i])));
    return {
      macd: calcMacdSeries(closes),
      kdj: calcKdjSeries(highs, lows, closes),
    };
  }

  /** 在主图下方按从上到下顺序一次性绘制：1.量能 -> 2.MACD -> 3.KDJ，并在各自面板顶部内嵌实时指标读数。 */
  function renderStackedSubPanels(opts) {
    const {
      allCloses, allHighs, allLows, allVols, isUpArr,
      visStart, visLen, pl, pr, cw, W,
      startTop, volH, macdH, kdjH, gapH,
      xMode, barWidth, volUnit,
    } = opts;
    const stepW = cw / Math.max(1, visLen);
    const sx = (i) => xMode === "point"
      ? (visLen > 1 ? pl + (i / (visLen - 1)) * cw : pl)
      : (pl + (i + 0.5) * stepW);
    const bw = barWidth || Math.max(1.5, xMode === "point" ? (cw / Math.max(1, visLen)) * 0.68 : Math.min(8.5, stepW * 0.64));
    const gap = gapH || 6;
    const headPad = 12;
    const lastIdx = Math.max(0, visStart + visLen - 1);
    const unit = volUnit || "";

    // 1. 量能面板
    const volTop = startTop;
    const volPlotTop = volTop + headPad;
    const volPlotH = Math.max(12, volH - headPad);
    const visVols = allVols.slice(visStart, visStart + visLen);
    const maxV = Math.max(1e-6, ...visVols.map(v => Number(v || 0)));
    const volBars = visVols.map((v, i) => {
      const bh = Math.max(1.2, (Number(v || 0) / maxV) * volPlotH);
      const up = isUpArr[visStart + i];
      return `<rect x="${(sx(i) - bw / 2).toFixed(1)}" y="${(volPlotTop + volPlotH - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" fill="${up ? 'var(--up)' : 'var(--down)'}" opacity="0.62" rx="0.6"/>`;
    }).join("");
    const lastVolNum = Number(allVols[lastIdx] || 0);
    const defVol = lastVolNum > 0 ? `${unit === "亿" ? lastVolNum.toFixed(1) : Math.round(lastVolNum)}${unit}` : "-";
    const volSvg =
      `<line x1="${pl}" y1="${(volTop + volH).toFixed(1)}" x2="${W - pr}" y2="${(volTop + volH).toFixed(1)}" stroke="var(--border)" stroke-opacity="0.65"/>` +
      `<text x="${pl - 4}" y="${(volTop + 9).toFixed(1)}" text-anchor="end" fill="var(--text-dim)" font-size="8.5">量能</text>` +
      `<text x="${pl + 4}" y="${(volTop + 9).toFixed(1)}" font-size="8.5" font-family="var(--mono)" fill="var(--text-muted)">VOL:<tspan class="sub-val-vol" fill="var(--text)" data-default="${defVol}">${defVol}</tspan></text>` +
      volBars;

    // 2. MACD 面板
    const macdTop = volTop + volH + gap;
    const macdPlotTop = macdTop + headPad;
    const macdPlotH = Math.max(14, macdH - headPad);
    const macdAll = calcMacdSeries(allCloses);
    const visMacd = macdAll.slice(visStart, visStart + visLen);
    let maxAbs = 0.001;
    visMacd.forEach(m => { maxAbs = Math.max(maxAbs, Math.abs(m.dif), Math.abs(m.dea), Math.abs(m.macd)); });
    const midY = macdPlotTop + macdPlotH / 2;
    const syMacd = v => midY - (v / (maxAbs * 1.1)) * (macdPlotH / 2 - 1);
    const histW = Math.max(1.2, bw * 0.72);
    const macdHist = visMacd.map((m, i) => {
      const yV = syMacd(m.macd);
      const h = Math.max(0.8, Math.abs(yV - midY));
      const y = m.macd >= 0 ? midY - h : midY;
      return `<rect x="${(sx(i) - histW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${histW.toFixed(1)}" height="${h.toFixed(1)}" fill="${m.macd >= 0 ? 'var(--up)' : 'var(--down)'}" opacity="0.72"/>`;
    }).join("");
    const difPath = visMacd.map((m, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${syMacd(m.dif).toFixed(1)}`).join("");
    const deaPath = visMacd.map((m, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${syMacd(m.dea).toFixed(1)}`).join("");
    const lm = macdAll[lastIdx] || { dif: 0, dea: 0, macd: 0 };
    const defDif = lm.dif.toFixed(2);
    const defDea = lm.dea.toFixed(2);
    const defMacd = lm.macd.toFixed(2);
    const defMFill = lm.macd >= 0 ? "var(--up)" : "var(--down)";
    const macdSvg =
      `<line x1="${pl}" y1="${midY.toFixed(1)}" x2="${W - pr}" y2="${midY.toFixed(1)}" stroke="var(--text-dim)" stroke-dasharray="2,2" stroke-opacity="0.45"/>` +
      `<line x1="${pl}" y1="${(macdTop + macdH).toFixed(1)}" x2="${W - pr}" y2="${(macdTop + macdH).toFixed(1)}" stroke="var(--border)" stroke-opacity="0.65"/>` +
      `<text x="${pl - 4}" y="${(macdTop + 9).toFixed(1)}" text-anchor="end" fill="var(--text-dim)" font-size="8">MACD</text>` +
      `<text x="${pl + 4}" y="${(macdTop + 9).toFixed(1)}" font-size="8.5" font-family="var(--mono)">` +
        `<tspan fill="var(--warn)">DIF:<tspan class="sub-val-dif" data-default="${defDif}">${defDif}</tspan></tspan> ` +
        `<tspan fill="#38bdf8">DEA:<tspan class="sub-val-dea" data-default="${defDea}">${defDea}</tspan></tspan> ` +
        `<tspan class="sub-wrap-macd" fill="${defMFill}" data-default-fill="${defMFill}">MACD:<tspan class="sub-val-macd" data-default="${defMacd}">${defMacd}</tspan></tspan>` +
      `</text>` +
      `${macdHist}<path d="${difPath}" fill="none" stroke="var(--warn)" stroke-width="1.1"/><path d="${deaPath}" fill="none" stroke="#38bdf8" stroke-width="1.1"/>`;

    // 3. KDJ 面板
    const kdjTop = macdTop + macdH + gap;
    const kdjPlotTop = kdjTop + headPad;
    const kdjPlotH = Math.max(14, kdjH - headPad);
    const kdjAll = calcKdjSeries(allHighs, allLows, allCloses);
    const visKdj = kdjAll.slice(visStart, visStart + visLen);
    let minK = 0;
    let maxK = 100;
    visKdj.forEach(x => { minK = Math.min(minK, x.j, x.k, x.d); maxK = Math.max(maxK, x.j, x.k, x.d); });
    const spanK = Math.max(20, maxK - minK);
    const syKdj = v => kdjPlotTop + kdjPlotH - ((v - minK) / spanK) * Math.max(4, kdjPlotH - 2) - 1;
    const y80 = syKdj(80).toFixed(1);
    const y20 = syKdj(20).toFixed(1);
    const kPath = visKdj.map((x, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${syKdj(x.k).toFixed(1)}`).join("");
    const dPath = visKdj.map((x, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${syKdj(x.d).toFixed(1)}`).join("");
    const jPath = visKdj.map((x, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${syKdj(x.j).toFixed(1)}`).join("");
    const lk = kdjAll[lastIdx] || { k: 50, d: 50, j: 50 };
    const defK = lk.k.toFixed(1);
    const defD = lk.d.toFixed(1);
    const defJ = lk.j.toFixed(1);
    const kdjSvg =
      `<line x1="${pl}" y1="${y80}" x2="${W - pr}" y2="${y80}" stroke="var(--border)" stroke-dasharray="2,2" stroke-opacity="0.5"/>` +
      `<line x1="${pl}" y1="${y20}" x2="${W - pr}" y2="${y20}" stroke="var(--border)" stroke-dasharray="2,2" stroke-opacity="0.5"/>` +
      `<line x1="${pl}" y1="${(kdjTop + kdjH).toFixed(1)}" x2="${W - pr}" y2="${(kdjTop + kdjH).toFixed(1)}" stroke="var(--border)" stroke-opacity="0.7"/>` +
      `<text x="${pl - 4}" y="${(kdjTop + 9).toFixed(1)}" text-anchor="end" fill="var(--text-dim)" font-size="8.5">KDJ</text>` +
      `<text x="${pl + 4}" y="${(kdjTop + 9).toFixed(1)}" font-size="8.5" font-family="var(--mono)">` +
        `<tspan fill="var(--warn)">K:<tspan class="sub-val-k" data-default="${defK}">${defK}</tspan></tspan> ` +
        `<tspan fill="#38bdf8">D:<tspan class="sub-val-d" data-default="${defD}">${defD}</tspan></tspan> ` +
        `<tspan fill="#c084fc">J:<tspan class="sub-val-j" data-default="${defJ}">${defJ}</tspan></tspan>` +
      `</text>` +
      `<path d="${kPath}" fill="none" stroke="var(--warn)" stroke-width="1.05"/><path d="${dPath}" fill="none" stroke="#38bdf8" stroke-width="1.05"/><path d="${jPath}" fill="none" stroke="#c084fc" stroke-width="1.05"/>`;

    return {
      svg: `<g class="sub-panel-vol">${volSvg}</g><g class="sub-panel-macd">${macdSvg}</g><g class="sub-panel-kdj">${kdjSvg}</g>`,
      bottomY: kdjTop + kdjH,
      legendTag: `量能 · <span style="color:var(--warn)">DIF</span>/<span style="color:#38bdf8">DEA</span> · <span style="color:#c084fc">KDJ</span>`,
    };
  }

  function updateSubPanelReadouts(svgEl, indData, idx, volText) {
    if (!svgEl || typeof svgEl.querySelector !== "function") return;
    const setTxt = (cls, val) => {
      const el = svgEl.querySelector("." + cls);
      if (el) el.textContent = val;
    };
    if (volText !== undefined && volText !== null) setTxt("sub-val-vol", volText || "-");
    if (indData && indData.macd && indData.macd[idx]) {
      const m = indData.macd[idx];
      setTxt("sub-val-dif", m.dif.toFixed(2));
      setTxt("sub-val-dea", m.dea.toFixed(2));
      setTxt("sub-val-macd", m.macd.toFixed(2));
      const wrap = svgEl.querySelector(".sub-wrap-macd");
      if (wrap && wrap.setAttribute) wrap.setAttribute("fill", m.macd >= 0 ? "var(--up)" : "var(--down)");
    }
    if (indData && indData.kdj && indData.kdj[idx]) {
      const k = indData.kdj[idx];
      setTxt("sub-val-k", k.k.toFixed(1));
      setTxt("sub-val-d", k.d.toFixed(1));
      setTxt("sub-val-j", k.j.toFixed(1));
    }
  }

  function resetSubPanelReadouts(svgEl) {
    if (!svgEl || typeof svgEl.querySelector !== "function") return;
    ["sub-val-vol", "sub-val-dif", "sub-val-dea", "sub-val-macd", "sub-val-k", "sub-val-d", "sub-val-j"].forEach(cls => {
      const el = svgEl.querySelector("." + cls);
      if (el && el.getAttribute) {
        const def = el.getAttribute("data-default");
        if (def !== null) el.textContent = def;
      }
    });
    const wrap = svgEl.querySelector(".sub-wrap-macd");
    if (wrap && wrap.getAttribute && wrap.setAttribute) {
      const df = wrap.getAttribute("data-default-fill");
      if (df) wrap.setAttribute("fill", df);
    }
  }

  function getMiniKlineWindow(allBars, offset, winSize) {
    const list = allBars || [];
    const size = Math.max(2, Number(winSize) || 32);
    if (list.length <= size) return { vis: list, start: 0, end: list.length, maxOff: 0, off: 0 };
    const maxOff = list.length - size;
    const off = Math.max(0, Math.min(maxOff, Number(offset) || 0));
    const end = list.length - off;
    const start = end - size;
    return { vis: list.slice(start, end), start, end, maxOff, off };
  }

  function resampleEntriesTo5mBars(entries, baseClose = 100) {
    if (!entries || entries.length < 2) return [];
    const buckets = [];
    const byKey = {};
    const base = baseClose > 0 ? baseClose : 100;
    entries.forEach(([hhmm, pctVal]) => {
      const parts = String(hhmm || "").split(":");
      if (parts.length < 2) return;
      const hh = Number(parts[0]);
      const mm = Number(parts[1]);
      if (Number.isNaN(hh) || Number.isNaN(mm)) return;
      const bMin = Math.floor((hh * 60 + mm) / 5) * 5;
      const key = `${String(Math.floor(bMin / 60)).padStart(2, "0")}:${String(bMin % 60).padStart(2, "0")}`;
      const price = base * (1 + Number(pctVal || 0) / 100);
      if (!byKey[key]) {
        const b = { t: key, o: price, h: price, l: price, c: price, p: Number(pctVal || 0), a: 0 };
        byKey[key] = b;
        buckets.push(b);
      } else {
        const b = byKey[key];
        b.h = Math.max(b.h, price);
        b.l = Math.min(b.l, price);
        b.c = price;
        b.p = Number(pctVal || 0);
      }
    });
    return buckets;
  }

  function resampleSparklineTo5mBars(pts, baseClose) {
    if (!pts || pts.length < 2) return [];
    const buckets = [];
    const byKey = {};
    const usePrice = baseClose !== null && baseClose !== undefined && Number(baseClose) > 0;
    const base = usePrice ? Number(baseClose) : 0;
    pts.forEach(p => {
      const parts = String(p[2] || "").split(":");
      if (parts.length < 2) return;
      const hh = Number(parts[0]);
      const mm = Number(parts[1]);
      if (Number.isNaN(hh) || Number.isNaN(mm)) return;
      const bMin = Math.floor((hh * 60 + mm) / 5) * 5;
      const key = `${String(Math.floor(bMin / 60)).padStart(2, "0")}:${String(bMin % 60).padStart(2, "0")}`;
      const pct = Number(p[0] || 0);
      const val = usePrice ? base * (1 + pct / 100) : pct;
      const vol = Number(p[3] || 0);
      if (!byKey[key]) {
        const b = { t: key, o: val, h: val, l: val, c: val, p: pct, a: vol, vwap: Number(p[1] || pct) };
        byKey[key] = b;
        buckets.push(b);
      } else {
        const b = byKey[key];
        b.h = Math.max(b.h, val);
        b.l = Math.min(b.l, val);
        b.c = val;
        b.p = pct;
        b.a += vol;
        b.vwap = Number(p[1] || pct);
      }
    });
    return buckets;
  }

  function align5mVolsToIntraday(entries, bars5m, tradeDate) {
    if (!entries || !entries.length) return [];
    const targetBars = (bars5m || []).filter(b => !tradeDate || String(b.t || "").startsWith(tradeDate));
    const latestDate = !targetBars.length && bars5m && bars5m.length
      ? String(bars5m[bars5m.length - 1].t || "").slice(0, 10)
      : "";
    const dayBars = targetBars.length ? targetBars : (latestDate ? bars5m.filter(b => String(b.t || "").startsWith(latestDate)) : []);
    if (dayBars.length) {
      const byHHMM = {};
      dayBars.forEach(b => { byHHMM[String(b.t || "").slice(11, 16)] = Number(b.a || 0); });
      const vals = entries.map(([hhmm]) => {
        if (byHHMM[hhmm] !== undefined) return byHHMM[hhmm];
        const parts = String(hhmm || "").split(":");
        if (parts.length < 2) return 0;
        const bMin = Math.ceil((Number(parts[0]) * 60 + Number(parts[1])) / 5) * 5;
        const bk = `${String(Math.floor(bMin / 60)).padStart(2, "0")}:${String(bMin % 60).padStart(2, "0")}`;
        return byHHMM[bk] !== undefined ? byHHMM[bk] : 0;
      });
      if (vals.some(v => v > 0)) return vals;
    }
    return entries.map((e, i) => i === 0 ? Math.abs(Number(e[1] || 0)) + 0.05 : Math.abs(Number(e[1]) - Number(entries[i - 1][1])) + 0.03);
  }

  function positionFloatingCard(cardEl, anchorEl, cardW, cardH) {
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const rect = anchorEl && typeof anchorEl.getBoundingClientRect === "function" ? anchorEl.getBoundingClientRect() : null;
    let left = 220;
    let top = 80;
    if (rect && (rect.right > 0 || rect.left > 0)) {
      const spaceRight = vw - rect.right;
      left = spaceRight >= cardW + 14 ? rect.right + 8 : Math.max(10, rect.left - cardW - 8);
      if (left + cardW > vw - 10) left = Math.max(10, vw - cardW - 10);
      top = Math.min(Math.max(10, rect.top - 10), Math.max(10, vh - cardH - 12));
    }
    cardEl.style.left = `${left}px`;
    cardEl.style.top = `${top}px`;
  }

  function hideHelpPopover() {
    if (App.dom && App.dom.helpPopover) App.dom.helpPopover.style.display = "none";
  }

  function bindHelpTips() {
    const helpPopover = App.dom && App.dom.helpPopover;
    if (!helpPopover) return;
    document.querySelectorAll(".help-btn[data-help]").forEach(btn => {
      const msg = btn.getAttribute("data-help");
      if (!msg) return;
      const show = () => {
        helpPopover.innerHTML = `<div class="help-popover-title">功能与口径说明</div><div>${msg}</div>`;
        helpPopover.style.display = "block";
        const vw = window.innerWidth || 1280;
        const vh = window.innerHeight || 800;
        const rect = typeof btn.getBoundingClientRect === "function" ? btn.getBoundingClientRect() : null;
        const pw = 320;
        const ph = 84;
        if (rect && (rect.right > 0 || rect.left > 0)) {
          const left = Math.min(Math.max(10, rect.left), Math.max(10, vw - pw - 12));
          const top = (rect.bottom + ph + 14 <= vh) ? rect.bottom + 8 : Math.max(10, rect.top - ph - 8);
          helpPopover.style.left = `${left}px`;
          helpPopover.style.top = `${top}px`;
        } else {
          helpPopover.style.left = "200px";
          helpPopover.style.top = "120px";
        }
      };
      btn.onmouseenter = show;
      btn.onmouseleave = hideHelpPopover;
      btn.onfocus = show;
      btn.onblur = hideHelpPopover;
      btn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (helpPopover.style.display === "block") hideHelpPopover();
        else show();
      };
    });
  }

  function hideIntradayCrosshair(svgEl) {
    if (!svgEl || typeof svgEl.querySelector !== "function") return;
    const ch = svgEl.querySelector(".ch-overlay");
    if (ch && ch.style) ch.style.display = "none";
  }

  function updateIntradayCrosshair(svgEl, clientX, ip, idxSparklines) {
    if (!svgEl || !ip || !ip.sparkline || !ip.sparkline.length) return null;
    const targetSvg = (svgEl.tagName && svgEl.tagName.toLowerCase() === "svg")
      ? svgEl
      : (typeof svgEl.querySelector === "function" ? svgEl.querySelector("svg") : null) || svgEl;
    const rect = typeof targetSvg.getBoundingClientRect === "function" ? targetSvg.getBoundingClientRect() : null;
    if (!rect || rect.width <= 0) return null;

    const getNum = (attr, defVal) => {
      const v = typeof targetSvg.getAttribute === "function" ? targetSvg.getAttribute(attr) : null;
      return v !== null && v !== "" && !Number.isNaN(Number(v)) ? Number(v) : defVal;
    };
    const W = getNum("data-w", rect.width);
    const pl = getNum("data-pl", 0);
    const pr = getNum("data-pr", 0);
    const ptTop = getNum("data-pt", 0);
    const ph = getNum("data-ph", 0);
    const pb = getNum("data-pb", ptTop + ph);
    const minV = getNum("data-minv", -10);
    const maxV = getNum("data-maxv", 10);

    const cw = Math.max(1, W - pl - pr);
    const relX = ((clientX - rect.left) / rect.width) * W;
    const ratio = Math.max(0, Math.min(1, (relX - pl) / cw));
    const n = ip.sparkline.length;
    const idx = Math.min(n - 1, Math.max(0, Math.round(ratio * (n - 1))));
    const pt = ip.sparkline[idx];
    const hhmm = pt[2] || "";
    const refSym = ip.ref_index || "sh000001";
    const idxVal = (idxSparklines && idxSparklines[refSym] && hhmm && idxSparklines[refSym][hhmm] !== undefined)
      ? idxSparklines[refSym][hhmm]
      : null;

    if (typeof targetSvg.querySelector === "function" && maxV > minV && ph > 0) {
      const ch = targetSvg.querySelector(".ch-overlay");
      if (ch) {
        const cx = pl + (n > 1 ? (idx / (n - 1)) * cw : 0);
        const sy = v => ptTop + ph - ((v - minV) / (maxV - minV)) * ph;
        const cyPrice = sy(pt[0]);
        const cyVwap = sy(pt[1]);
        const vx = ch.querySelector(".ch-vx");
        const hy = ch.querySelector(".ch-hy");
        const dPrice = ch.querySelector(".ch-dot-price");
        const dVwap = ch.querySelector(".ch-dot-vwap");
        const dIdx = ch.querySelector(".ch-dot-idx");
        if (vx) {
          vx.setAttribute("x1", cx.toFixed(1));
          vx.setAttribute("x2", cx.toFixed(1));
          vx.setAttribute("y1", ptTop.toFixed(1));
          vx.setAttribute("y2", pb.toFixed(1));
        }
        if (hy) {
          hy.setAttribute("x1", pl.toFixed(1));
          hy.setAttribute("x2", (W - pr).toFixed(1));
          hy.setAttribute("y1", cyPrice.toFixed(1));
          hy.setAttribute("y2", cyPrice.toFixed(1));
        }
        if (dPrice) {
          dPrice.setAttribute("cx", cx.toFixed(1));
          dPrice.setAttribute("cy", cyPrice.toFixed(1));
        }
        if (dVwap) {
          dVwap.setAttribute("cx", cx.toFixed(1));
          dVwap.setAttribute("cy", cyVwap.toFixed(1));
        }
        if (dIdx) {
          if (idxVal !== null) {
            dIdx.setAttribute("cx", cx.toFixed(1));
            dIdx.setAttribute("cy", sy(idxVal).toFixed(1));
            if (dIdx.style) dIdx.style.display = "block";
          } else if (dIdx.style) {
            dIdx.style.display = "none";
          }
        }
        if (ch.style) ch.style.display = "block";
      }
    }
    return { idx, pt, hhmm, idxVal };
  }

  function showSparkTipForEl(svgEl, code, clientX, clientY, ip, idxSparklines) {
    const sparkTooltip = App.dom && App.dom.sparkTooltip;
    if (!sparkTooltip || !ip || !ip.sparkline || !ip.sparkline.length) return;
    const info = updateIntradayCrosshair(svgEl, clientX, ip, idxSparklines);
    if (!info) return;
    const { idx, pt, hhmm, idxVal } = info;
    sparkTooltip.innerHTML =
      `<b>${hhmm || "#" + idx}</b> ｜ 股价 <span class="${pt[0] >= 0 ? 'up' : 'down'}">${pt[0] >= 0 ? '+' : ''}${Number(pt[0]).toFixed(2)}%</span>` +
      ` ｜ 均价 <span style="color:var(--warn)">${pt[1] >= 0 ? '+' : ''}${Number(pt[1]).toFixed(2)}%</span>` +
      (idxVal !== null ? ` ｜ 大盘 <span style="color:#38bdf8">${idxVal >= 0 ? '+' : ''}${Number(idxVal).toFixed(2)}%</span>` : "");
    sparkTooltip.style.display = "block";
    sparkTooltip.style.left = `${Math.min(clientX + 12, (window.innerWidth || 1200) - 260)}px`;
    sparkTooltip.style.top = `${Math.max(8, clientY - 36)}px`;
  }

  function formatHoverVolText(bar, volUnit) {
    const raw = Number((bar && bar.a) || 0);
    if (raw <= 0) return "-";
    if (volUnit === "亿") {
      if (raw < 0.1) return `${Math.round(raw * 10000)}万`;
      return `${raw.toFixed(raw < 10 ? 2 : 1)}亿`;
    }
    return String(Math.round(raw));
  }

  /** 通用 K 线悬浮面板图渲染器（支持 5m/15m/60m/日/周/月，含 MA5/MA10 与量能/MACD/KDJ 堆叠副图）。 */
  function renderKlinePanelHtml(opts) {
    const {
      allBars,
      tab,
      tfLabel,
      offset = 0,
      winSize = 64,
      priceDecimals = 0,
      volUnit = "亿",
      svgClass = "ihc-chart-svg ihc-kline-svg",
      hitClass = "ihc-daily-hit",
      readoutId = "ihcLiveReadout",
      W = 740,
      H = 388,
      pl = 52,
      pr = 14,
      pt = 14,
      priceH = 160,
      gapH = 8,
      volH = 50,
      macdH = 58,
      kdjH = 58,
    } = opts;
    const cw = W - pl - pr;
    const startTop = pt + priceH + gapH;
    const win = getMiniKlineWindow(allBars, offset, winSize);
    const vis = win.vis;
    const n = vis.length;
    const stepW = cw / n;
    const candleW = Math.max(2.6, Math.min(8.5, stepW * 0.62));
    const highs = vis.map(x => Number(x.h ?? x.c));
    const lows = vis.map(x => Number(x.l ?? x.c));
    const closes = vis.map(x => Number(x.c));

    let minP = Math.min(...lows);
    let maxP = Math.max(...highs);
    const span = Math.max(priceDecimals >= 2 ? 0.05 : 0.5, maxP - minP);
    minP -= span * 0.06;
    maxP += span * 0.06;
    const sx = i => pl + (i + 0.5) * stepW;
    const sy = v => pt + priceH - ((v - minP) / (maxP - minP)) * priceH;

    const maPath = (period) => {
      let d = "";
      for (let i = 0; i < n; i++) {
        const gIdx = win.start + i;
        if (gIdx + 1 < period) continue;
        let sum = 0;
        for (let j = gIdx - period + 1; j <= gIdx; j++) sum += Number(allBars[j].c);
        const x = sx(i).toFixed(1);
        const y = sy(sum / period).toFixed(1);
        d += `${d ? "L" : "M"}${x},${y}`;
      }
      return d;
    };
    const ma5Path = maPath(5);
    const ma10Path = maPath(10);

    const candles = vis.map((x, i) => {
      const op = Number(x.o ?? x.c);
      const cl = Number(x.c);
      const hi = Number(x.h ?? Math.max(op, cl));
      const lo = Number(x.l ?? Math.min(op, cl));
      const color = cl >= op ? "var(--up)" : "var(--down)";
      const cx = sx(i).toFixed(1);
      const yOp = sy(op);
      const yCl = sy(cl);
      return `<line x1="${cx}" y1="${sy(hi).toFixed(1)}" x2="${cx}" y2="${sy(lo).toFixed(1)}" stroke="${color}" stroke-width="1"/>` +
        `<rect x="${(sx(i) - candleW / 2).toFixed(1)}" y="${Math.min(yOp, yCl).toFixed(1)}" width="${candleW.toFixed(1)}" height="${Math.max(1.5, Math.abs(yOp - yCl)).toFixed(1)}" fill="${color}" rx="0.8"/>`;
    }).join("");

    const allCloses = allBars.map(b => Number(b.c));
    const allHighs = allBars.map(b => Number(b.h ?? b.c));
    const allLows = allBars.map(b => Number(b.l ?? b.c));
    const allVols = allBars.map(b => Number(b.a || 0));
    const isUpArr = allBars.map(b => Number(b.c) >= Number(b.o ?? b.c));
    const stacked = renderStackedSubPanels({
      allCloses,
      allHighs,
      allLows,
      allVols,
      isUpArr,
      visStart: win.start,
      visLen: n,
      pl,
      pr,
      cw,
      W,
      startTop,
      volH,
      macdH,
      kdjH,
      gapH,
      xMode: "bar",
      barWidth: candleW,
      volUnit,
    });

    const hits = vis.map((_, i) =>
      `<rect class="${hitClass}" data-vis-idx="${i}" data-cx="${sx(i).toFixed(1)}" x="${(pl + i * stepW).toFixed(1)}" y="${pt}" width="${stepW.toFixed(1)}" height="${stacked.bottomY - pt}" fill="transparent"/>`
    ).join("");

    const chgSpanPct = closes[0] > 0 ? ((closes[n - 1] - closes[0]) / closes[0] * 100) : 0;
    const isIntraTf = tab === "5m" || tab === "15m" || tab === "60m";
    const fmtAxis = (t) => {
      const s = String(t || "");
      if (isIntraTf) return s.length >= 16 ? s.slice(5, 16) : s;
      return s.length >= 10 ? s.slice(2, 10) : s;
    };
    const firstD = fmtAxis(vis[0].t);
    const midD = fmtAxis(vis[Math.floor(n / 2)].t);
    const lastD = fmtAxis(vis[n - 1].t);
    const defaultReadout = `区间 <span class="${chgSpanPct >= 0 ? 'up' : 'down'}">${chgSpanPct >= 0 ? '+' : ''}${chgSpanPct.toFixed(2)}%</span> · <span style="color:var(--warn)">MA5</span>/<span style="color:#38bdf8">MA10</span>`;
    const dragHint = allBars.length > winSize ? " · 可拖动" : "";

    return {
      win,
      highs,
      lows,
      chgSpanPct,
      defaultReadout,
      html: `
        <div class="lhc-chart-legend">
          <span>${tfLabel}K线 (${n}/${allBars.length}根${dragHint})</span>
          <span class="lhc-live-readout" id="${readoutId}">${defaultReadout}</span>
        </div>
        <svg class="${svgClass}" data-kline-tf="${tab}" viewBox="0 0 ${W} ${H}">
          <line x1="${pl}" y1="${pt + priceH}" x2="${W - pr}" y2="${pt + priceH}" stroke="var(--border)" stroke-dasharray="2,2"/>
          <text x="${pl - 4}" y="${pt + 8}" text-anchor="end" fill="var(--text-dim)" font-size="9.5">${maxP.toFixed(priceDecimals)}</text>
          <text x="${pl - 4}" y="${pt + priceH}" text-anchor="end" fill="var(--text-dim)" font-size="9.5">${minP.toFixed(priceDecimals)}</text>
          ${candles}
          ${ma5Path ? `<path d="${ma5Path}" fill="none" stroke="var(--warn)" stroke-width="1.15" stroke-opacity="0.9"/>` : ""}
          ${ma10Path ? `<path d="${ma10Path}" fill="none" stroke="#38bdf8" stroke-width="1.15" stroke-opacity="0.85"/>` : ""}
          ${stacked.svg}
          <line class="ch-kline-vx ch-line" x1="0" y1="${pt}" x2="0" y2="${stacked.bottomY}" style="display:none"/>
          <text x="${pl}" y="${H - 4}" text-anchor="start" fill="var(--text-dim)" font-size="9">${firstD}</text>
          <text x="${(pl + cw / 2).toFixed(1)}" y="${H - 4}" text-anchor="middle" fill="var(--text-dim)" font-size="9">${midD}</text>
          <text x="${W - pr}" y="${H - 4}" text-anchor="end" fill="var(--text-dim)" font-size="9">${lastD}</text>
          ${hits}
        </svg>
      `,
    };
  }

  /** 绑定通用 K 线悬浮面板图的悬停读数（含副图 <tspan>）与横向拖动翻页。 */
  function bindKlinePanelInteractions(opts) {
    const {
      containerEl,
      chartSvg,
      bars,
      tab,
      winSize = 64,
      priceDecimals = 0,
      volUnit = "亿",
      hitSelector,
      readoutEl,
      defaultReadout,
      offsetMap,
      offKey,
      onRedraw,
      onDragStateChange,
    } = opts;
    if (!containerEl || !chartSvg || !bars || bars.length < 2) return;
    const win = getMiniKlineWindow(bars, (offsetMap && offsetMap[offKey]) || 0, winSize);
    const indData = calcSeriesIndicators(bars);
    const klineVx = chartSvg.querySelector ? chartSvg.querySelector(".ch-kline-vx") : null;
    const isIntraTf = tab === "5m" || tab === "15m" || tab === "60m";

    containerEl.querySelectorAll(hitSelector).forEach(hit => {
      const idx = Number(hit.getAttribute("data-vis-idx"));
      const gIdx = win.start + idx;
      const d = win.vis[idx];
      if (!d) return;
      hit.onmouseenter = () => {
        const p = d.p !== null && d.p !== undefined ? Number(d.p) : null;
        const pTxt = p !== null ? ` <span class="${p >= 0 ? 'up' : 'down'}">${p >= 0 ? '+' : ''}${p.toFixed(2)}%</span>` : "";
        const rawT = String(d.t || "");
        const tLabel = isIntraTf && rawT.length >= 16 ? rawT.slice(5, 16) : rawT;
        if (readoutEl) {
          readoutEl.innerHTML = `<b>${tLabel}</b> 开${Number(d.o).toFixed(priceDecimals)} 高${Number(d.h).toFixed(priceDecimals)} 低${Number(d.l).toFixed(priceDecimals)} 收<b>${Number(d.c).toFixed(priceDecimals)}</b>${pTxt}`;
        }
        App.ui.updateSubPanelReadouts(chartSvg, indData, gIdx, formatHoverVolText(d, volUnit));
        const cx = hit.getAttribute("data-cx");
        if (klineVx && cx) {
          klineVx.setAttribute("x1", cx);
          klineVx.setAttribute("x2", cx);
          if (klineVx.style) klineVx.style.display = "block";
        }
      };
    });

    chartSvg.onmouseleave = () => {
      if (readoutEl) readoutEl.innerHTML = defaultReadout;
      App.ui.resetSubPanelReadouts(chartSvg);
      if (klineVx && klineVx.style) klineVx.style.display = "none";
    };

    if (bars.length > winSize) {
      chartSvg.onmousedown = (e) => {
        if (!e || e.button !== 0) return;
        if (e.preventDefault) e.preventDefault();
        const startX = e.clientX;
        const startOff = (offsetMap && offsetMap[offKey]) || 0;
        let movedPx = 0;
        if (onDragStateChange) onDragStateChange(true, false);
        if (chartSvg.classList) chartSvg.classList.add("dragging");
        const onMove = (me) => {
          movedPx = Math.max(movedPx, Math.abs(me.clientX - startX));
          const deltaBars = Math.round((me.clientX - startX) / 7);
          const nextOff = Math.max(0, Math.min(bars.length - winSize, startOff + deltaBars));
          if (offsetMap && nextOff !== (offsetMap[offKey] || 0)) {
            offsetMap[offKey] = nextOff;
            onRedraw();
          }
        };
        const onUp = () => {
          if (chartSvg.classList) chartSvg.classList.remove("dragging");
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          if (onDragStateChange) onDragStateChange(false, movedPx >= 3);
        };
        if (typeof window.addEventListener === "function") {
          window.addEventListener("mousemove", onMove);
          window.addEventListener("mouseup", onUp);
        }
      };
    }
  }

  function resolveStockKmap(stockMeta, ip, klineByTf) {
    const kmap = Object.assign({}, klineByTf || {});
    const pts = (ip && ip.sparkline) || [];
    if ((!kmap["5m"] || kmap["5m"].length < 2) && pts.length >= 2) {
      const closeVal = stockMeta && stockMeta.close ? Number(stockMeta.close) : 0;
      const pctVal = (stockMeta && stockMeta.pct_chg !== undefined && stockMeta.pct_chg !== null)
        ? Number(stockMeta.pct_chg)
        : (ip && ip.close_pct !== undefined ? Number(ip.close_pct) : 0);
      const baseC = (closeVal > 0 && Math.abs(1 + pctVal / 100) > 1e-6)
        ? closeVal / (1 + pctVal / 100)
        : 100;
      kmap["5m"] = resampleSparklineTo5mBars(pts, baseC);
    }
    return kmap;
  }

  function getStockTfDefs(ip, kmap) {
    const pts = (ip && ip.sparkline) || [];
    return [
      { key: "intraday", label: "当日分时", has: pts.length >= 2 },
      { key: "5m", label: "5分钟", has: (kmap["5m"] || []).length >= 2 },
      { key: "15m", label: "15分钟", has: (kmap["15m"] || []).length >= 2 },
      { key: "60m", label: "60分钟", has: (kmap["60m"] || []).length >= 2 },
      { key: "daily", label: "日线", has: (kmap.daily || []).length >= 2 },
      { key: "weekly", label: "周线", has: (kmap.weekly || []).length >= 2 },
      { key: "monthly", label: "月线", has: (kmap.monthly || []).length >= 2 },
    ];
  }

  /** 统一的个股 7 周期交互图表渲染器（供连板天梯悬浮卡与点击放大弹窗完全复用）。 */
  function renderStockChartPanel(opts) {
    const {
      stockMeta,
      ip,
      indexSparklines,
      klineByTf,
      activeTab,
      tfOffset = 0,
      tabAttr = "data-lhc-tab",
      readoutId = "lhcLiveReadout",
    } = opts;
    const pts = (ip && ip.sparkline) || [];
    const kmap = resolveStockKmap(stockMeta, ip, klineByTf);
    const tfDefs = getStockTfDefs(ip, kmap);
    let tab = activeTab;
    if (!tab || !tfDefs.some(t => t.key === tab && t.has)) {
      tab = pts.length >= 2 ? "intraday" : ((tfDefs.find(t => t.has) || {}).key || "intraday");
    }

    const tabsHtml = `
      <div class="ihc-tabs">
        ${tfDefs.map(t => `<button type="button" class="ihc-tab ${tab === t.key ? 'active' : ''}" ${tabAttr}="${t.key}" ${t.has ? '' : 'disabled'}>${t.label}</button>`).join("")}
      </div>
    `;
    const scoreTxt = (ip && ip.intraday_score !== null && ip.intraday_score !== undefined)
      ? `<b style="color:${ip.intraday_score >= 70 ? 'var(--up)' : ip.intraday_score >= 50 ? 'var(--warn)' : 'var(--text-muted)'}">${Number(ip.intraday_score).toFixed(0)}分</b>`
      : "";

    const W = 740, pl = 52, pr = 14, pt = 14;
    const priceH = 160, gapH = 8, volH = 50, macdH = 58, kdjH = 58;
    const cw = W - pl - pr;
    const startTop = pt + priceH + gapH;

    if (tab !== "intraday" && kmap[tab] && kmap[tab].length >= 2) {
      const tfName = (tfDefs.find(t => t.key === tab) || {}).label || tab;
      const hasStockKlinePrice = !!(klineByTf && klineByTf[tab] && klineByTf[tab].length >= 2);
      const useRealYuanVol = hasStockKlinePrice && (kmap[tab].some(b => Number(b.a || 0) > 0));
      const kRes = renderKlinePanelHtml({
        allBars: kmap[tab],
        tab,
        tfLabel: tfName,
        offset: tfOffset || 0,
        winSize: 64,
        priceDecimals: 2,
        volUnit: useRealYuanVol ? "亿" : "",
        svgClass: "lhc-chart-svg lhc-kline-svg",
        hitClass: "lhc-kline-hit",
        readoutId,
        W, H: 388, pl, pr, pt, priceH, gapH, volH, macdH, kdjH,
      });
      return { tab, kmap, defaultReadout: kRes.defaultReadout, tabsHtml, chartHtml: kRes.html };
    }

    if (pts.length < 2) {
      return {
        tab,
        kmap,
        defaultReadout: "",
        tabsHtml,
        chartHtml: `<div class="muted" style="padding:28px 0;text-align:center;font-size:12px">暂无当日1分钟分时数据</div>`,
      };
    }

    const H = 382;
    const n = pts.length;
    const sx = i => pl + (i / (n - 1)) * cw;
    const refSym = (ip && ip.ref_index) || "sh000001";
    const refLabel = refSym === "sz399006" ? "创业板" : "上证";
    const idxMap = (indexSparklines && indexSparklines[refSym]) || {};
    const idxVals = pts.map(p => (p[2] && idxMap[p[2]] !== undefined ? idxMap[p[2]] : null));

    const allVals = pts.flatMap(p => [p[0], p[1]]);
    idxVals.forEach(v => { if (v !== null) allVals.push(v); });
    let minV = Math.min(0, ...allVals);
    let maxV = Math.max(0, ...allVals);
    const span = Math.max(2.0, maxV - minV);
    minV -= span * 0.06;
    maxV += span * 0.06;
    const sy = v => pt + priceH - ((v - minV) / (maxV - minV)) * priceH;

    const gridHtml = [maxV, 0, minV].map(tv => {
      const y = sy(tv).toFixed(1);
      const isZero = Math.abs(tv) < 0.01;
      const color = tv > 0.05 ? "var(--up)" : tv < -0.05 ? "var(--down)" : "var(--text-dim)";
      return `<line x1="${pl}" y1="${y}" x2="${W - pr}" y2="${y}" stroke="${isZero ? 'var(--text-dim)' : 'var(--border)'}" stroke-dasharray="${isZero ? '3,2' : '2,2'}" stroke-opacity="${isZero ? 0.65 : 0.45}"/>` +
        `<text x="${pl - 4}" y="${Number(y) + 3}" text-anchor="end" fill="${color}" font-size="9.5">${tv >= 0 ? '+' : ''}${tv.toFixed(1)}%</text>`;
    }).join("");

    let touchLine = "";
    const ft = ip.first_touch_time;
    if (ft && ft !== "-") {
      let bestI = -1, bestDiff = 9999;
      const ftMin = Number(ft.slice(0, 2)) * 60 + Number(ft.slice(3, 5));
      pts.forEach((p, i) => {
        if (!p[2]) return;
        const m = Number(p[2].slice(0, 2)) * 60 + Number(p[2].slice(3, 5));
        const d = Math.abs(m - ftMin);
        if (d < bestDiff) { bestDiff = d; bestI = i; }
      });
      if (bestI >= 0) {
        const tx = sx(bestI).toFixed(1);
        touchLine = `<line x1="${tx}" y1="${pt}" x2="${tx}" y2="${pt + priceH}" stroke="var(--up)" stroke-dasharray="2,2" stroke-opacity="0.7"/>`;
      }
    }

    const pricePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(p[0]).toFixed(1)}`).join(" ");
    const vwapPath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(" ");
    let idxPath = "";
    let started = false;
    idxVals.forEach((v, i) => {
      if (v === null) return;
      idxPath += `${started ? "L" : "M"}${sx(i).toFixed(1)},${sy(v).toFixed(1)} `;
      started = true;
    });

    const allCloses = pts.map(p => 100 * (1 + Number(p[0] || 0) / 100));
    const allVols = pts.map(p => Number(p[3] || 0));
    const isUpArr = pts.map((p, i) => (i === 0 ? p[0] >= 0 : p[0] >= pts[i - 1][0]));
    const stacked = renderStackedSubPanels({
      allCloses, allHighs: allCloses, allLows: allCloses, allVols, isUpArr,
      visStart: 0, visLen: n, pl, pr, cw, W,
      startTop, volH, macdH, kdjH, gapH,
      xMode: "point",
    });

    const t0 = pts[0][2] || "09:30";
    const tMid = pts[Math.floor(n / 2)][2] || "11:30";
    const tEnd = pts[n - 1][2] || "15:00";
    const timeLabels =
      `<text x="${pl}" y="${H - 4}" text-anchor="start" fill="var(--text-dim)" font-size="9.5">${t0}</text>` +
      `<text x="${(pl + cw / 2).toFixed(1)}" y="${H - 4}" text-anchor="middle" fill="var(--text-dim)" font-size="9.5">${tMid}</text>` +
      `<text x="${W - pr}" y="${H - 4}" text-anchor="end" fill="var(--text-dim)" font-size="9.5">${tEnd}</text>`;
    const stroke = (ip.close_pct ?? 0) >= 0 ? "var(--up)" : "var(--down)";
    const defLabel = `${ip.intraday_pattern || ""} ${scoreTxt}`.trim();

    return {
      tab: "intraday",
      kmap,
      defaultReadout: defLabel,
      tabsHtml,
      chartHtml: `
        <div class="lhc-chart-legend">
          <div class="lhc-chart-legend-dots">
            <span><i class="legend-dot" style="background:${stroke}"></i>分时</span>
            <span><i class="legend-dot" style="background:var(--warn)"></i>均线</span>
            ${idxPath ? `<span><i class="legend-dot" style="background:#38bdf8"></i>${refLabel}</span>` : ""}
          </div>
          <span class="lhc-live-readout" id="${readoutId}">${defLabel}</span>
        </div>
        <svg class="lhc-chart-svg" data-lhc-spark-code="1" viewBox="0 0 ${W} ${H}" data-w="${W}" data-pl="${pl}" data-pr="${pr}" data-pt="${pt}" data-ph="${priceH}" data-pb="${stacked.bottomY}" data-minv="${minV}" data-maxv="${maxV}">
          ${gridHtml}
          ${touchLine}
          ${idxPath ? `<path d="${idxPath}" fill="none" stroke="#38bdf8" stroke-width="1.2" stroke-dasharray="3,2" stroke-opacity="0.85"/>` : ""}
          <path d="${vwapPath}" fill="none" stroke="var(--warn)" stroke-width="1.25" stroke-opacity="0.9"/>
          <path d="${pricePath}" fill="none" stroke="${stroke}" stroke-width="1.85"/>
          ${stacked.svg}
          ${timeLabels}
          ${crosshairGroupHtml(stroke, { rPrice: 3.4, rVwap: 2.5, rIdx: 2.4, strokeWidth: 1.3, hasIdx: !!idxPath })}
        </svg>
      `,
    };
  }

  /** 绑定个股 7 周期交互图表事件（标签切换、悬停十字线与三副图读数、K线拖动翻页）。 */
  function bindStockChartPanel(opts) {
    const {
      containerEl,
      code,
      tab,
      ip,
      indexSparklines,
      kmapRaw,
      resolvedKmap,
      tabAttr = "data-lhc-tab",
      readoutId = "lhcLiveReadout",
      offsetMap,
      onTabSelect,
      onRedraw,
      onClickChart,
      onDragStateChange,
    } = opts;
    if (!containerEl) return;

    containerEl.querySelectorAll(`[${tabAttr}]`).forEach(btn => {
      btn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (btn.disabled) return;
        const nextTab = btn.getAttribute(tabAttr);
        if (nextTab && onTabSelect) onTabSelect(nextTab);
      };
    });

    if (typeof containerEl.querySelector !== "function") return;
    const chartSvg = containerEl.querySelector(".lhc-chart-svg");
    const readoutEl = containerEl.querySelector(`#${readoutId}`);
    const defaultReadoutHtml = readoutEl ? readoutEl.innerHTML : "";
    if (!chartSvg) return;

    if (onClickChart) {
      chartSvg.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        onClickChart(tab);
      };
    }

    if (tab !== "intraday" && resolvedKmap[tab] && resolvedKmap[tab].length >= 2) {
      const hasStockKlinePrice = !!(kmapRaw && kmapRaw[tab] && kmapRaw[tab].length >= 2);
      const useRealYuanVol = hasStockKlinePrice && (resolvedKmap[tab].some(b => Number(b.a || 0) > 0));
      bindKlinePanelInteractions({
        containerEl,
        chartSvg,
        bars: resolvedKmap[tab],
        tab,
        winSize: 64,
        priceDecimals: 2,
        volUnit: useRealYuanVol ? "亿" : "",
        hitSelector: ".lhc-kline-hit[data-vis-idx]",
        readoutEl,
        defaultReadout: defaultReadoutHtml,
        offsetMap,
        offKey: `${code}:${tab}`,
        onRedraw,
        onDragStateChange,
      });
    } else if (ip && ip.sparkline && ip.sparkline.length >= 2) {
      const pts = ip.sparkline;
      const intraCloses = pts.map(p => 100 * (1 + Number(p[0] || 0) / 100));
      const indData = calcSeriesIndicators(intraCloses);
      chartSvg.onmousemove = (e) => {
        const info = App.ui.updateIntradayCrosshair(chartSvg, e.clientX, ip, indexSparklines);
        if (!info) return;
        const { idx, pt, hhmm, idxVal } = info;
        if (readoutEl) {
          readoutEl.innerHTML =
            `<b>${hhmm}</b> <span class="${pt[0] >= 0 ? 'up' : 'down'}">${pt[0] >= 0 ? '+' : ''}${Number(pt[0]).toFixed(2)}%</span>` +
            ` 均<span style="color:var(--warn)">${pt[1] >= 0 ? '+' : ''}${Number(pt[1]).toFixed(2)}%</span>` +
            (idxVal !== null ? ` 盘<span style="color:#38bdf8">${idxVal >= 0 ? '+' : ''}${Number(idxVal).toFixed(2)}%</span>` : "");
        }
        App.ui.updateSubPanelReadouts(chartSvg, indData, idx, pt[3] !== undefined ? String(Math.round(Number(pt[3]))) : "-");
      };
      chartSvg.onmouseleave = () => {
        App.ui.hideIntradayCrosshair(chartSvg);
        App.ui.resetSubPanelReadouts(chartSvg);
        if (readoutEl) readoutEl.innerHTML = defaultReadoutHtml;
      };
    }
  }

  Object.assign(Charts, {
    renderHelpBtn,
    crosshairGroupHtml,
    calcSeriesIndicators,
    renderStackedSubPanels,
    getMiniKlineWindow,
    resampleEntriesTo5mBars,
    resampleSparklineTo5mBars,
    align5mVolsToIntraday,
    renderKlinePanelHtml,
    bindKlinePanelInteractions,
    resolveStockKmap,
    getStockTfDefs,
    renderStockChartPanel,
    bindStockChartPanel,
  });

  App.ui = {
    positionFloatingCard,
    bindHelpTips,
    hideHelpPopover,
    hideIntradayCrosshair,
    updateIntradayCrosshair,
    showSparkTipForEl,
    updateSubPanelReadouts,
    resetSubPanelReadouts,
  };
  App.interactions = App.interactions || {};
  App.interactions.bindHelpTips = bindHelpTips;
  App.interactions.hideHelpPopover = hideHelpPopover;
})();
