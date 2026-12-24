/* 第四部分：四、题材个股角色拆解和分时复盘（级联筛选 + 联动叠加分析 + 缩略分时 + 7周期交互弹窗） */
(function () {
  const App = window.ReviewApp;
  const Charts = window.ReportCharts;
  let activeModalSessionId = 0;

  function renderSparkline(points, closePct, code) {
    if (!points || points.length < 2) return '<span class="muted">-</span>';
    const w = 122, h = 36, pad = 3;
    const vals = points.flatMap(p => [p[0], p[1]]);
    let minV = Math.min(0, ...vals), maxV = Math.max(0, ...vals);
    if (maxV - minV < 1) { maxV += 1; minV -= 1; }
    const sx = i => pad + (i / (points.length - 1)) * (w - pad * 2);
    const sy = v => h - pad - ((v - minV) / (maxV - minV)) * (h - pad * 2);
    const zeroY = sy(0);
    const pricePath = points.map((p, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(p[0]).toFixed(1)}`).join(" ");
    const vwapPath = points.map((p, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(" ");
    const stroke = closePct >= 0 ? "var(--up)" : "var(--down)";
    return `<div class="spark-wrap" data-spark-code="${code || ""}" title="悬停查看十字线与分钟级读数 · 点击展开7周期交互图"><svg class="spark-svg" viewBox="0 0 ${w} ${h}" data-w="${w}" data-pl="${pad}" data-pr="${pad}" data-pt="${pad}" data-ph="${h - pad * 2}" data-pb="${h - pad}" data-minv="${minV}" data-maxv="${maxV}">
      <line x1="${pad}" y1="${zeroY.toFixed(1)}" x2="${w - pad}" y2="${zeroY.toFixed(1)}" stroke="var(--border)" stroke-dasharray="2,2" stroke-width="1"/>
      <path d="${vwapPath}" fill="none" stroke="var(--warn)" stroke-width="1" stroke-opacity="0.85"/>
      <path d="${pricePath}" fill="none" stroke="${stroke}" stroke-width="1.65"/>
      ${Charts.crosshairGroupHtml(stroke, { rPrice: 2.7, rVwap: 2.0, strokeWidth: 1.0 })}
    </svg></div>`;
  }

  App.sections.renderRolesSection = function (D, ctx) {
    const { stageClass, roleBadge, fmtPct, scoreColor } = App.utils;
    const {
      activeThemeKey,
      activeStageFilter,
      activeRoleFilter,
      onlyWatchFilter,
      roleSortCol,
      roleSortAsc,
      showLinkagePanel,
      starredCodes,
    } = App.state;
    const {
      roleSections,
      stageOptions,
      stageCounts,
      visibleThemes,
      roleOptions,
      roleCounts,
      baseRoleCount,
      watchSet,
      curSec,
      filteredCards,
      intradayMap,
    } = ctx;

    const sortArrow = (col) => roleSortCol === col
      ? `<span class="sort-ind">${roleSortAsc ? "▲" : "▼"}</span>`
      : `<span class="sort-ind" style="opacity:0.35">⇅</span>`;
    const hasActiveFilter = activeStageFilter !== "全部" || activeRoleFilter !== "全部" || onlyWatchFilter || roleSortCol !== "default";
    const linkagePack = showLinkagePanel
      ? (App.sections.renderThemeLinkagePanel ? App.sections.renderThemeLinkagePanel(filteredCards, intradayMap, D.index_sparklines || {}, D) : { html: "", ordered: [], selectedCards: [], colorMap: {} })
      : { html: "", ordered: [], selectedCards: [], colorMap: {} };

    return `
      <div class="section" id="rolesSection">
        <div class="section-head">
          <div class="section-title">四、题材个股角色拆解和分时复盘 ${Charts.renderHelpBtn("先按炒作阶段筛选，再选定细分题材（或看全部汇总）并结合个股角色与联动分时叠加图，查看题材内启动顺序、梯度层次与1分钟强弱。")}</div>
        </div>

        <div class="filter-panel">
          <div class="filter-row">
            <span class="filter-label">炒作阶段</span>
            <div class="tabs">
              ${stageOptions.map(st => {
                const cnt = st === "全部" ? roleSections.length : (stageCounts[st] || 0);
                const label = st === "全部" ? `全部阶段 (${cnt})` : `${st} (${cnt})`;
                return `<button type="button" class="tab-btn ${activeStageFilter === st ? "active" : ""}" data-stage="${st}">${label}</button>`;
              }).join("")}
            </div>
          </div>
          <div class="filter-row">
            <span class="filter-label">炒作题材</span>
            <div class="tabs">
              <button type="button" class="tab-btn ${activeThemeKey === "all" ? "active" : ""}" data-key="all">${activeStageFilter === "全部" ? `全部题材 (${visibleThemes.length})` : `全部${activeStageFilter} (${visibleThemes.length})`}</button>
              ${visibleThemes.map(s => {
                const cornerBadge = s.isEbb
                  ? `<span class="tab-corner-badge">老主线</span>`
                  : (s.isFocus ? `<span class="tab-corner-badge tab-corner-focus">重点关注</span>` : "");
                const titleAttr = s.isFocus && s.focusTip ? ` title="${s.focusTip}"` : "";
                return `<button type="button" class="tab-btn ${activeThemeKey === s.key ? "active" : ""}" data-key="${s.key}"${titleAttr}>${watchSet.has(s.concept) ? "★ " : ""}${s.title} <span class="tab-cnt">(${(s.cards || []).length})</span>${cornerBadge}</button>`;
              }).join("")}
            </div>
          </div>
          <div class="filter-row">
            <span class="filter-label">个股角色</span>
            <div class="tabs">
              ${roleOptions.map(r => {
                const cnt = r === "全部" ? baseRoleCount : (roleCounts[r] || 0);
                const isDisabled = r !== "全部" && cnt === 0;
                const label = r === "全部" ? `全部角色 (${cnt})` : `${r} (${cnt})`;
                return `<button type="button" class="tab-btn ${activeRoleFilter === r ? "active" : ""}" data-role="${r}" ${isDisabled ? "disabled" : ""}>${label}</button>`;
              }).join("")}
              <button type="button" class="tab-btn ${onlyWatchFilter ? "active" : ""}" data-only-watch="1" title="仅显示标星个股与 --watch 关注题材">★ 仅看关注/星标${starredCodes.size ? ` (${starredCodes.size})` : ""}</button>
              ${hasActiveFilter ? `<button type="button" class="tab-btn tab-btn-reset" data-reset-roles="1" title="清除当前阶段/角色/星标与排序筛选">↺ 重置筛选</button>` : ""}
            </div>
          </div>
        </div>

        <div class="card roles-summary-card">
          <div class="roles-summary-top">
            <div class="roles-summary-meta">
              ${activeThemeKey === "all" ? `
                <b style="font-size:15px">${activeStageFilter === "全部" ? "全部主线题材汇总" : `${activeStageFilter}题材汇总（${visibleThemes.length}个题材）`}</b>
                <span class="badge ${activeStageFilter === "全部" ? "" : stageClass(activeStageFilter)}">${activeStageFilter === "全部" ? "全部阶段" : activeStageFilter}</span>
              ` : (curSec ? `
                <b style="font-size:15px">${curSec.title}</b>
                ${curSec.isFocus ? `<span class="tag tag-focus" title="${curSec.focusTip || "重点关注"}">重点关注</span>` : ""}
                ${curSec.isEbb ? `<span class="tag">老主线</span>` : ""}
                <span class="badge ${stageClass(curSec.stage)}">${curSec.stage}（${curSec.sub_label}）</span>
              ` : "")}
              <span class="tag tag-driver">角色：${activeRoleFilter === "全部" ? "全部角色" : activeRoleFilter}</span>
              <span class="muted mono" style="font-size:12px">共 ${filteredCards.length} 只标的</span>
              ${!D.has_intraday ? `<span class="tag">当日未采集 1 分钟分时</span>` : ""}
            </div>
            <button type="button" class="hl-btn ${showLinkagePanel ? 'active' : ''}" data-toggle-linkage="1" title="展开或收起题材内多股分时叠加与上涨顺序时间轴">📊 分时叠加与上涨顺序 ${showLinkagePanel ? "▴" : "▾"}</button>
          </div>
          ${(activeThemeKey !== "all" && curSec && curSec.reasons && curSec.reasons.length) ? `<div class="muted" style="font-size:12px;margin-top:6px">${curSec.reasons.join(" ｜ ")}</div>` : ""}
        </div>

        ${linkagePack.html}

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>角色定位</th>
                <th>标的${activeThemeKey === "all" ? " / 所属题材" : ""}</th>
                <th class="sortable" data-sort="lb">地位 / 连板${sortArrow("lb")}</th>
                <th class="num sortable" data-sort="pct">涨跌${sortArrow("pct")} / <span data-sort="amount">量能${sortArrow("amount")}</span></th>
                <th>1分钟分时 <span class="sortable th-sub-sort" data-sort="seal" title="按首次封板时间排序">首封${sortArrow("seal")}</span> ${Charts.renderHelpBtn("缩略图下方显示首封时间与开→收振幅；悬停查看十字线读数，点击展开7周期交互图")}</th>
                <th class="sortable" data-sort="score">分时形态(分)${sortArrow("score")}</th>
                <th class="num sortable" data-sort="seal_amt">收盘封板资金${sortArrow("seal_amt")}</th>
                <th>大盘共振</th>
                <th>特征与主驱动标注</th>
              </tr>
            </thead>
            <tbody>
              ${filteredCards.length ? filteredCards.map(c => {
                const ip = intradayMap[c.code];
                const isStarred = starredCodes.has(c.code);
                const sparkSvg = ip && ip.sparkline && ip.sparkline.length
                  ? renderSparkline(ip.sparkline, ip.close_pct, c.code)
                  : `<span class="muted" style="font-size:11px">暂无分时</span>`;
                const sealMeta = ip
                  ? `首封 ${c.seal_fmt || "-"} · ${ip.open_pct >= 0 ? "+" : ""}${Number(ip.open_pct).toFixed(1)}%→${fmtPct(ip.close_pct)}`
                  : `首封 ${c.seal_fmt || "-"}`;
                const sparkHtml = `
                  <div class="spark-cell-wrap">
                    ${sparkSvg}
                    <div class="spark-meta-strip mono">${sealMeta}</div>
                  </div>
                `;
                const patternScoreHtml = ip
                  ? `<b>${ip.intraday_pattern || c.intraday_pattern || "-"}</b><br><span class="mono" style="color:${scoreColor(ip.intraday_score)}">${ip.intraday_score !== null && ip.intraday_score !== undefined ? Number(ip.intraday_score).toFixed(0) + "分" : "-"}</span>`
                  : (c.intraday_pattern ? `${c.intraday_pattern} <b class="mono" style="color:${scoreColor(c.intraday_score)}">${c.intraday_score}</b>` : "-");
                const closeSealAmt = (c.seal_amount_yi !== undefined && c.seal_amount_yi !== null)
                  ? Number(c.seal_amount_yi)
                  : (ip && ip.seal_amount_yi !== undefined && ip.seal_amount_yi !== null ? Number(ip.seal_amount_yi) : null);
                const closeSealTxt = (closeSealAmt !== null && closeSealAmt > 0) ? `${closeSealAmt.toFixed(2)}亿` : "-";
                const sealAmtCellHtml = `<span class="mono">${closeSealTxt}</span>`;
                const resTag = ip ? (ip.index_resonance_tag || "-") : "-";
                const resMove = ip && ip.index_move_during_pullup_pct !== null && ip.index_move_during_pullup_pct !== undefined
                  ? ` (${ip.index_move_during_pullup_pct >= 0 ? "+" : ""}${Number(ip.index_move_during_pullup_pct).toFixed(2)}%)`
                  : "";
                const resHtml = ip
                  ? `<span class="tag ${resTag.includes('逆势破局') ? 'tag-hot' : resTag.includes('核按钮') ? 'tag-alert' : ''}">${resTag}${resMove}</span>`
                  : "-";
                const conceptsBadge = (activeThemeKey === "all" && c._concepts && c._concepts.length)
                  ? `<div style="margin-top:2px">${c._concepts.map(cn => `<span class="tag tag-driver">${cn}</span>`).join("")}</div>`
                  : "";
                return `
                  <tr>
                    <td>${roleBadge(c.role)}</td>
                    <td><button class="star-btn ${isStarred ? 'starred' : ''}" data-star="${c.code}" title="标星关注">${isStarred ? "★" : "☆"}</button><b>${c.name}</b><br><span class="mono muted" style="font-size:11px;margin-left:18px">${c.code}</span>${conceptsBadge}</td>
                    <td>${c.status} · <b>${c.lb_days}板</b></td>
                    <td class="num">${fmtPct(c.pct_chg)}<br><span class="muted mono" style="font-size:11px">${Number(c.amount_yi).toFixed(1)}亿 / 流${Number(c.float_mv_yi).toFixed(0)}亿</span></td>
                    <td>${sparkHtml}</td>
                    <td>${patternScoreHtml}</td>
                    <td class="num">${sealAmtCellHtml}</td>
                    <td>${resHtml}</td>
                    <td>${(c.sub_tags || []).map(t => `<span class="tag ${t.startsWith('主驱动') ? 'tag-driver' : t.includes('跌停') || t.includes('大面') ? 'tag-alert' : t.includes('弹性') || t.includes('一字') ? 'tag-hot' : ''}">${t}</span>`).join("")}</td>
                  </tr>
                `;
              }).join("") : `<tr><td colspan="9" class="muted" style="text-align:center;padding:24px">当前筛选条件下暂无标的</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;
  };

  function _modalStockPrefix(code) {
    const c = String(code || "").trim();
    if (/^(6|900)/.test(c)) return "sh";
    if (/^(4|8|92)/.test(c)) return "bj";
    return "sz";
  }

  function _resolveModalStockMeta(code, cardMeta) {
    const meta = Object.assign({ code }, cardMeta || {});
    const D = App.state && App.state.currentData;
    if ((!meta.close || meta.pct_chg === undefined || meta.seal_amount_yi === undefined) && D && D.ladder && D.ladder.levels) {
      for (const lvl of D.ladder.levels) {
        const hit = (lvl.stocks || []).find(x => x && x.code === code);
        if (hit) {
          if (!meta.name) meta.name = hit.name;
          if (meta.close === undefined || meta.close === null) meta.close = hit.close;
          if (meta.pct_chg === undefined || meta.pct_chg === null) meta.pct_chg = hit.pct_chg;
          if (meta.seal_amount_yi === undefined || meta.seal_amount_yi === null) meta.seal_amount_yi = hit.seal_amount_yi;
          break;
        }
      }
    }
    return meta;
  }

  function openIntradayModal(code, cardMeta, ip, idxSparklines) {
    const { roleBadge, scoreColor } = App.utils;
    const { intradayModal, sparkTooltip, ladderHoverCard } = App.dom;
    if (!intradayModal) return;
    const effDate = (App.state && (App.state.currentDate || (App.state.currentData && App.state.currentData.trade_date))) || "";
    const stockMeta = _resolveModalStockMeta(code, cardMeta);
    const getKmap = () => ({
      "5m": App.data.getStockTfBars(code, "5m", effDate),
      "15m": App.data.getStockTfBars(code, "15m", effDate),
      "60m": App.data.getStockTfBars(code, "60m", effDate),
      daily: App.data.getStockTfBars(code, "daily", effDate),
      weekly: App.data.getStockTfBars(code, "weekly", effDate),
      monthly: App.data.getStockTfBars(code, "monthly", effDate),
    });
    if (!ip && !getKmap().daily.length && !getKmap()["5m"].length) return;

    if (sparkTooltip) sparkTooltip.style.display = "none";
    if (ladderHoverCard) ladderHoverCard.style.display = "none";

    const titleName = stockMeta.name || code;
    const roleHtml = stockMeta.role ? roleBadge(stockMeta.role) : "";
    const emPrefix = _modalStockPrefix(code);
    const emHref = emPrefix === "bj"
      ? `https://quote.eastmoney.com/bj/${code}.html`
      : `https://quote.eastmoney.com/${emPrefix}${code}.html`;
    const modalOffsets = {};
    const sessionId = ++activeModalSessionId;
    let curTab = (cardMeta && cardMeta.initialTab) || "intraday";
    let requestedTab = curTab;

    const closeModal = () => {
      activeModalSessionId += 1;
      intradayModal.style.display = "none";
      if (sparkTooltip) sparkTooltip.style.display = "none";
    };

    const renderModalBody = (tab) => {
      const kmapRaw = getKmap();
      const resolvedKmap = Charts.resolveStockKmap(stockMeta, ip, kmapRaw);
      const rendered = Charts.renderStockChartPanel({
        stockMeta,
        ip,
        indexSparklines: idxSparklines,
        klineByTf: kmapRaw,
        activeTab: tab,
        tfOffset: modalOffsets[`${code}:${tab}`] || 0,
        tabAttr: "data-modal-tab",
        readoutId: "modalLiveReadout",
      });
      curTab = rendered.tab;

      const pctNum = stockMeta.pct_chg !== undefined && stockMeta.pct_chg !== null
        ? Number(stockMeta.pct_chg)
        : (ip && ip.close_pct !== undefined ? Number(ip.close_pct) : null);
      const pctStr = pctNum !== null ? `${pctNum >= 0 ? "+" : ""}${pctNum.toFixed(2)}%` : "";
      const closeStr = stockMeta.close !== undefined && stockMeta.close !== null ? `¥${Number(stockMeta.close).toFixed(2)}` : "";
      const clSealVal = (stockMeta.seal_amount_yi != null)
        ? Number(stockMeta.seal_amount_yi)
        : (ip && ip.seal_amount_yi != null ? Number(ip.seal_amount_yi) : null);

      const metricsGridHtml = ip ? `
        <div class="modal-metrics-grid">
          <div class="modal-kv"><div class="modal-kv-k">开 → 收 (最高 / 最低)</div><div class="modal-kv-v">${Number(ip.open_pct).toFixed(2)}% → ${Number(ip.close_pct).toFixed(2)}% (${Number(ip.high_pct ?? ip.close_pct).toFixed(1)}% / ${Number(ip.low_pct).toFixed(1)}%)</div></div>
          <div class="modal-kv"><div class="modal-kv-k">日内均线(VWAP)占比 / 偏离</div><div class="modal-kv-v">${ip.above_vwap_ratio_pct !== null ? Number(ip.above_vwap_ratio_pct).toFixed(1) + "%" : "-"} / ${ip.close_vs_vwap_pct !== null && ip.close_vs_vwap_pct !== undefined ? Number(ip.close_vs_vwap_pct).toFixed(2) + "%" : "-"}</div></div>
          <div class="modal-kv"><div class="modal-kv-k">首触涨停 / 拉升 / 封板时长</div><div class="modal-kv-v">${ip.first_touch_time || "-"} · ${ip.pullup_minutes !== null && ip.pullup_minutes !== undefined ? ip.pullup_minutes + "分" : "-"} · 封${ip.sealed_minutes || 0}分</div></div>
          <div class="modal-kv"><div class="modal-kv-k">触板最大回撤 / 早盘3分</div><div class="modal-kv-v">${ip.max_retrace_after_touch_pct !== null ? Number(ip.max_retrace_after_touch_pct).toFixed(2) + "%" : "-"} / ${ip.open_3m_amount_yi !== null ? Number(ip.open_3m_amount_yi).toFixed(2) + "亿(" + Number(ip.open_3m_ratio_pct || 0).toFixed(0) + "%)" : "-"}</div></div>
          <div class="modal-kv"><div class="modal-kv-k">收盘封板资金</div><div class="modal-kv-v">${(clSealVal !== null && clSealVal > 0) ? clSealVal.toFixed(2) + "亿" : "-"}</div></div>
          <div class="modal-kv"><div class="modal-kv-k">上午成交占比 / 尾盘30分</div><div class="modal-kv-v">${ip.am_amount_ratio_pct !== null && ip.am_amount_ratio_pct !== undefined ? Number(ip.am_amount_ratio_pct).toFixed(1) + "%" : "-"} / 占${ip.tail_30m_amount_ratio_pct !== null && ip.tail_30m_amount_ratio_pct !== undefined ? Number(ip.tail_30m_amount_ratio_pct).toFixed(1) + "%" : "-"} (${ip.tail_30m_chg_pct !== null && ip.tail_30m_chg_pct !== undefined ? Number(ip.tail_30m_chg_pct).toFixed(2) + "%" : "-"})</div></div>
          <div class="modal-kv"><div class="modal-kv-k">参考次日观察点</div><div class="modal-kv-v" style="font-family:var(--sans);font-size:11px;font-weight:500">${ip.next_day_bid_anchor || "-"}</div></div>
        </div>
      ` : "";

      intradayModal.innerHTML = `
        <div class="modal-card">
          <div class="modal-head">
            <div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <b style="font-size:18px">${titleName}</b>
                <span class="mono muted">${code}</span>
                ${roleHtml}
                <a class="ihc-em-link" href="${emHref}" target="_blank" rel="noopener noreferrer" title="查看完整K线行情">东财行情 ↗</a>
                ${ip ? `<span class="tag">${ip.intraday_pattern || "-"}</span>` : ""}
                ${ip && ip.intraday_score !== null ? `<b class="mono" style="color:${scoreColor(ip.intraday_score)}">${Number(ip.intraday_score).toFixed(0)}分</b>` : ""}
                ${pctStr ? `<b class="mono ${pctNum >= 0 ? 'up' : 'down'}">${pctStr}</b>` : ""}
                ${closeStr ? `<span class="mono muted">${closeStr}</span>` : ""}
              </div>
              ${ip ? `
                <div class="muted" style="font-size:12px;margin-top:4px">
                  大盘共振：<b style="color:var(--text)">${ip.index_resonance_tag || "-"}</b>
                  ${ip.index_move_during_pullup_pct !== null && ip.index_move_during_pullup_pct !== undefined ? `（拉升段大盘 ${ip.index_move_during_pullup_pct >= 0 ? "+" : ""}${Number(ip.index_move_during_pullup_pct).toFixed(2)}%）` : ""}
                </div>
              ` : ""}
            </div>
            <button class="modal-close" id="modalCloseBtn">✕ 关闭</button>
          </div>
          ${rendered.tabsHtml}
          <div class="modal-chart-wrap">${rendered.chartHtml}</div>
          ${metricsGridHtml}
        </div>
      `;

      const closeBtn = document.getElementById("modalCloseBtn");
      if (closeBtn) closeBtn.onclick = closeModal;

      Charts.bindStockChartPanel({
        containerEl: intradayModal,
        code,
        tab: curTab,
        ip,
        indexSparklines: idxSparklines,
        kmapRaw,
        resolvedKmap,
        tabAttr: "data-modal-tab",
        readoutId: "modalLiveReadout",
        offsetMap: modalOffsets,
        onTabSelect: (nextTab) => {
          requestedTab = nextTab;
          renderModalBody(nextTab);
        },
        onRedraw: () => renderModalBody(curTab),
      });
    };

    intradayModal.style.display = "flex";
    intradayModal.onclick = (e) => { if (e && e.target === intradayModal) closeModal(); };
    renderModalBody(requestedTab);

    const needRefresh = App.data && App.data.needsStockKlineRefresh
      ? App.data.needsStockKlineRefresh(code, effDate)
      : !getKmap().daily.length;
    if (needRefresh && App.data && App.data.ensureStockKline) {
      App.data.ensureStockKline(code, effDate).then(loaded => {
        if (loaded && activeModalSessionId === sessionId && intradayModal.style.display === "flex") {
          renderModalBody(requestedTab);
        }
      }).catch(() => {});
    }
  }

  function bindSparkInteractions(cards, intradayMap, idxSparklines) {
    const sparkTooltip = App.dom.sparkTooltip;
    const cardByCode = {};
    (cards || []).forEach(c => { cardByCode[c.code] = c; });
    document.querySelectorAll(".spark-wrap[data-spark-code]").forEach(el => {
      const code = el.getAttribute("data-spark-code");
      const ip = intradayMap[code];
      if (!ip) return;
      el.onmousemove = (e) => App.ui.showSparkTipForEl(el, code, e.clientX, e.clientY, ip, idxSparklines);
      el.onmouseleave = () => {
        App.ui.hideIntradayCrosshair(el);
        if (sparkTooltip) sparkTooltip.style.display = "none";
      };
      el.onclick = () => openIntradayModal(code, cardByCode[code], ip, idxSparklines);
    });
  }

  Object.assign(Charts, { renderSparkline });
  App.interactions.openIntradayModal = openIntradayModal;
  App.interactions.bindSparkInteractions = bindSparkInteractions;
})();
