/* 盘后复盘看板主协调器：状态聚合、板块组装、TOC 导航、日历与主题切换 */
(function () {
  const App = window.ReviewApp;
  const Charts = window.ReportCharts;
  const { state, dom, utils, data, sections, interactions } = App;

  function updateHeaderControls() {
    const titleTxt = utils.formatCnReviewTitle(state.currentDate);
    if (dom.boardTitle) dom.boardTitle.textContent = titleTxt;
    if (typeof document !== "undefined") document.title = titleTxt;
    if (dom.datePickerWeekday) dom.datePickerWeekday.textContent = utils.formatCnWeekday(state.currentDate);

    const idx = state.manifest.findIndex(x => x.trade_date === state.currentDate);
    const disablePrev = idx < 0 || idx >= state.manifest.length - 1;
    const disableNext = idx <= 0;
    dom.prevDayBtn.disabled = disablePrev;
    dom.nextDayBtn.disabled = disableNext;
    if (dom.dockPrevDayBtn) dom.dockPrevDayBtn.disabled = disablePrev;
    if (dom.dockNextDayBtn) dom.dockNextDayBtn.disabled = disableNext;

    if (idx >= 0) {
      dom.mdLink.href = `${App.RESULTS_BASE}/${state.manifest[idx].md_path}`;
    }
    if (state.currentData) {
      const ms = state.currentData.market_sentiment;
      dom.stageBadge.className = "badge header-stage-badge " + utils.stageClass(ms.stage);
      dom.stageBadge.textContent = `${ms.stage} · 温度 ${Number(ms.score || 0).toFixed(1)}/100`;
    }
  }

  function computeFocusMetaMap(themes) {
    const candidates = [];
    (themes || []).forEach(t => {
      if (!t || !t.concept) return;
      if (t.stage === "退潮期" || t.stage === "观察期") return;
      const roles = new Set((t.cards || []).map(c => c && c.role).filter(Boolean));
      const hasCoreTrio = roles.has("连板总龙头") && roles.has("趋势中军") && roles.has("日内先锋");
      const zt = Number(t.zt_count || 0);
      const ratio = Number(t.zt_ratio_pct || 0);
      const maxLb = Number(t.max_lb || 0);
      if (hasCoreTrio && zt >= 8 && ratio >= 5.0) {
        const stageBoost = (t.stage === "发酵期" || t.stage === "高潮期" || t.stage === "启动期") ? 2 : 0;
        const score = zt * 0.5 + ratio * 2.0 + maxLb * 3.0 + stageBoost;
        candidates.push({
          concept: t.concept,
          score,
          tip: `重点关注：涨停${zt}家 · 密度${ratio.toFixed(1)}% · 龙/军/先梯队齐备`,
        });
      }
    });
    candidates.sort((a, b) => b.score - a.score);
    const map = {};
    candidates.slice(0, 2).forEach(item => { map[item.concept] = item.tip; });
    return map;
  }

  function computeRolesContext(D) {
    const roleSections = [];
    const conceptKeyMap = {};
    const themeCodeSets = {};
    const watchSet = new Set(D.watch_concepts || []);
    const focusMetaMap = computeFocusMetaMap(D.themes || []);

    (D.themes || []).forEach(t => {
      const key = "theme:" + t.concept;
      roleSections.push({
        key,
        concept: t.concept,
        title: t.concept,
        stage: t.stage,
        sub_label: t.sub_label,
        reasons: t.reasons || [],
        cards: t.cards || [],
        isEbb: false,
        isFocus: !!focusMetaMap[t.concept],
        focusTip: focusMetaMap[t.concept] || "",
      });
      conceptKeyMap[t.concept] = key;
      themeCodeSets[t.concept] = new Set((t.cards || []).map(c => c.code));
    });
    (D.ebb_mainlines || []).forEach(em => {
      if (em.cards && em.cards.length && !conceptKeyMap[em.concept]) {
        const key = "ebb:" + em.concept;
        roleSections.push({
          key,
          concept: em.concept,
          title: em.concept,
          stage: em.stage,
          sub_label: em.sub_label,
          reasons: em.reasons || [],
          cards: em.cards,
          isEbb: true,
          isFocus: false,
          focusTip: "",
        });
        conceptKeyMap[em.concept] = key;
        themeCodeSets[em.concept] = new Set(em.cards.map(c => c.code));
      }
    });

    const intradayMap = D.intraday_details || {};
    const stageCounts = {};
    roleSections.forEach(s => {
      if (s.stage) stageCounts[s.stage] = (stageCounts[s.stage] || 0) + 1;
    });
    const stageOptions = ["全部"];
    ["启动期", "发酵期", "高潮期", "分化期", "退潮期", "观察期"].forEach(st => {
      if (stageCounts[st] > 0) stageOptions.push(st);
    });
    roleSections.forEach(s => {
      if (s.stage && !stageOptions.includes(s.stage)) stageOptions.push(s.stage);
    });
    if (state.activeStageFilter !== "全部" && !stageCounts[state.activeStageFilter]) {
      state.activeStageFilter = "全部";
    }

    const visibleThemes = state.activeStageFilter === "全部"
      ? roleSections
      : roleSections.filter(s => s.stage === state.activeStageFilter);

    if (!state.activeThemeKey) {
      state.activeThemeKey = visibleThemes.length ? visibleThemes[0].key : "all";
    } else if (state.activeThemeKey !== "all" && !visibleThemes.some(s => s.key === state.activeThemeKey)) {
      state.activeThemeKey = "all";
    }

    const matchRole = (roleStr, filterVal) => {
      if (filterVal === "全部") return true;
      if (filterVal === "退潮警示") return (roleStr || "").includes("退潮");
      return roleStr === filterVal;
    };
    const matchWatch = (c, secConcept) => {
      if (!state.onlyWatchFilter) return true;
      if (state.starredCodes.has(c.code)) return true;
      if (secConcept && watchSet.has(secConcept)) return true;
      if (c._concepts && c._concepts.some(cn => watchSet.has(cn))) return true;
      if (c.concept && watchSet.has(c.concept)) return true;
      return false;
    };

    let curSec = null;
    let baseCards = [];
    const roleOrder = { "连板总龙头": 0, "趋势中军": 1, "日内先锋": 2, "补涨龙头": 3, "梯队涨停": 4 };
    if (state.activeThemeKey === "all") {
      const mergedMap = new Map();
      visibleThemes.forEach(s => {
        (s.cards || []).forEach(c => {
          const existing = mergedMap.get(c.code);
          if (!existing) {
            mergedMap.set(c.code, Object.assign({}, c, { _concepts: s.concept ? [s.concept] : [] }));
          } else {
            if (s.concept && !existing._concepts.includes(s.concept)) existing._concepts.push(s.concept);
            const curOrd = roleOrder[existing.role] !== undefined ? roleOrder[existing.role] : 4;
            const newOrd = roleOrder[c.role] !== undefined ? roleOrder[c.role] : 4;
            if (newOrd < curOrd) existing.role = c.role;
          }
        });
      });
      baseCards = Array.from(mergedMap.values()).filter(c => matchWatch(c, null));
      baseCards.sort((a, b) => {
        const ra = roleOrder[a.role] !== undefined ? roleOrder[a.role] : 4;
        const rb = roleOrder[b.role] !== undefined ? roleOrder[b.role] : 4;
        if (ra !== rb) return ra - rb;
        if (b.lb_days !== a.lb_days) return b.lb_days - a.lb_days;
        return (b.amount_yi || 0) - (a.amount_yi || 0);
      });
    } else {
      curSec = visibleThemes.find(s => s.key === state.activeThemeKey);
      baseCards = curSec ? curSec.cards.filter(c => matchWatch(c, curSec.concept)) : [];
    }

    const roleOptions = ["全部", "连板总龙头", "趋势中军", "日内先锋", "补涨龙头", "梯队涨停", "退潮警示"];
    const roleCounts = {};
    roleOptions.forEach(r => { if (r !== "全部") roleCounts[r] = 0; });
    baseCards.forEach(c => {
      roleOptions.forEach(r => {
        if (r !== "全部" && matchRole(c.role, r)) roleCounts[r] = (roleCounts[r] || 0) + 1;
      });
    });
    if (state.activeRoleFilter !== "全部" && !(roleCounts[state.activeRoleFilter] > 0)) {
      state.activeRoleFilter = "全部";
    }

    let filteredCards = baseCards.filter(c => matchRole(c.role, state.activeRoleFilter));
    if (state.roleSortCol !== "default") {
      const valOf = (c) => {
        const ip = intradayMap[c.code];
        if (state.roleSortCol === "lb") return Number(c.lb_days || 0);
        if (state.roleSortCol === "pct") return Number(c.pct_chg || 0);
        if (state.roleSortCol === "amount") return Number(c.amount_yi || 0);
        if (state.roleSortCol === "seal") return (c.seal_fmt && c.seal_fmt !== "-") ? c.seal_fmt : "99:99";
        if (state.roleSortCol === "score") return ip && ip.intraday_score !== null ? Number(ip.intraday_score) : (c.intraday_score !== null ? Number(c.intraday_score) : -1);
        if (state.roleSortCol === "seal_amt") {
          const cs = c.seal_amount_yi !== undefined && c.seal_amount_yi !== null
            ? Number(c.seal_amount_yi)
            : (ip && ip.seal_amount_yi !== undefined && ip.seal_amount_yi !== null ? Number(ip.seal_amount_yi) : -1);
          return cs;
        }
        return 0;
      };
      filteredCards = [...filteredCards].sort((a, b) => {
        const va = valOf(a), vb = valOf(b);
        if (typeof va === "string" || typeof vb === "string") {
          return state.roleSortAsc ? String(va).localeCompare(String(vb)) : String(vb).localeCompare(String(va));
        }
        return state.roleSortAsc ? va - vb : vb - va;
      });
    }

    return {
      hasClusters: !!(D.clusters && D.clusters.length),
      hasEbb: !!(D.ebb_mainlines && D.ebb_mainlines.length),
      watchSet,
      focusMetaMap,
      conceptKeyMap,
      themeCodeSets,
      intradayMap,
      roleSections,
      stageOptions,
      stageCounts,
      visibleThemes,
      roleOptions,
      roleCounts,
      baseRoleCount: baseCards.length,
      curSec,
      filteredCards,
    };
  }

  function renderDashboard() {
    const D = state.currentData;
    if (!D) return;
    const ctx = computeRolesContext(D);

    const overviewRes = sections.renderOverview(D);
    const ladderHtml = Charts.renderLadder(D.ladder, ctx.conceptKeyMap, {
      highlightConcept: state.ladderHighlightConcept,
      firstBoardMode: state.firstBoardMode,
      themeCodeSets: ctx.themeCodeSets,
      themes: D.themes || [],
      ebbMainlines: D.ebb_mainlines || [],
      watchConcepts: D.watch_concepts,
      focusMetaMap: ctx.focusMetaMap,
      starredCodes: state.starredCodes,
    });
    const themesHtml = sections.renderThemesSection(D, ctx);
    const rolesHtml = sections.renderRolesSection(D, ctx);

    dom.appEl.innerHTML = `${overviewRes.html}\n${themesHtml}\n${ladderHtml}\n${rolesHtml}`;
    renderToc(ctx.hasClusters, ctx.hasEbb);
    bindDashboardEvents(D, ctx);
  }

  function syncThemeSelectedRows() {
    document.querySelectorAll("#sec-themes [data-key]").forEach(row => {
      if (row.classList) row.classList.toggle("selected-row", row.getAttribute("data-key") === state.activeThemeKey);
    });
  }

  function rerenderRolesSection() {
    const D = state.currentData;
    if (!D) return;
    const rolesEl = document.getElementById("rolesSection");
    if (!rolesEl) {
      renderDashboard();
      return;
    }
    const ctx = computeRolesContext(D);
    rolesEl.outerHTML = sections.renderRolesSection(D, ctx);
    syncThemeSelectedRows();
    bindRolesSectionEvents(D, ctx);
    interactions.bindHelpTips();
  }

  function bindRolesSectionEvents(D, ctx) {
    const idxSparklines = D.index_sparklines || {};
    const ladderStockByCode = {};
    ((D.ladder && D.ladder.levels) || []).forEach(lvl => {
      (lvl.stocks || []).forEach(s => { ladderStockByCode[s.code] = s; });
    });
    const rolesRoot = document.getElementById("rolesSection");
    if (!rolesRoot || typeof rolesRoot.querySelectorAll !== "function") return;

    rolesRoot.querySelectorAll("[data-key]").forEach(el => {
      el.onclick = () => {
        const nextKey = el.getAttribute("data-key");
        state.activeThemeKey = nextKey;
        state.overlaySelectedCodes = null;
        state.overlayPreset = "top5";
        if (nextKey !== "all" && state.activeStageFilter !== "全部") {
          const picked = ctx.roleSections.find(s => s.key === nextKey);
          if (picked && picked.stage !== state.activeStageFilter) state.activeStageFilter = picked.stage;
        }
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-stage]").forEach(el => {
      el.onclick = () => {
        const nextStage = el.getAttribute("data-stage");
        state.activeStageFilter = nextStage;
        state.overlaySelectedCodes = null;
        state.overlayPreset = "top5";
        if (nextStage !== "全部" && state.activeThemeKey !== "all") {
          const cur = ctx.roleSections.find(s => s.key === state.activeThemeKey);
          if (!cur || cur.stage !== nextStage) state.activeThemeKey = "all";
        }
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-role]").forEach(el => {
      el.onclick = () => {
        if (el.disabled) return;
        state.activeRoleFilter = el.getAttribute("data-role");
        state.overlaySelectedCodes = null;
        state.overlayPreset = "top5";
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-only-watch]").forEach(el => {
      el.onclick = () => {
        state.onlyWatchFilter = !state.onlyWatchFilter;
        state.overlaySelectedCodes = null;
        state.overlayPreset = "top5";
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-reset-roles]").forEach(el => {
      el.onclick = () => {
        state.activeStageFilter = "全部";
        state.activeRoleFilter = "全部";
        state.onlyWatchFilter = false;
        state.roleSortCol = "default";
        state.roleSortAsc = false;
        state.overlaySelectedCodes = null;
        state.overlayPreset = "top5";
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-toggle-linkage]").forEach(el => {
      el.onclick = () => {
        state.showLinkagePanel = !state.showLinkagePanel;
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-sort]").forEach(el => {
      el.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const col = el.getAttribute("data-sort");
        if (state.roleSortCol === col) {
          if (!state.roleSortAsc) state.roleSortAsc = true;
          else { state.roleSortCol = "default"; state.roleSortAsc = false; }
        } else {
          state.roleSortCol = col;
          state.roleSortAsc = col === "seal";
        }
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-star]").forEach(el => {
      el.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        utils.toggleStarCode(el.getAttribute("data-star"));
        rerenderRolesSection();
      };
    });
    rolesRoot.querySelectorAll("[data-open-stock]").forEach(el => {
      el.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const code = el.getAttribute("data-open-stock");
        const ip = code ? ctx.intradayMap[code] : null;
        if (!ip) return;
        const ls = ladderStockByCode[code] || {};
        const lbTxt = ls.lb_days >= 2 ? `${ls.lb_days}连板` : "首板";
        interactions.openIntradayModal(code, { name: ls.name || code, role: `${lbTxt}${ls.concept_tag ? " · " + ls.concept_tag : ""}` }, ip, idxSparklines);
      };
    });

    interactions.bindSparkInteractions(ctx.filteredCards, ctx.intradayMap, idxSparklines);
    if (interactions.bindLinkageInteractions) {
      interactions.bindLinkageInteractions(D, ctx, () => rerenderRolesSection());
    }
  }

  function bindDashboardEvents(D, ctx) {
    const idxSparklines = D.index_sparklines || {};
    document.querySelectorAll("#sec-themes [data-key]").forEach(el => {
      el.onclick = () => {
        const nextKey = el.getAttribute("data-key");
        state.activeThemeKey = nextKey;
        state.overlaySelectedCodes = null;
        state.overlayPreset = "top5";
        if (nextKey !== "all" && state.activeStageFilter !== "全部") {
          const picked = ctx.roleSections.find(s => s.key === nextKey);
          if (picked && picked.stage !== state.activeStageFilter) state.activeStageFilter = picked.stage;
        }
        rerenderRolesSection();
      };
    });
    document.querySelectorAll("[data-jump-theme]").forEach(el => {
      el.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (dom.ladderHoverCard) dom.ladderHoverCard.style.display = "none";
        const target = el.getAttribute("data-jump-theme");
        if (target) {
          const picked = ctx.roleSections.find(s => s.key === target);
          state.activeThemeKey = target;
          state.activeStageFilter = picked ? picked.stage : "全部";
          state.activeRoleFilter = "全部";
          state.overlaySelectedCodes = null;
          rerenderRolesSection();
          const sec = document.getElementById("rolesSection");
          if (sec && typeof sec.scrollIntoView === "function") sec.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      };
    });
    const ladderStockByCode = {};
    ((D.ladder && D.ladder.levels) || []).forEach(lvl => {
      (lvl.stocks || []).forEach(s => { ladderStockByCode[s.code] = s; });
    });
    document.querySelectorAll("#sec-themes [data-open-stock]").forEach(el => {
      el.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const code = el.getAttribute("data-open-stock");
        const ip = code ? ctx.intradayMap[code] : null;
        if (!ip) return;
        const ls = ladderStockByCode[code] || {};
        const lbTxt = ls.lb_days >= 2 ? `${ls.lb_days}连板` : "首板";
        interactions.openIntradayModal(code, { name: ls.name || code, role: `${lbTxt}${ls.concept_tag ? " · " + ls.concept_tag : ""}` }, ip, idxSparklines);
      };
    });
    document.querySelectorAll("[data-ladder-hl]").forEach(el => {
      el.onclick = () => {
        state.ladderHighlightConcept = el.getAttribute("data-ladder-hl") || "";
        renderDashboard();
      };
    });
    document.querySelectorAll("[data-first-mode]").forEach(el => {
      el.onclick = () => {
        state.firstBoardMode = el.getAttribute("data-first-mode") || "all";
        renderDashboard();
      };
    });

    bindRolesSectionEvents(D, ctx);
    interactions.bindLadderHover(D.ladder || {}, ctx.intradayMap, idxSparklines, D.trade_date);
    interactions.bindSeriesHover(D.market_series || []);
    interactions.bindIndexMiniHover(idxSparklines, D.index_summary || {}, D.index_history || {}, D.trade_date);
    interactions.bindHelpTips();
  }

  function renderToc(hasClusters, hasEbb) {
    if (!dom.tocSidebar) return;
    const groups = [
      {
        num: "01",
        id: "sec-overview",
        label: "大盘总览",
        children: [
          { id: "sub-conclusion", label: "1.1 情绪结论与诊断" },
          { id: "sub-index", label: "1.2 指数结构" },
          { id: "sub-emotion", label: "1.3 市场情绪与连板高度" },
        ],
      },
      {
        num: "02",
        id: "sec-themes",
        label: "主线题材识别",
        children: [
          { id: "sub-clusters", label: "2.1 主线簇概览" },
          { id: "sub-theme-table", label: "2.2 细分题材炒作" },
          { id: "sub-old-potential", label: "2.3 旧主线跟踪与潜力题材挖掘" },
        ],
      },
      { num: "03", id: "sec-ladder", label: "连板天梯图", children: [] },
      { num: "04", id: "rolesSection", label: "角色与分时复盘", children: [] },
    ];

    const items = [];
    groups.forEach(g => {
      items.push({ id: g.id, level: 1, groupId: g.id });
      g.children.forEach(ch => items.push({ id: ch.id, level: 2, groupId: g.id }));
    });

    const shortDate = state.currentDate ? state.currentDate.slice(5) : "";
    dom.tocSidebar.innerHTML = `
      <div class="toc-card">
        <div class="toc-head">
          <span class="toc-title"><i class="toc-title-dot"></i>复盘导航</span>
          ${shortDate ? `<span class="toc-date-pill">${shortDate}</span>` : ""}
        </div>
        <nav class="toc-list">
          ${groups.map(g => `
            <div class="toc-group" data-toc-group="${g.id}">
              <a class="toc-link toc-l1" data-toc-target="${g.id}"><span class="toc-num">${g.num}</span><span>${g.label}</span></a>
              ${g.children.length ? `
                <div class="toc-sublist">
                  ${g.children.map(ch => `<a class="toc-link toc-l2" data-toc-target="${ch.id}">${ch.label}</a>`).join("")}
                </div>
              ` : ""}
            </div>
          `).join("")}
        </nav>
      </div>
    `;

    const links = Array.from(dom.tocSidebar.querySelectorAll("[data-toc-target]"));
    const groupEls = Array.from(dom.tocSidebar.querySelectorAll("[data-toc-group]"));
    const setActiveTarget = (targetId) => {
      const hitItem = items.find(x => x.id === targetId) || items[0];
      links.forEach(a => {
        if (a.classList) a.classList.toggle("active", a.getAttribute("data-toc-target") === targetId);
      });
      groupEls.forEach(ge => {
        if (ge.classList) ge.classList.toggle("has-active", ge.getAttribute("data-toc-group") === hitItem.groupId);
      });
    };

    if (items.length) setActiveTarget(items[0].id);
    links.forEach(a => {
      a.onclick = () => {
        const targetId = a.getAttribute("data-toc-target");
        const targetEl = document.getElementById(targetId);
        if (targetEl && typeof targetEl.scrollIntoView === "function") {
          targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
        }
        setActiveTarget(targetId);
      };
    });

    window.onscroll = () => {
      syncBackToTopVisibility();
      let currentId = items[0].id;
      for (const it of items) {
        const el = document.getElementById(it.id);
        if (el && typeof el.getBoundingClientRect === "function" && el.getBoundingClientRect().top <= 115) {
          currentId = it.id;
        }
      }
      setActiveTarget(currentId);
    };
    syncBackToTopVisibility();
  }

  let scrollAnimRaf = null;
  function cancelScrollToTopAnim() {
    if (scrollAnimRaf !== null && typeof cancelAnimationFrame === "function") cancelAnimationFrame(scrollAnimRaf);
    scrollAnimRaf = null;
  }

  function scrollToTopFast(durationMs) {
    const dur = Math.max(120, Number(durationMs) || 260);
    const getCurY = () => window.scrollY || window.pageYOffset || (document.documentElement && document.documentElement.scrollTop) || 0;
    const setY = (y) => {
      if (typeof window.scrollTo === "function") window.scrollTo(0, y);
      if (document.documentElement) document.documentElement.scrollTop = y;
    };
    const startY = getCurY();
    if (startY <= 0 || typeof requestAnimationFrame !== "function") {
      setY(0);
      syncBackToTopVisibility();
      return;
    }
    cancelScrollToTopAnim();
    const nowFn = (typeof performance !== "undefined" && typeof performance.now === "function")
      ? () => performance.now()
      : () => Date.now();
    const t0 = nowFn();
    const step = () => {
      const p = Math.min(1, (nowFn() - t0) / dur);
      const nextY = Math.round(startY * (1 - (1 - Math.pow(1 - p, 3))));
      setY(nextY);
      if (p < 1 && nextY > 0) scrollAnimRaf = requestAnimationFrame(step);
      else {
        setY(0);
        scrollAnimRaf = null;
        syncBackToTopVisibility();
      }
    };
    scrollAnimRaf = requestAnimationFrame(step);
  }

  function syncBackToTopVisibility() {
    interactions.hideHelpPopover();
    if (!dom.backToTopBtn) return;
    const scrollTop = window.scrollY || window.pageYOffset || (document.documentElement && document.documentElement.scrollTop) || 0;
    const show = scrollTop > 180;
    if (dom.backToTopBtn.classList) dom.backToTopBtn.classList.toggle("visible", show);
    if (typeof dom.backToTopBtn.setAttribute === "function") dom.backToTopBtn.setAttribute("aria-hidden", show ? "false" : "true");
  }

  function closeThemeDockMenu() {
    if (dom.themeDockMenu) dom.themeDockMenu.style.display = "none";
    if (dom.themeDockBtn && typeof dom.themeDockBtn.setAttribute === "function") dom.themeDockBtn.setAttribute("aria-expanded", "false");
  }

  function applyThemeMode(mode) {
    const safeMode = (mode === "light" || mode === "dark" || mode === "system") ? mode : "system";
    try { localStorage.setItem("ashare_theme_mode_v1", safeMode); } catch (_) {}
    const prefersDark = typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)").matches : true;
    const resolved = safeMode === "system" ? (prefersDark ? "dark" : "light") : safeMode;
    document.documentElement.setAttribute("data-theme", resolved);
    if (dom.themeDockIcon) dom.themeDockIcon.textContent = safeMode === "light" ? "☀" : safeMode === "dark" ? "☾" : "◐";
    if (dom.themeDockMenu && typeof dom.themeDockMenu.querySelectorAll === "function") {
      dom.themeDockMenu.querySelectorAll("[data-theme-mode]").forEach(btn => {
        if (btn.classList) btn.classList.toggle("active", btn.getAttribute("data-theme-mode") === safeMode);
      });
    }
  }

  function renderCalendar() {
    if (!dom.calendarPopover) return;
    const entryByDate = new Map(state.manifest.map(m => [m.trade_date, m]));
    const shortStage = (st) => {
      const s = String(st || "").trim();
      if (!s) return "";
      if (s.includes("混沌")) return "混沌";
      return s.replace(/期$/, "").slice(0, 2);
    };
    if (state.calYear === null || state.calMonth === null) {
      const ref = state.currentDate || (state.manifest[0] && state.manifest[0].trade_date) || "2026-12-01";
      state.calYear = Number(ref.slice(0, 4));
      state.calMonth = Number(ref.slice(5, 7)) - 1;
    }
    const startOffset = (new Date(state.calYear, state.calMonth, 1).getDay() + 6) % 7;
    const daysInMonth = new Date(state.calYear, state.calMonth + 1, 0).getDate();

    let cellsHtml = "";
    for (let i = 0; i < startOffset; i++) cellsHtml += `<span class="cal-day empty"></span>`;
    for (let day = 1; day <= daysInMonth; day++) {
      const ds = `${state.calYear}-${String(state.calMonth + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      const entry = entryByDate.get(ds);
      const hasData = !!entry;
      const cls = `cal-day ${hasData ? "has-data" : ""} ${ds === state.currentDate ? "selected" : ""}`;
      if (hasData) {
        const stFull = entry.market_stage || "";
        const stLabel = shortStage(stFull);
        const scTxt = (entry.score !== undefined && entry.score !== null && !Number.isNaN(Number(entry.score)))
          ? Number(entry.score).toFixed(1)
          : "";
        const stCls = utils.stageClass(stFull);
        const tip = `${ds}${stFull ? ` · ${stFull}` : ""}${scTxt ? ` · ${scTxt}分` : ""}`;
        const tagHtml = (stLabel || scTxt)
          ? `<span class="cal-stage-tag ${stCls}">${stLabel ? `<span class="cal-st-name">${stLabel}</span>` : ""}${scTxt ? `<span class="cal-st-score">${scTxt}分</span>` : ""}</span>`
          : '<i class="cal-dot"></i>';
        cellsHtml += `<button type="button" class="${cls}" data-cal-date="${ds}" title="${tip}"><span class="cal-num">${day}</span>${tagHtml}</button>`;
      } else {
        cellsHtml += `<button type="button" class="${cls}" disabled><span class="cal-num">${day}</span></button>`;
      }
    }

    dom.calendarPopover.innerHTML = `
      <div class="cal-head">
        <button type="button" class="cal-nav-btn" data-cal-nav="-1" title="上个月">‹</button>
        <span class="cal-title">${state.calYear} 年 ${state.calMonth + 1} 月</span>
        <button type="button" class="cal-nav-btn" data-cal-nav="1" title="下个月">›</button>
      </div>
      <div class="cal-weekdays"><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span></div>
      <div class="cal-days">${cellsHtml}</div>
      <div class="cal-legend"><span>日期下标注温度档位与分数</span><span>共 ${state.manifest.length} 天可选</span></div>
    `;

    dom.calendarPopover.querySelectorAll("[data-cal-nav]").forEach(btn => {
      btn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        state.calMonth += Number(btn.getAttribute("data-cal-nav"));
        if (state.calMonth < 0) { state.calMonth = 11; state.calYear -= 1; }
        else if (state.calMonth > 11) { state.calMonth = 0; state.calYear += 1; }
        renderCalendar();
      };
    });
    dom.calendarPopover.querySelectorAll("[data-cal-date]").forEach(btn => {
      btn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        const d = btn.getAttribute("data-cal-date");
        closeCalendar();
        if (d) selectDate(d);
      };
    });
  }

  function closeCalendar() {
    if (dom.calendarPopover) dom.calendarPopover.style.display = "none";
    if (dom.datePickerBtn) dom.datePickerBtn.setAttribute("aria-expanded", "false");
  }

  function toggleCalendar() {
    if (!dom.calendarPopover) return;
    if (dom.calendarPopover.style.display === "block") closeCalendar();
    else {
      if (state.currentDate) {
        state.calYear = Number(state.currentDate.slice(0, 4));
        state.calMonth = Number(state.currentDate.slice(5, 7)) - 1;
      }
      renderCalendar();
      dom.calendarPopover.style.display = "block";
      if (dom.datePickerBtn) dom.datePickerBtn.setAttribute("aria-expanded", "true");
    }
  }

  const SECTION_ANCHORS = [
    { id: "sec-overview", fallbackId: "sec-overview" },
    { id: "sub-conclusion", fallbackId: "sec-overview" },
    { id: "sub-index", fallbackId: "sec-overview" },
    { id: "sub-emotion", fallbackId: "sec-overview" },
    { id: "sec-themes", fallbackId: "sec-themes" },
    { id: "sub-clusters", fallbackId: "sec-themes" },
    { id: "sub-theme-table", fallbackId: "sec-themes" },
    { id: "sub-old-potential", fallbackId: "sec-themes" },
    { id: "sec-ladder", fallbackId: "sec-ladder" },
    { id: "rolesSection", fallbackId: "rolesSection" },
  ];

  function getCurScrollY() {
    return window.scrollY || window.pageYOffset || (document.documentElement && document.documentElement.scrollTop) || 0;
  }

  function captureViewportAnchor() {
    const scrollY = getCurScrollY();
    if (scrollY < 40) return null;
    let best = null;
    for (const item of SECTION_ANCHORS) {
      const el = document.getElementById(item.id);
      if (!el || typeof el.getBoundingClientRect !== "function") continue;
      const top = el.getBoundingClientRect().top;
      if (top <= 140) {
        best = { id: item.id, fallbackId: item.fallbackId, top, scrollY };
      }
    }
    return best || { id: "", fallbackId: "", top: 0, scrollY };
  }

  function restoreViewportAnchor(anchor) {
    if (!anchor) return;
    const el = (anchor.id && document.getElementById(anchor.id))
      || (anchor.fallbackId && document.getElementById(anchor.fallbackId))
      || null;
    const curY = getCurScrollY();
    let targetY = anchor.scrollY || 0;
    if (el && typeof el.getBoundingClientRect === "function") {
      targetY = Math.max(0, el.getBoundingClientRect().top + curY - (anchor.top || 0));
    }
    if (typeof window.scrollTo === "function") window.scrollTo(0, targetY);
    if (document.documentElement) document.documentElement.scrollTop = targetY;
    if (typeof window.onscroll === "function") window.onscroll();
    else syncBackToTopVisibility();
  }

  async function selectDate(targetDate, opts) {
    const entry = state.manifest.find(x => x.trade_date === targetDate) || state.manifest[0];
    if (!entry) return;
    const preserveSection = !!(opts && opts.preserveSection);
    const anchor = preserveSection ? captureViewportAnchor() : null;
    state.currentDate = entry.trade_date;
    if (dom.datePickerText) dom.datePickerText.textContent = state.currentDate;
    if (dom.datePickerWeekday) dom.datePickerWeekday.textContent = utils.formatCnWeekday(state.currentDate);
    const titleTxt = utils.formatCnReviewTitle(state.currentDate);
    if (dom.boardTitle) dom.boardTitle.textContent = titleTxt;
    if (typeof document !== "undefined") document.title = titleTxt;
    state.calYear = Number(state.currentDate.slice(0, 4));
    state.calMonth = Number(state.currentDate.slice(5, 7)) - 1;
    closeCalendar();
    state.activeThemeKey = null;
    state.activeStageFilter = "全部";
    state.activeRoleFilter = "全部";
    state.overlaySelectedCodes = null;
    state.ladderHighlightConcept = "";
    state.miniKlineOffsets = {};
    if (dom.intradayModal) dom.intradayModal.style.display = "none";
    if (dom.sparkTooltip) dom.sparkTooltip.style.display = "none";
    if (dom.ladderHoverCard) dom.ladderHoverCard.style.display = "none";
    const idxCard = document.getElementById("indexHoverCard");
    if (idxCard) idxCard.style.display = "none";
    interactions.hideHelpPopover();
    try {
      const [reportData] = await Promise.all([
        data.loadDayReport(entry),
        data.loadDayStockKlines ? data.loadDayStockKlines(entry).catch(() => null) : Promise.resolve(null),
      ]);
      state.currentData = reportData;
      updateHeaderControls();
      renderDashboard();
      if (anchor) {
        restoreViewportAnchor(anchor);
        if (typeof requestAnimationFrame === "function") {
          requestAnimationFrame(() => restoreViewportAnchor(anchor));
        }
      }
      try {
        const url = new URL(window.location.href);
        const latestDate = state.manifest[0] && state.manifest[0].trade_date;
        if (state.currentDate === latestDate) url.searchParams.delete("date");
        else url.searchParams.set("date", state.currentDate);
        window.history.replaceState({}, "", url.toString());
      } catch (_) {}
    } catch (err) {
      dom.appEl.innerHTML = `<div class="card down" style="padding:24px">${err.message}</div>`;
    }
  }

  async function bootstrap() {
    applyThemeMode(utils.getSavedThemeMode());
    if (dom.themeDockBtn) {
      dom.themeDockBtn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (!dom.themeDockMenu) return;
        const isOpen = dom.themeDockMenu.style.display === "flex" || dom.themeDockMenu.style.display === "block";
        if (isOpen) closeThemeDockMenu();
        else {
          if (App.calc) App.calc.close();
          dom.themeDockMenu.style.display = "flex";
          if (typeof dom.themeDockBtn.setAttribute === "function") dom.themeDockBtn.setAttribute("aria-expanded", "true");
        }
      };
    }
    if (App.calc) App.calc.init({ onBeforeOpen: closeThemeDockMenu });
    if (dom.dockPrevDayBtn) {
      dom.dockPrevDayBtn.onclick = () => {
        const idx = state.manifest.findIndex(x => x.trade_date === state.currentDate);
        if (idx >= 0 && idx + 1 < state.manifest.length) selectDate(state.manifest[idx + 1].trade_date, { preserveSection: true });
      };
    }
    if (dom.dockNextDayBtn) {
      dom.dockNextDayBtn.onclick = () => {
        const idx = state.manifest.findIndex(x => x.trade_date === state.currentDate);
        if (idx > 0) selectDate(state.manifest[idx - 1].trade_date, { preserveSection: true });
      };
    }
    if (dom.themeDockMenu && typeof dom.themeDockMenu.querySelectorAll === "function") {
      dom.themeDockMenu.querySelectorAll("[data-theme-mode]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          applyThemeMode(btn.getAttribute("data-theme-mode"));
          closeThemeDockMenu();
        };
      });
    }
    if (typeof window.matchMedia === "function") {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      if (mq && typeof mq.addEventListener === "function") {
        mq.addEventListener("change", () => {
          if (utils.getSavedThemeMode() === "system") applyThemeMode("system");
        });
      }
    }
    if (dom.backToTopBtn) {
      dom.backToTopBtn.onclick = () => scrollToTopFast(260);
      syncBackToTopVisibility();
    }
    if (typeof window.addEventListener === "function") {
      window.addEventListener("scroll", syncBackToTopVisibility, { passive: true });
      window.addEventListener("wheel", cancelScrollToTopAnim, { passive: true });
      window.addEventListener("touchstart", cancelScrollToTopAnim, { passive: true });
    }
    if (dom.datePickerBtn) {
      dom.datePickerBtn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        toggleCalendar();
      };
    }
    if (typeof document.addEventListener === "function") {
      document.addEventListener("click", (e) => {
        if (dom.datePickerWrap && e && e.target && typeof dom.datePickerWrap.contains === "function" && !dom.datePickerWrap.contains(e.target)) closeCalendar();
        if (dom.themeDockWrap && e && e.target && typeof dom.themeDockWrap.contains === "function" && !dom.themeDockWrap.contains(e.target)) closeThemeDockMenu();
        if (dom.calcDockWrap && e && e.target && typeof dom.calcDockWrap.contains === "function" && !dom.calcDockWrap.contains(e.target) && App.calc) App.calc.close();
      });
      document.addEventListener("keydown", (e) => {
        if (e && e.key === "Escape") {
          closeCalendar();
          closeThemeDockMenu();
          if (App.calc) App.calc.close();
          interactions.hideHelpPopover();
          if (dom.ladderHoverCard) dom.ladderHoverCard.style.display = "none";
          const idxCard = document.getElementById("indexHoverCard");
          if (idxCard) idxCard.style.display = "none";
          if (dom.intradayModal) {
            dom.intradayModal.style.display = "none";
            if (dom.sparkTooltip) dom.sparkTooltip.style.display = "none";
          }
        }
      });
    }
    dom.prevDayBtn.onclick = () => {
      const idx = state.manifest.findIndex(x => x.trade_date === state.currentDate);
      if (idx >= 0 && idx + 1 < state.manifest.length) selectDate(state.manifest[idx + 1].trade_date);
    };
    dom.nextDayBtn.onclick = () => {
      const idx = state.manifest.findIndex(x => x.trade_date === state.currentDate);
      if (idx > 0) selectDate(state.manifest[idx - 1].trade_date);
    };

    try {
      const [manifestList] = await Promise.all([data.loadManifest(), data.loadIndexKlines()]);
      state.manifest = manifestList;
      if (!state.manifest.length) {
        if (dom.datePickerText) dom.datePickerText.textContent = "暂无数据";
        dom.appEl.innerHTML = `<div class="card muted" style="padding:32px;text-align:center">暂无盘后复盘数据，请先运行 <code>python jobs/post_market_job.py --stage 3</code> 生成每日数据。</div>`;
        return;
      }
      const params = new URLSearchParams(window.location.search);
      const reqDate = params.get("date");
      const initial = (reqDate && reqDate !== "latest" && state.manifest.some(m => m.trade_date === reqDate))
        ? reqDate
        : state.manifest[0].trade_date;
      await selectDate(initial);
    } catch (err) {
      dom.appEl.innerHTML = `<div class="card down" style="padding:24px">初始化失败：${err.message}</div>`;
    }
  }

  bootstrap();
})();
