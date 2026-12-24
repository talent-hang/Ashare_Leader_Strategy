/* 第二部分：二、主线题材识别与炒作结构（2.1主线簇概览 -> 2.2细分题材炒作 -> 2.3旧主线跟踪与潜力题材挖掘） */
(function () {
  const App = window.ReviewApp;
  const Charts = window.ReportCharts;

  function _clusterVisualMeta(conceptName) {
    const n = String(conceptName || "");
    const mkSvg = (d) => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
    if (/DeepSeek|AI|智谱|人工智能|大模型/i.test(n)) {
      return {
        color: "#6366f1",
        bg: "rgba(99, 102, 241, 0.14)",
        svg: mkSvg(`<path d="M12 3l1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9z"/><path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z"/>`),
      };
    }
    if (/华为|昇腾|鸿蒙|海思/.test(n)) {
      return {
        color: "#ef4444",
        bg: "rgba(239, 68, 68, 0.13)",
        svg: mkSvg(`<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>`),
      };
    }
    if (/安全|量子|信创|网安|数据/.test(n)) {
      return {
        color: "#0ea5e9",
        bg: "rgba(14, 165, 233, 0.13)",
        svg: mkSvg(`<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>`),
      };
    }
    if (/低空|航天|飞行|军工|卫星/.test(n)) {
      return {
        color: "#3b82f6",
        bg: "rgba(59, 130, 246, 0.13)",
        svg: mkSvg(`<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/>`),
      };
    }
    if (/新能源|电网|储能|电力|锂|固态|光伏|核/.test(n)) {
      return {
        color: "#10b981",
        bg: "rgba(16, 185, 129, 0.13)",
        svg: mkSvg(`<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>`),
      };
    }
    if (/机器人|制造|工业|自动化|智驾/.test(n)) {
      return {
        color: "#f59e0b",
        bg: "rgba(245, 158, 11, 0.14)",
        svg: mkSvg(`<rect x="4" y="8" width="16" height="11" rx="2"/><path d="M12 4v4M8 4h8"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/>`),
      };
    }
    if (/消费|内需|零售|旅游|免税|海南|食品/.test(n)) {
      return {
        color: "#f97316",
        bg: "rgba(249, 115, 22, 0.13)",
        svg: mkSvg(`<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/>`),
      };
    }
    if (/半导体|芯片|光刻|算力|存储/.test(n)) {
      return {
        color: "#a855f7",
        bg: "rgba(168, 85, 247, 0.13)",
        svg: mkSvg(`<circle cx="12" cy="12" r="9"/><path d="M12 3v18M3 12h18"/><circle cx="12" cy="12" r="3"/>`),
      };
    }
    if (/医药|医疗|生物|创新药/.test(n)) {
      return {
        color: "#14b8a6",
        bg: "rgba(20, 184, 166, 0.13)",
        svg: mkSvg(`<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>`),
      };
    }
    return {
      color: "var(--accent)",
      bg: "var(--accent-soft)",
      svg: mkSvg(`<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>`),
    };
  }

  function _parseLeaderChips(leaderSample, maxN, stockMetaByName, intradayMap) {
    const raw = String(leaderSample || "").trim();
    if (!raw) return `<span class="muted">-</span>`;
    const items = raw.split(/[,，]/).map(x => x.trim()).filter(Boolean).slice(0, maxN || 4);
    if (!items.length) return `<span class="muted">-</span>`;
    return items.map(it => {
      const m = it.match(/^(.+?)\((\d+)板\)$/);
      const name = m ? m[1].trim() : it;
      const lb = m ? Number(m[2]) : 0;
      const hit = stockMetaByName && stockMetaByName[name];
      const hasIp = !!(hit && intradayMap && intradayMap[hit.code]);
      const lbCls = lb >= 3 ? "chip-lb-high" : (lb === 2 ? "chip-lb-mid" : "");
      return `<span class="sec2-leader-chip ${lbCls} ${hasIp ? 'clickable' : ''}" ${hasIp ? `data-open-stock="${hit.code}"` : ""} title="${hasIp ? '点击查看7周期交互图' : it}"><b>${name}</b>${lb > 0 ? `<i>${lb}板</i>` : ""}</span>`;
    }).join("");
  }

  function renderMiniHistBars(hist) {
    if (!hist || !hist.length) return "-";
    const maxV = Math.max(5, ...hist.map(x => x.zt_count || 0));
    const lastIdx = hist.length - 1;
    return `<div class="mini-bars">${hist.map((x, idx) => {
      const h = Math.max(3, Math.round(((x.zt_count || 0) / maxV) * 22));
      const isLast = idx === lastIdx;
      return `<div class="mini-bar ${isLast ? 'mini-bar-today' : ''}" style="height:${h}px" title="${x.trade_date}: ${x.zt_count}涨停 / ${x.max_lb}板"></div>`;
    }).join("")}</div>`;
  }
  Charts.renderMiniHistBars = renderMiniHistBars;

  App.sections.renderThemesSection = function (D, ctx) {
    const { stageClass } = App.utils;
    const { activeThemeKey } = App.state;
    const { hasClusters, hasEbb, watchSet, focusMetaMap = {}, conceptKeyMap, intradayMap } = ctx;

    const stockMetaByName = {};
    ((D.ladder && D.ladder.levels) || []).forEach(lvl => {
      (lvl.stocks || []).forEach(s => { if (s && s.name) stockMetaByName[s.name] = s; });
    });

    const clustersHtml = hasClusters
      ? `
        <div class="subhead" id="sub-clusters">2.1 主线簇概览</div>
        <div class="cluster-grid">
          ${D.clusters.map((cl, idx) => {
            const vis = _clusterVisualMeta(cl.concept);
            const tierCls = cl.concept_tier === "主线级" ? "tag-tier-main" : (cl.concept_tier === "板块效应" ? "tag-tier-eff" : "");
            const isMainline = cl.concept_tier === "主线级";
            return `
              <div class="cluster-card ${isMainline ? 'cluster-is-main' : ''}" style="--cl-accent:${vis.color};--cl-bg:${vis.bg}">
                <div class="cluster-top">
                  <div class="cluster-id-wrap">
                    <div class="cluster-logo" aria-hidden="true">${vis.svg}</div>
                    <div class="cluster-title-col">
                      <div class="cluster-title-row">
                        <span class="cluster-rank">#${idx + 1}</span>
                        <span class="cluster-name">${cl.concept}</span>
                      </div>
                      <div class="cluster-sub-meta">
                        <span class="tag ${tierCls}">${cl.concept_tier}</span>
                        <span class="cluster-stage-note">${cl.sub_label || cl.resonance || "主线簇"}</span>
                      </div>
                    </div>
                  </div>
                  <span class="badge ${stageClass(cl.stage)}">${cl.stage}</span>
                </div>
                <div class="cluster-metrics-row">
                  <div class="cluster-kv cluster-kv-primary"><span class="cluster-kv-k">涨停家数</span><b class="cluster-kv-v">${cl.zt_count}<small>家</small></b></div>
                  <div class="cluster-kv"><span class="cluster-kv-k">高度 / 连板</span><b class="cluster-kv-v"><span class="${cl.max_lb >= 4 ? 'up' : ''}">${cl.max_lb}板</span> <span class="muted">(${cl.multi_lb_count})</span></b></div>
                  <div class="cluster-kv"><span class="cluster-kv-k">涨停成交额</span><b class="cluster-kv-v">${cl.zt_amount_yi.toFixed(0)}<small>亿</small></b></div>
                  <div class="cluster-kv"><span class="cluster-kv-k">炸 / 跌停</span><b class="cluster-kv-v">${cl.zb_count}/<span class="${cl.dt_count > 0 ? 'down' : ''}">${cl.dt_count}</span></b></div>
                </div>
                <div class="cluster-foot">
                  <span class="cluster-foot-lbl">核心代表</span>
                  <div class="cluster-leader-chips">${_parseLeaderChips(cl.leader_sample, 4, stockMetaByName, intradayMap)}</div>
                </div>
              </div>
            `;
          }).join("")}
        </div>
      `
      : `
        <div class="subhead" id="sub-clusters">2.1 主线簇概览</div>
        <div class="card muted" style="padding:12px 16px;font-size:12px;margin-bottom:18px">当日暂未形成跨概念大主线簇，重点聚焦下方细分题材的独立轮动强度。</div>
      `;

    const themesTableHtml = `
      <div class="subhead" id="sub-theme-table">2.2 细分题材炒作 ${Charts.renderHelpBtn("按主线强度排序；点击任意细分题材行，可联动切换「四、题材个股角色拆解和分时复盘」；后方「三、连板天梯图」亦严格对齐此处的题材口径。")}</div>
      <div class="table-wrap sec2-table-wrap">
        <table class="theme-detail-table">
          <thead>
            <tr>
              <th>#</th><th>细分题材</th><th>分级</th><th>炒作阶段</th><th>大盘关系</th>
              <th class="num">涨停 / 总数(密度)</th><th class="num">高度(连板)</th>
              <th class="num">昨晋级</th><th>10日节奏</th><th>前排代表</th>
            </tr>
          </thead>
          <tbody>
            ${(D.themes || []).map((t, i) => {
              const rankCls = i === 0 ? "rank-top1" : (i <= 2 ? "rank-top3" : "");
              const tierCls = t.concept_tier === "主线级" ? "tag-tier-main" : (t.concept_tier === "板块效应" ? "tag-tier-eff" : "");
              const density = t.zt_ratio_pct !== null && t.zt_ratio_pct !== undefined ? Number(t.zt_ratio_pct) : null;
              const barPct = density !== null ? Math.min(100, Math.round(density * 6.5)) : 0;
              const lbCls = t.max_lb >= 4 ? "lb-pill-high" : (t.max_lb >= 2 ? "lb-pill-mid" : "");
              const promoVal = t.promo_rate_pct !== null && t.promo_rate_pct !== undefined ? Number(t.promo_rate_pct) : null;
              const resStr = String(t.resonance || "");
              const resCls = (resStr.includes("背离") || resStr.includes("弱势") || resStr.includes("分化"))
                ? "tag-res-div"
                : (resStr.includes("逆势"))
                  ? "tag-res-counter"
                  : (resStr.includes("共振") || resStr.includes("联动"))
                    ? "tag-hot"
                    : (resStr.includes("独立") || resStr.includes("分离"))
                      ? "tag-driver"
                      : "";
              return `
                <tr class="clickable ${activeThemeKey === "theme:" + t.concept ? "selected-row" : ""}" data-key="theme:${t.concept}">
                  <td><span class="theme-rank ${rankCls}">${i + 1}</span></td>
                  <td>
                    <div class="theme-name-cell">
                      <b>${t.concept}</b>
                      ${focusMetaMap[t.concept] ? `<span class="tag tag-focus" title="${focusMetaMap[t.concept]}">重点关注</span>` : ""}
                      ${watchSet.has(t.concept) ? `<span class="tag tag-watch">★ 关注</span>` : ""}
                    </div>
                  </td>
                  <td><span class="tag ${tierCls}">${t.concept_tier}</span></td>
                  <td><span class="badge ${stageClass(t.stage)}">${t.stage}</span> <span class="muted" style="font-size:11px">${t.sub_label}</span></td>
                  <td><span class="tag ${resCls}">${t.resonance}</span></td>
                  <td class="num">
                    <div class="density-cell">
                      <span><b class="up">${t.zt_count}</b>/${t.constituent_count !== null && t.constituent_count !== undefined ? t.constituent_count : "?"} <span class="muted">(${density !== null ? density.toFixed(1) + "%" : "-"})</span></span>
                      ${density !== null ? `<span class="density-track"><i class="density-fill" style="width:${barPct}%"></i></span>` : ""}
                    </div>
                  </td>
                  <td class="num"><span class="lb-pill ${lbCls}">${t.max_lb}板</span> <span class="muted">(${t.multi_lb_count})</span></td>
                  <td class="num"><span class="${promoVal !== null && promoVal >= 40 ? 'up' : ''}">${promoVal !== null ? promoVal.toFixed(1) + "%" : "-"}</span></td>
                  <td>${renderMiniHistBars(t.mini_history)}</td>
                  <td><div class="table-leader-chips">${_parseLeaderChips(t.leader_sample, 4, stockMetaByName, intradayMap)}</div></td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      </div>
    `;

    const ebbModuleHtml = `
      <div class="sec2-subcard sec2-module-card sec2-module-ebb">
        <div class="sec2-module-head">
          <div class="sec2-module-title-wrap">
            <span class="sec2-mod-badge mod-ebb">旧主线跟踪</span>
            <span class="sec2-module-sub">退潮 / 分化旧主线活口与二波观察（点击直达第四部分）</span>
          </div>
          <span class="mono muted" style="font-size:11px">${hasEbb ? `${D.ebb_mainlines.length} 条` : "0 条"}</span>
        </div>
        ${hasEbb ? `
          <div class="sec2-module-list">
            ${D.ebb_mainlines.map(em => {
              const hasCards = em.cards && em.cards.length;
              const consTxt = (em.constituent_count !== null && em.constituent_count !== undefined) ? em.constituent_count : "?";
              const ratioTxt = (em.zt_ratio_pct !== null && em.zt_ratio_pct !== undefined) ? `${em.zt_ratio_pct.toFixed(1)}%` : "-";
              const ebbStockMap = Object.assign({}, stockMetaByName);
              (em.cards || []).forEach(c => { if (c && c.name) ebbStockMap[c.name] = c; });
              return `
                <div class="sec2-mod-item ${hasCards ? 'clickable' : ''} ${activeThemeKey === 'ebb:' + em.concept ? 'selected-row' : ''}" ${hasCards ? `data-jump-theme="${conceptKeyMap[em.concept] || ('ebb:' + em.concept)}"` : ""}>
                  <div class="sec2-item-top">
                    <div class="sec2-item-title">
                      <b>${em.concept}</b>
                      ${watchSet.has(em.concept) ? `<span class="tag tag-watch">★ 关注</span>` : ""}
                      <span class="badge ${stageClass(em.stage)}">${em.stage}</span>
                    </div>
                    <div class="sec2-item-stats mono">
                      <span>峰值 <b>${em.peak_zt_10d}</b></span>
                      <span>今日 <b class="${em.zt_count > 0 ? 'up' : 'muted'}">${em.zt_count}</b>/${consTxt} (${ratioTxt})</span>
                    </div>
                  </div>
                  <div class="sec2-item-foot">
                    <div class="sec2-item-chips">
                      ${em.leader_sample
                        ? _parseLeaderChips(em.leader_sample, 4, ebbStockMap, intradayMap)
                        : `<span class="muted" style="font-size:11px">无涨停活口，观察老龙 / 中军企稳反包</span>`}
                    </div>
                    ${hasCards ? `<span class="tag tag-driver">分时拆解 →</span>` : ""}
                  </div>
                </div>
              `;
            }).join("")}
          </div>
        ` : `<div class="muted" style="font-size:12px;padding:12px 0">当前无进入退潮/二次分化观察的旧主线。</div>`}
      </div>
    `;

    const emergingList = D.emerging_candidates || [];
    const potentialModuleHtml = `
      <div class="sec2-subcard sec2-module-card sec2-module-pot">
        <div class="sec2-module-head">
          <div class="sec2-module-title-wrap">
            <span class="sec2-mod-badge mod-pot">潜力题材挖掘</span>
            <span class="sec2-module-sub">未入主线的新兴活跃分支（点击个股查看 7 周期交互图）</span>
          </div>
          <span class="mono muted" style="font-size:11px">${emergingList.length} 条</span>
        </div>
        ${emergingList.length ? `
          <div class="sec2-module-list">
            ${emergingList.map(e => {
              const isHighRatio = e.zt_ratio_pct !== null && e.zt_ratio_pct !== undefined && Number(e.zt_ratio_pct) >= 5.0;
              const ratioTxt = (e.zt_ratio_pct !== null && e.zt_ratio_pct !== undefined) ? `${Number(e.zt_ratio_pct).toFixed(1)}%` : "-";
              const stocksHtml = (e.stocks && e.stocks.length)
                ? e.stocks.slice(0, 5).map(s => {
                    const hasIp = !!intradayMap[s.code];
                    const lbCls = s.lb_days >= 3 ? "chip-lb-high" : (s.lb_days === 2 ? "chip-lb-mid" : "");
                    return `<span class="sec2-leader-chip ${lbCls} ${hasIp ? 'clickable' : ''}" ${hasIp ? `data-open-stock="${s.code}"` : ""} title="${s.code} · 成交${s.amount_yi}亿"><b>${s.name}</b><i>${s.lb_days}板</i></span>`;
                  }).join("")
                : _parseLeaderChips(e.stocks_text || e.leader_sample, 5, stockMetaByName, intradayMap);
              return `
                <div class="sec2-mod-item">
                  <div class="sec2-item-top">
                    <div class="sec2-item-title">
                      <b>${e.concept}</b>
                      ${isHighRatio ? `<span class="tag tag-hot">高密度</span>` : (e.max_lb >= 2 ? `<span class="tag tag-driver">有连板</span>` : "")}
                    </div>
                    <div class="sec2-item-stats mono">
                      <span><b class="up">${e.zt_count}</b>/${e.constituent_count || "?"}家 (${ratioTxt})</span>
                      <span>最高 <b class="${e.max_lb >= 3 ? 'up' : ''}">${e.max_lb}板</b></span>
                    </div>
                  </div>
                  <div class="sec2-item-foot">
                    <div class="sec2-item-chips">${stocksHtml}</div>
                  </div>
                </div>
              `;
            }).join("")}
          </div>
        ` : `<div class="muted" style="font-size:12px;padding:12px 0">暂无满足阈值的新兴潜力题材分支。</div>`}
      </div>
    `;

    return `
      <div class="section" id="sec-themes">
        <div class="section-head">
          <div class="section-title">二、主线题材识别与炒作结构 ${Charts.renderHelpBtn("2.1 主线簇概览看宏观方向；2.2 细分题材炒作看分支节奏与强度；2.3 旧主线跟踪与潜力题材挖掘追踪退潮活口与新分支。")}</div>
        </div>
        ${clustersHtml}
        ${themesTableHtml}
        <div class="subhead" id="sub-old-potential">2.3 旧主线跟踪与潜力题材挖掘</div>
        <div class="sec2-split-grid">
          ${ebbModuleHtml}
          ${potentialModuleHtml}
        </div>
      </div>
    `;
  };
})();
