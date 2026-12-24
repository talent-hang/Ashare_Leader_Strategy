/* 第二部分：二、连板天梯图与放大版个股悬浮图（500ms悬停、分时/5分钟、量能/MACD/KDJ三指标堆叠） */
(function () {
  const App = window.ReviewApp;
  const Charts = window.ReportCharts;

  function boardBadgeHtml(s) {
    let bt = (s && s.board_type) || "";
    if (!bt && s) {
      if (s.is_one_word) bt = "一字";
      else if (s.open_times > 0) bt = `${s.open_times}炸`;
      else if ((s.seal_sort || "150000") <= "093500") bt = "秒板";
      else if ((s.seal_sort || "150000") >= "143000") bt = "尾盘";
      else bt = "换手";
    }
    let cls = "bt-turn";
    if (bt === "一字") cls = "bt-oneword";
    else if (bt === "T字") cls = "bt-t";
    else if (bt.includes("炸")) cls = "bt-zb";
    else if (bt === "秒板") cls = "bt-fast";
    else if (bt === "尾盘") cls = "bt-tail";
    return `<span class="board-badge ${cls}">${bt || "-"}</span>`;
  }

  function renderLadder(ladder, conceptKeyMap, options) {
    if (!ladder || !Array.isArray(ladder.levels)) return "";
    const opts = options || {};
    const keyMap = conceptKeyMap || {};
    const hlConcept = opts.highlightConcept || "";
    const firstMode = opts.firstBoardMode || "all";
    const themeCodeSets = opts.themeCodeSets || {};
    const watchSet = new Set(opts.watchConcepts || []);
    const focusMetaMap = opts.focusMetaMap || {};
    const starredCodes = opts.starredCodes || new Set();
    const maxLb = ladder.levels.length ? ladder.levels[0].lb_days : 0;

    const countLadderMatches = (cn) => {
      const codeSet = themeCodeSets[cn];
      let n = 0;
      ladder.levels.forEach(lvl => {
        (lvl.stocks || []).forEach(s => {
          if ((s.concepts && s.concepts.includes(cn)) || s.concept_tag === cn || (codeSet && codeSet.has(s.code))) {
            n += 1;
          }
        });
      });
      return n;
    };

    const hlItems = [];
    const seenHl = new Set();
    const sec3Themes = Array.isArray(opts.themes) ? opts.themes : [];
    const sec3Ebb = Array.isArray(opts.ebbMainlines) ? opts.ebbMainlines : [];
    if (sec3Themes.length || sec3Ebb.length) {
      sec3Themes.forEach(t => {
        if (!t || !t.concept || seenHl.has(t.concept)) return;
        seenHl.add(t.concept);
        hlItems.push({ concept: t.concept, count: countLadderMatches(t.concept), isEbb: false });
      });
      sec3Ebb.forEach(em => {
        if (!em || !em.concept || seenHl.has(em.concept)) return;
        const cnt = countLadderMatches(em.concept);
        if (cnt > 0) {
          seenHl.add(em.concept);
          hlItems.push({ concept: em.concept, count: cnt, isEbb: true });
        }
      });
    } else {
      const conceptCounts = new Map();
      ladder.levels.forEach(lvl => {
        (lvl.stocks || []).forEach(s => {
          const list = (s.concepts && s.concepts.length) ? s.concepts : (s.concept_tag ? [s.concept_tag] : []);
          list.forEach(cn => {
            if (keyMap[cn]) conceptCounts.set(cn, (conceptCounts.get(cn) || 0) + 1);
          });
        });
      });
      Array.from(conceptCounts.entries())
        .sort((a, b) => b[1] - a[1])
        .slice(0, 10)
        .forEach(([cn, cnt]) => hlItems.push({ concept: cn, count: cnt, isEbb: false }));
    }

    const firstLevel = ladder.levels.find(l => l.lb_days === 1);
    const firstTotal = firstLevel ? firstLevel.count : ladder.first_board_count;
    const early10Count = firstLevel
      ? (firstLevel.stocks || []).filter(s => (s.seal_sort || "150000") <= "100000").length
      : 0;

    const hlToolbarHtml = `
      <div class="ladder-toolbar">
        <div class="ladder-hl-group">
          <span class="muted" style="font-size:11px;font-weight:700">同题材梯队高亮：</span>
          <button class="hl-btn ${hlConcept === "" ? "active" : ""}" data-ladder-hl="">全部显示</button>
          ${hlItems.map(item => {
            const cn = item.concept;
            const star = watchSet.has(cn) ? "★ " : "";
            const focusTip = (!item.isEbb && focusMetaMap[cn]) || "";
            const badge = item.isEbb
              ? `<span class="hl-corner-badge">老主线</span>`
              : (focusTip ? `<span class="hl-corner-badge hl-corner-focus">重点关注</span>` : "");
            const titleAttr = focusTip ? ` title="${focusTip}"` : "";
            return `<button class="hl-btn ${hlConcept === cn ? "active" : ""}" data-ladder-hl="${cn}"${titleAttr}>${star}${cn} (${item.count})${badge}</button>`;
          }).join("")}
        </div>
        ${firstTotal > 0 ? `
          <div class="ladder-hl-group">
            <span class="muted" style="font-size:11px;font-weight:700">首板视图：</span>
            <button class="hl-btn ${firstMode === "all" ? "active" : ""}" data-first-mode="all">全部 (${firstTotal})</button>
            <button class="hl-btn ${firstMode === "early10" ? "active" : ""}" data-first-mode="early10">10:00前 (${early10Count})</button>
            <button class="hl-btn ${firstMode === "collapsed" ? "active" : ""}" data-first-mode="collapsed">收起首板</button>
          </div>
        ` : ""}
      </div>
    `;

    const hlCodeSet = hlConcept ? (themeCodeSets[hlConcept] || new Set()) : null;
    const rungMeta = (lb) => {
      if (lb >= maxLb && maxLb >= 4) return { cls: "rung-crown", icon: "👑", label: `${lb}板` };
      if (lb >= 5) return { cls: "rung-crown", icon: "👑", label: `${lb}板` };
      if (lb === 4) return { cls: "rung-high", icon: "🚀", label: "4板" };
      if (lb === 3) return { cls: "rung-mid", icon: "🔥", label: "3板" };
      if (lb === 2) return { cls: "rung-two", icon: "⚡", label: "2板" };
      return { cls: "rung-first", icon: "✦", label: "首板" };
    };

    const rowsHtml = ladder.levels.length
      ? ladder.levels.map(lvl => {
          const rm = rungMeta(lvl.lb_days);
          let stocksToShow = lvl.stocks || [];
          let collapsedHint = "";
          if (lvl.lb_days === 1) {
            if (firstMode === "collapsed") {
              collapsedHint = `<div class="muted" style="font-size:12px;padding:6px 4px">已收起当日 ${lvl.count} 只首板个股（上方可切换「全部」或「10:00前」查看）。</div>`;
            } else if (firstMode === "early10") {
              stocksToShow = stocksToShow.filter(s => (s.seal_sort || "150000") <= "100000");
            }
          }

          const pillsHtml = collapsedHint || stocksToShow.map(s => {
            const tagName = s.concept_tag || s.industry || "";
            const targetKey = (s.concept_tag && keyMap[s.concept_tag]) || keyMap[tagName] || "";
            const conceptHtml = tagName
              ? (targetKey
                  ? `<span class="pill-concept jump-link" data-jump-theme="${targetKey}" title="点击查看「${tagName}」角色拆解与1分钟分时"># ${tagName}</span>`
                  : `<span class="pill-concept" title="${tagName}"># ${tagName}</span>`)
              : `<span class="pill-concept">-</span>`;

            let hlClass = "";
            if (hlConcept) {
              const matched = (s.concepts && s.concepts.includes(hlConcept))
                || s.concept_tag === hlConcept
                || (hlCodeSet && hlCodeSet.has(s.code));
              hlClass = matched ? "pill-hl" : "pill-dim";
            }
            const starHtml = starredCodes.has(s.code) ? `<span style="color:var(--warn)" title="已标星重点">★</span>` : "";
            const isEarly = (s.seal_sort || "150000") <= "094500";
            const amtVal = Number(s.amount_yi || 0);
            const isBigAmt = amtVal >= 10.0;
            const pillCls = `stock-pill ${lvl.lb_days >= 4 ? "pill-top" : ""} ${s.is_one_word ? "pill-oneword" : ""} ${hlClass}`;
            return `
              <div class="${pillCls}" data-ladder-code="${s.code}">
                <div class="pill-head">
                  <span class="pill-title">${starHtml}<span class="pill-name" title="${s.name} ${s.code}">${s.name}</span><span class="pill-code">${s.code}</span></span>
                  ${boardBadgeHtml(s)}
                </div>
                <div class="pill-stats-row">
                  <span class="pill-chip ${isEarly ? 'chip-early' : ''}" title="首次封板时间">⏱ ${s.seal_fmt || "-"}</span>
                  <span class="pill-chip ${isBigAmt ? 'chip-amt-big' : ''}" title="全天成交额">¥ ${amtVal.toFixed(1)}亿</span>
                </div>
                <div class="pill-foot">${conceptHtml}</div>
              </div>
            `;
          }).join("");

          const countLabel = (lvl.lb_days === 1 && firstMode === "early10")
            ? `${stocksToShow.length}/${lvl.count} 家`
            : `${lvl.count} 家`;
          return `
            <div class="ladder-row" id="ladder-lb-${lvl.lb_days}">
              <div class="ladder-rung ${rm.cls}">
                <span class="ladder-rung-icon">${rm.icon}</span>
                <span class="ladder-rung-lb">${rm.label}</span>
                <span class="ladder-rung-cnt">${countLabel}</span>
              </div>
              <div class="ladder-pills">${pillsHtml}</div>
            </div>
          `;
        }).join("")
      : `<div class="muted" style="font-size:12px;padding:8px 0">当日无涨停数据。</div>`;

    return `
      <div class="section" id="sec-ladder">
        <div class="section-head">
          <div class="section-title">三、连板天梯图 ${Charts.renderHelpBtn("承接第二章细分题材炒作，组内按首次封板时间升序；悬停 500ms 展开放大版悬浮图（当日分时/5分钟/15分钟/60分钟/日线/周线/月线，底部含个股封板与筹码明细及量能/MACD/KDJ）；点击卡片弹窗完全一致，点击蓝色 #题材 跳转下方角色拆解")}</div>
          <span class="muted" style="font-size:12px">
            总涨停 <b class="up">${ladder.total_zt}</b> ｜ 连板 <b>${ladder.multi_board_count}</b> ｜ 首板 <b>${ladder.first_board_count}</b>
          </span>
        </div>
        <div class="card ladder-card">
          ${hlToolbarHtml}
          <div class="ladder-wrap">${rowsHtml}</div>
          <div class="ladder-footer">
            <span>板型图例：<span class="board-badge bt-oneword">一字</span> <span class="board-badge bt-t">T字</span> <span class="board-badge bt-fast">秒板</span> <span class="board-badge bt-turn">换手</span> <span class="board-badge bt-zb">炸板</span> <span class="board-badge bt-tail">尾盘</span></span>
          </div>
        </div>
      </div>
    `;
  }

  function _stockMarketPrefix(code) {
    const c = String(code || "").trim();
    if (/^(6|900)/.test(c)) return "sh";
    if (/^(4|8|92)/.test(c)) return "bj";
    return "sz";
  }

  function renderLadderHoverContent(s, ip, indexSparklines, klineByTf, activeTab, tfOffset) {
    if (!s) return "";
    const lbText = s.lb_days >= 2 ? `${s.lb_days}连板` : "首板";
    const pctNum = s.pct_chg !== undefined && s.pct_chg !== null ? Number(s.pct_chg) : (ip && ip.close_pct !== undefined ? Number(ip.close_pct) : null);
    const pctStr = pctNum !== null ? `${pctNum >= 0 ? "+" : ""}${pctNum.toFixed(2)}%` : "涨停";
    const closeStr = s.close !== undefined && s.close !== null ? `¥${Number(s.close).toFixed(2)}` : "";
    const sealTxt = (s.last_seal_fmt && s.last_seal_fmt !== "-" && s.last_seal_fmt !== s.seal_fmt)
      ? `${s.seal_fmt || "-"} / ${s.last_seal_fmt.slice(0, 5)}`
      : (s.seal_fmt || "-");
    const openStatsTxt = `${Number(s.open_times || 0)}次${s.zt_stats ? ` · ${s.zt_stats}` : ""}`;
    const amtTxt = `¥${Number(s.amount_yi || 0).toFixed(2)}亿`;
    const closeSealVal = s.seal_amount_yi !== undefined && s.seal_amount_yi !== null && Number(s.seal_amount_yi) > 0
      ? Number(s.seal_amount_yi)
      : (ip && ip.seal_amount_yi !== undefined && ip.seal_amount_yi !== null ? Number(ip.seal_amount_yi) : null);
    const sealAmtTxt = (closeSealVal !== null && closeSealVal > 0) ? `¥${closeSealVal.toFixed(2)}亿` : "-";
    const turnMvTxt = `${Number(s.turnover_pct || 0).toFixed(1)}% / ${Number(s.float_mv_yi || 0).toFixed(1)}亿`;
    const vwapTxt = ip && ip.above_vwap_ratio_pct !== null && ip.above_vwap_ratio_pct !== undefined
      ? `均上${Number(ip.above_vwap_ratio_pct).toFixed(0)}% · 封${ip.sealed_minutes || 0}分`
      : (ip ? (ip.intraday_pattern || "-") : "-");

    const cList = (s.concepts && s.concepts.length ? s.concepts : (s.concept_tag ? [s.concept_tag] : [])).slice(0, 4);
    const conceptsHtml = cList.map(c => `<span class="lhc-concept-pill"># ${c}</span>`).join("");
    const indHtml = s.industry ? `<span class="lhc-ind-tag">${s.industry}</span>` : "";
    const openCloseTxt = ip
      ? `开${Number(ip.open_pct).toFixed(1)}% → 收${Number(ip.close_pct).toFixed(1)}% · 低${Number(ip.low_pct).toFixed(1)}%`
      : "暂无分时明细";
    const emPrefix = _stockMarketPrefix(s.code);
    const emHref = emPrefix === "bj"
      ? `https://quote.eastmoney.com/bj/${s.code}.html`
      : `https://quote.eastmoney.com/${emPrefix}${s.code}.html`;

    const rendered = Charts.renderStockChartPanel({
      stockMeta: s,
      ip,
      indexSparklines,
      klineByTf,
      activeTab,
      tfOffset,
      tabAttr: "data-lhc-tab",
      readoutId: "lhcLiveReadout",
    });

    return `
      <div class="lhc-head">
        <div class="lhc-title">
          <span class="lhc-name">${s.name}</span>
          <span class="lhc-code">${s.code}</span>
          <span class="lhc-lb">${lbText}</span>
          ${boardBadgeHtml(s)}
          <a class="ihc-em-link" href="${emHref}" target="_blank" rel="noopener noreferrer" title="查看完整K线行情">东财行情 ↗</a>
        </div>
        <div class="lhc-price-wrap">
          <span class="lhc-pct">${pctStr}</span>
          ${closeStr ? `<span class="lhc-close">${closeStr}</span>` : ""}
          <button type="button" class="ihc-close-btn" id="lhcCloseBtn" title="关闭悬浮图">✕</button>
        </div>
      </div>
      ${rendered.tabsHtml}
      <div class="lhc-chart-box">${rendered.chartHtml}</div>
      <div class="lhc-kv-grid">
        <div class="lhc-kv"><div class="lhc-kv-k">首封 / 末封</div><div class="lhc-kv-v">${sealTxt}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">炸板 / 连板统计</div><div class="lhc-kv-v">${openStatsTxt}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">全天成交额</div><div class="lhc-kv-v">${amtTxt}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">收盘封板资金</div><div class="lhc-kv-v">${sealAmtTxt}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">换手 / 流通市值</div><div class="lhc-kv-v">${turnMvTxt}</div></div>
        <div class="lhc-kv"><div class="lhc-kv-k">承接 / 封板时长</div><div class="lhc-kv-v">${vwapTxt}</div></div>
      </div>
      ${(indHtml || conceptsHtml) ? `<div class="lhc-concepts">${indHtml}${conceptsHtml}</div>` : ""}
      <div class="lhc-foot">
        <span class="mono">${openCloseTxt}</span>
        <span>${ip ? "各副图内实时显示量能 / MACD / KDJ · 点击放大" : ""}</span>
      </div>
    `;
  }

  let ladderHideTimer = null;
  let ladderDwellTimer = null;
  function cancelLadderHide() {
    if (ladderHideTimer) { clearTimeout(ladderHideTimer); ladderHideTimer = null; }
  }
  function cancelLadderDwell() {
    if (ladderDwellTimer) { clearTimeout(ladderDwellTimer); ladderDwellTimer = null; }
  }

  function bindLadderHover(ladder, intradayMap, idxSparklines, tradeDate) {
    const ladderHoverCard = App.dom.ladderHoverCard;
    const effDate = tradeDate || App.state.currentDate || "";
    const stockByCode = {};
    ((ladder && ladder.levels) || []).forEach(lvl => {
      (lvl.stocks || []).forEach(s => { if (s && s.code) stockByCode[s.code] = s; });
    });

    const getStockKlineMap = (code) => ({
      "5m": App.data.getStockTfBars(code, "5m", effDate),
      "15m": App.data.getStockTfBars(code, "15m", effDate),
      "60m": App.data.getStockTfBars(code, "60m", effDate),
      daily: App.data.getStockTfBars(code, "daily", effDate),
      weekly: App.data.getStockTfBars(code, "weekly", effDate),
      monthly: App.data.getStockTfBars(code, "monthly", effDate),
    });

    const tfOffsets = {};
    let activeHoverCode = null;
    let activeHoverTab = "intraday";
    let activeAnchorEl = null;
    let isDraggingKline = false;
    let suppressNextChartClick = false;

    const hideHover = () => {
      cancelLadderHide();
      activeHoverCode = null;
      activeAnchorEl = null;
      isDraggingKline = false;
      if (ladderHoverCard) {
        if (typeof ladderHoverCard.querySelector === "function") {
          App.ui.hideIntradayCrosshair(ladderHoverCard.querySelector(".lhc-chart-svg"));
        }
        ladderHoverCard.style.display = "none";
      }
    };
    const scheduleHide = () => {
      if (isDraggingKline) return;
      cancelLadderHide();
      ladderHideTimer = setTimeout(hideHover, 140);
    };

    const openModalForStock = (s, ip, initialTab) => {
      if (!App.interactions || !App.interactions.openIntradayModal) return;
      hideHover();
      const roleLabel = `${s.lb_days >= 2 ? s.lb_days + "连板" : "首板"}${s.board_type ? " · " + s.board_type : ""}`;
      App.interactions.openIntradayModal(
        s.code,
        {
          name: s.name,
          role: roleLabel,
          close: s.close,
          pct_chg: s.pct_chg,
          seal_amount_yi: s.seal_amount_yi,
          initialTab: initialTab || "intraday",
        },
        ip,
        idxSparklines
      );
    };

    const renderLadderFloatingCard = (el, s, ip, tab) => {
      if (!ladderHoverCard) return;
      const kmap = getStockKlineMap(s.code);
      const resolvedKmap = Charts.resolveStockKmap(s, ip, kmap);
      const tfDefs = Charts.getStockTfDefs(ip, resolvedKmap);
      let curTab = tab || "intraday";
      if (!tfDefs.some(t => t.key === curTab && t.has)) {
        curTab = (ip && ip.sparkline && ip.sparkline.length >= 2) ? "intraday" : ((tfDefs.find(t => t.has) || {}).key || "intraday");
      }
      activeHoverCode = s.code;
      activeHoverTab = curTab;
      activeAnchorEl = el;
      const offKey = `${s.code}:${curTab}`;

      ladderHoverCard.innerHTML = renderLadderHoverContent(s, ip, idxSparklines, kmap, curTab, tfOffsets[offKey] || 0);
      ladderHoverCard.style.display = "block";
      App.ui.positionFloatingCard(ladderHoverCard, el, 780, 720);

      const needRefresh = App.data.needsStockKlineRefresh
        ? App.data.needsStockKlineRefresh(s.code, effDate)
        : !kmap.daily.length;
      if (needRefresh && App.data.ensureStockKline) {
        App.data.ensureStockKline(s.code, effDate).then(loaded => {
          if (loaded && activeHoverCode === s.code && ladderHoverCard.style.display === "block") {
            renderLadderFloatingCard(activeAnchorEl || el, s, ip, activeHoverTab);
          }
        }).catch(() => {});
      }

      const closeBtn = ladderHoverCard.querySelector("#lhcCloseBtn");
      if (closeBtn) {
        closeBtn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          hideHover();
        };
      }

      Charts.bindStockChartPanel({
        containerEl: ladderHoverCard,
        code: s.code,
        tab: curTab,
        ip,
        indexSparklines: idxSparklines,
        kmapRaw: kmap,
        resolvedKmap,
        tabAttr: "data-lhc-tab",
        readoutId: "lhcLiveReadout",
        offsetMap: tfOffsets,
        onTabSelect: (nextTab) => renderLadderFloatingCard(el, s, ip, nextTab),
        onRedraw: () => renderLadderFloatingCard(el, s, ip, curTab),
        onClickChart: (clickedTab) => {
          if (suppressNextChartClick) {
            suppressNextChartClick = false;
            return;
          }
          openModalForStock(s, ip, clickedTab);
        },
        onDragStateChange: (dragging, didMove) => {
          isDraggingKline = dragging;
          if (didMove) {
            suppressNextChartClick = true;
            setTimeout(() => { suppressNextChartClick = false; }, 120);
          }
        },
      });
    };

    if (ladderHoverCard) {
      ladderHoverCard.onmouseenter = cancelLadderHide;
      ladderHoverCard.onmouseleave = () => { if (!isDraggingKline) scheduleHide(); };
    }

    document.querySelectorAll(".stock-pill[data-ladder-code]").forEach(el => {
      const code = el.getAttribute("data-ladder-code");
      const s = stockByCode[code];
      if (!s) return;
      const ip = intradayMap[code] || null;

      el.onmouseenter = () => {
        if (!ladderHoverCard) return;
        cancelLadderHide();
        cancelLadderDwell();
        ladderDwellTimer = setTimeout(() => {
          renderLadderFloatingCard(el, s, ip, "intraday");
        }, 500);
      };
      el.onmouseleave = () => {
        cancelLadderDwell();
        scheduleHide();
      };
      el.onclick = () => {
        cancelLadderDwell();
        openModalForStock(s, ip, "intraday");
      };
    });
  }

  Object.assign(Charts, { renderLadder, renderLadderHoverContent });
  App.sections.renderLadder = renderLadder;
  App.interactions.bindLadderHover = bindLadderHover;
})();
