/* 右侧停靠栏计算器模块：常规四则运算 + 历史记录 / A股持仓盈亏（含真实税费与保本价）/ 补仓均价测算 */
(function () {
  const App = window.ReviewApp;
  const FEE_STORAGE_KEY = "review_calc_fees_v1";

  function evalCalcExpression(rawExpr) {
    const src = String(rawExpr || "")
      .replace(/×/g, "*")
      .replace(/÷/g, "/")
      .replace(/−/g, "-")
      .replace(/\s+/g, "");
    if (!src) return null;
    if (!/^[0-9+\-*/().%]+$/.test(src)) return NaN;
    let pos = 0;
    const peek = () => src[pos];
    const next = () => src[pos++];

    const parseNumber = () => {
      const start = pos;
      let hasDot = false;
      while (pos < src.length) {
        const ch = src[pos];
        if (ch >= "0" && ch <= "9") pos++;
        else if (ch === "." && !hasDot) { hasDot = true; pos++; }
        else break;
      }
      if (pos === start) return NaN;
      const num = Number(src.slice(start, pos));
      return Number.isFinite(num) ? num : NaN;
    };

    const parseFactor = () => {
      if (peek() === "+") { next(); return parseFactor(); }
      if (peek() === "-") { next(); return -parseFactor(); }
      let v;
      if (peek() === "(") {
        next();
        v = parseExpr();
        if (peek() !== ")") return NaN;
        next();
      } else {
        v = parseNumber();
      }
      while (peek() === "%") {
        next();
        v = v / 100;
      }
      return v;
    };

    const parseTerm = () => {
      let left = parseFactor();
      while (peek() === "*" || peek() === "/") {
        const op = next();
        const right = parseFactor();
        if (!Number.isFinite(right)) return NaN;
        if (op === "*") left = left * right;
        else {
          if (right === 0) return Infinity;
          left = left / right;
        }
      }
      return left;
    };

    const parseExpr = () => {
      let left = parseTerm();
      while (peek() === "+" || peek() === "-") {
        const op = next();
        const right = parseTerm();
        if (!Number.isFinite(right)) return NaN;
        left = op === "+" ? left + right : left - right;
      }
      return left;
    };

    const result = parseExpr();
    if (pos !== src.length || !Number.isFinite(result)) return result === Infinity ? Infinity : NaN;
    return Number(result.toPrecision(12));
  }

  function calcPositionPnL(params) {
    const buyPrice = Number(params.buyPrice);
    const sellPrice = Number(params.sellPrice);
    const shares = Number(params.shares);
    const commWan = Math.max(0, Number(params.commWan ?? 2.5));
    const stampPerMill = Math.max(0, Number(params.stampPerMill ?? 0.5));
    const transferPerMill = Math.max(0, Number(params.transferPerMill ?? 0.01));
    const freeMin5 = !!params.freeMin5;

    if (!Number.isFinite(buyPrice) || buyPrice <= 0 || !Number.isFinite(shares) || shares <= 0) {
      return null;
    }

    const commRate = commWan / 10000;
    const stampRate = stampPerMill / 1000;
    const transferRate = transferPerMill / 1000;
    const minComm = freeMin5 ? 0 : 5;

    const buyAmt = buyPrice * shares;
    const buyComm = Math.max(minComm, buyAmt * commRate);
    const buyTransfer = buyAmt * transferRate;
    const totalCost = buyAmt + buyComm + buyTransfer;

    // 精确求解卖后净回笼 = totalCost 的保本卖出价
    const denomRate = 1 - commRate - stampRate - transferRate;
    let breakeven = NaN;
    if (denomRate > 0) {
      const p1 = totalCost / (shares * denomRate);
      if (p1 * shares * commRate >= minComm) {
        breakeven = p1;
      } else {
        const denomFixed = 1 - stampRate - transferRate;
        breakeven = denomFixed > 0 ? (totalCost + minComm) / (shares * denomFixed) : NaN;
      }
    }

    const hasSell = Number.isFinite(sellPrice) && sellPrice > 0;
    if (!hasSell) {
      return {
        buyAmt,
        buyComm,
        buyTransfer,
        totalCost,
        breakeven,
        hasSell: false,
      };
    }

    const sellAmt = sellPrice * shares;
    const sellComm = Math.max(minComm, sellAmt * commRate);
    const sellStamp = sellAmt * stampRate;
    const sellTransfer = sellAmt * transferRate;
    const sellFees = sellComm + sellStamp + sellTransfer;
    const netProceeds = sellAmt - sellFees;
    const totalFees = buyComm + buyTransfer + sellFees;
    const grossPnl = sellAmt - buyAmt;
    const netPnl = netProceeds - totalCost;
    const netPct = totalCost > 0 ? (netPnl / totalCost) * 100 : 0;
    const grossPct = buyAmt > 0 ? (grossPnl / buyAmt) * 100 : 0;

    return {
      buyAmt,
      sellAmt,
      buyComm,
      buyTransfer,
      sellComm,
      sellStamp,
      sellTransfer,
      totalCost,
      totalFees,
      grossPnl,
      grossPct,
      netPnl,
      netPct,
      breakeven,
      hasSell: true,
    };
  }

  function calcAvgCost(params) {
    const oldPrice = Number(params.oldPrice);
    const oldShares = Number(params.oldShares);
    const addPrice = Number(params.addPrice);
    const addShares = Number(params.addShares);
    if (
      !Number.isFinite(oldPrice) || oldPrice <= 0 ||
      !Number.isFinite(oldShares) || oldShares <= 0 ||
      !Number.isFinite(addPrice) || addPrice <= 0 ||
      !Number.isFinite(addShares) || addShares <= 0
    ) {
      return null;
    }
    const oldAmt = oldPrice * oldShares;
    const addAmt = addPrice * addShares;
    const totalShares = oldShares + addShares;
    const totalAmt = oldAmt + addAmt;
    const newAvg = totalAmt / totalShares;
    const avgDeltaPct = ((newAvg - oldPrice) / oldPrice) * 100;
    return { oldAmt, addAmt, totalShares, totalAmt, newAvg, avgDeltaPct };
  }

  function formatDisplayExpr(exprStr) {
    return String(exprStr || "").replace(/\*/g, "×").replace(/\//g, "÷");
  }

  function fmtMoney(v, signed = false) {
    if (!Number.isFinite(v)) return "-";
    const absStr = Math.abs(v).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (v < -1e-9) return `-${absStr}`;
    if (signed && v > 1e-9) return `+${absStr}`;
    return absStr;
  }

  function fmtPctSigned(v) {
    if (!Number.isFinite(v)) return "-";
    return `${v > 1e-9 ? "+" : ""}${v.toFixed(2)}%`;
  }

  function loadSavedFees() {
    try {
      const raw = localStorage.getItem(FEE_STORAGE_KEY);
      if (raw) {
        const obj = JSON.parse(raw);
        return {
          commWan: obj.commWan !== undefined ? String(obj.commWan) : "2.5",
          stampPerMill: obj.stampPerMill !== undefined ? String(obj.stampPerMill) : "0.5",
          transferPerMill: obj.transferPerMill !== undefined ? String(obj.transferPerMill) : "0.01",
          freeMin5: !!obj.freeMin5,
        };
      }
    } catch (_) {}
    return { commWan: "2.5", stampPerMill: "0.5", transferPerMill: "0.01", freeMin5: false };
  }

  function saveFees(fees) {
    try {
      localStorage.setItem(FEE_STORAGE_KEY, JSON.stringify(fees));
    } catch (_) {}
  }

  function closePanel() {
    const dom = App.dom;
    if (dom.calcDockPanel) dom.calcDockPanel.style.display = "none";
    if (dom.calcDockBtn && typeof dom.calcDockBtn.setAttribute === "function") {
      dom.calcDockBtn.setAttribute("aria-expanded", "false");
    }
  }

  function isPanelOpen() {
    const dom = App.dom;
    if (!dom.calcDockPanel) return false;
    return dom.calcDockPanel.style.display === "flex" || dom.calcDockPanel.style.display === "block";
  }

  function initCalculatorDock(opts) {
    const dom = App.dom;
    const onBeforeOpen = opts && opts.onBeforeOpen;
    if (!dom.calcDockBtn || !dom.calcDockPanel) return;

    let activeTab = "basic";
    let expr = "";
    let justEvaluated = false;
    let lastPreview = "";
    let copyTimer = null;
    const history = [];

    const byId = (id) => document.getElementById(id);

    const renderBasic = (valOverride) => {
      if (dom.calcExpr) dom.calcExpr.textContent = lastPreview;
      if (dom.calcVal) {
        dom.calcVal.textContent = valOverride !== undefined ? valOverride : (expr ? formatDisplayExpr(expr) : "0");
      }
    };

    const renderHistory = () => {
      const box = byId("calcHistory");
      if (!box) return;
      if (!history.length) {
        box.innerHTML = "";
        box.style.display = "none";
        return;
      }
      box.style.display = "flex";
      box.innerHTML = history.slice(0, 4).map((item, idx) =>
        `<button type="button" class="calc-hist-item mono" data-hist-idx="${idx}" title="点击复用结果">${item.expr} = <b>${item.val}</b></button>`
      ).join("");
      box.querySelectorAll("[data-hist-idx]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          const hit = history[Number(btn.getAttribute("data-hist-idx"))];
          if (!hit) return;
          expr = String(hit.val);
          lastPreview = "";
          justEvaluated = false;
          renderBasic();
        };
      });
    };

    const switchTab = (tab) => {
      activeTab = tab || "basic";
      if (dom.calcDockPanel && typeof dom.calcDockPanel.querySelectorAll === "function") {
        dom.calcDockPanel.querySelectorAll("[data-calc-tab]").forEach(btn => {
          const isAct = btn.getAttribute("data-calc-tab") === activeTab;
          if (btn.classList) btn.classList.toggle("active", isAct);
          if (typeof btn.setAttribute === "function") btn.setAttribute("aria-selected", isAct ? "true" : "false");
        });
        dom.calcDockPanel.querySelectorAll("[data-calc-pane]").forEach(pane => {
          if (pane.style) pane.style.display = pane.getAttribute("data-calc-pane") === activeTab ? "flex" : "none";
        });
      }
      if (activeTab === "pnl") renderPnl();
      else if (activeTab === "avg") renderAvg();
      else renderBasic();
    };

    const handleBasicKey = (key) => {
      if (key === "clear") {
        expr = "";
        lastPreview = "";
        justEvaluated = false;
        renderBasic("0");
        return;
      }
      if (key === "back") {
        if (justEvaluated) {
          expr = "";
          lastPreview = "";
          justEvaluated = false;
        } else {
          expr = expr.slice(0, -1);
        }
        renderBasic();
        return;
      }
      if (key === "neg") {
        const val = evalCalcExpression(expr || "0");
        if (Number.isFinite(val)) {
          expr = String(-val);
          lastPreview = "";
          justEvaluated = false;
          renderBasic();
        }
        return;
      }
      if (key === "=") {
        if (!expr) return;
        const val = evalCalcExpression(expr);
        if (val === Infinity) {
          lastPreview = formatDisplayExpr(expr) + " =";
          expr = "";
          justEvaluated = true;
          renderBasic("除数不能为0");
          return;
        }
        if (val === null || Number.isNaN(val)) {
          renderBasic("表达式错误");
          justEvaluated = true;
          return;
        }
        const disp = formatDisplayExpr(expr);
        lastPreview = `${disp} =`;
        history.unshift({ expr: disp, val });
        if (history.length > 8) history.pop();
        expr = String(val);
        justEvaluated = true;
        renderBasic();
        renderHistory();
        return;
      }
      const isOp = ["+", "-", "*", "/"].includes(key);
      if (justEvaluated) {
        if (isOp || key === "%") {
          justEvaluated = false;
        } else {
          expr = "";
          lastPreview = "";
          justEvaluated = false;
        }
      }
      if (isOp) {
        if (!expr) {
          if (key === "-") expr = "-";
        } else if (/[+\-*/]$/.test(expr)) {
          expr = expr.slice(0, -1) + key;
        } else {
          expr += key;
        }
      } else if (key === ".") {
        const seg = expr.split(/[+\-*/()]/).pop() || "";
        if (!seg.includes(".")) expr += seg ? "." : "0.";
      } else if (key === "%") {
        if (expr && /[0-9)]$/.test(expr)) expr += "%";
      } else if (/^[0-9()]$/.test(key)) {
        if (expr === "0" && /^[0-9]$/.test(key)) expr = key;
        else expr += key;
      }
      renderBasic();
    };

    const getPnlInputs = () => ({
      buyPrice: (byId("pnlBuyPrice") && byId("pnlBuyPrice").value) || "",
      shares: (byId("pnlShares") && byId("pnlShares").value) || "",
      sellPrice: (byId("pnlSellPrice") && byId("pnlSellPrice").value) || "",
      commWan: (byId("pnlCommWan") && byId("pnlCommWan").value) || "2.5",
      stampPerMill: (byId("pnlStamp") && byId("pnlStamp").value) || "0.5",
      transferPerMill: (byId("pnlTransfer") && byId("pnlTransfer").value) || "0.01",
      freeMin5: !!(byId("pnlFreeMin5") && byId("pnlFreeMin5").checked),
    });

    const renderPnl = () => {
      const box = byId("pnlResultBox");
      if (!box) return;
      const inp = getPnlInputs();
      const res = calcPositionPnL(inp);
      if (!res) {
        box.innerHTML = `<div class="pnl-empty">输入买入均价与股数后自动测算（默认含买/卖佣金、印花税与过户费）</div>`;
        return;
      }
      const beTxt = Number.isFinite(res.breakeven) ? res.breakeven.toFixed(3) : "-";
      const beMovePct = Number.isFinite(res.breakeven) && Number(inp.buyPrice) > 0
        ? ((res.breakeven / Number(inp.buyPrice) - 1) * 100)
        : NaN;
      if (!res.hasSell) {
        box.innerHTML = `
          <div class="pnl-hero">
            <div>
              <div class="pnl-hero-k">保本卖出价（含双边税费）</div>
              <div class="pnl-hero-v mono">${beTxt}</div>
            </div>
            <div class="pnl-hero-pct mono muted">${Number.isFinite(beMovePct) ? fmtPctSigned(beMovePct) : "-"}</div>
          </div>
          <div class="pnl-kv-grid">
            <div class="pnl-kv"><span>买入金额</span><b class="mono">${fmtMoney(res.buyAmt)}</b></div>
            <div class="pnl-kv"><span>买入成本(含费)</span><b class="mono">${fmtMoney(res.totalCost)}</b></div>
            <div class="pnl-kv"><span>买佣 / 过户</span><b class="mono">${res.buyComm.toFixed(2)} / ${res.buyTransfer.toFixed(2)}</b></div>
            <div class="pnl-kv"><span>提示</span><b class="muted">填入卖出/现价</b></div>
          </div>
        `;
        return;
      }
      const cls = res.netPnl > 1e-6 ? "up" : res.netPnl < -1e-6 ? "down" : "muted";
      box.innerHTML = `
        <div class="pnl-hero">
          <div>
            <div class="pnl-hero-k">净盈亏（扣除双边税费）</div>
            <div class="pnl-hero-v mono ${cls}">${fmtMoney(res.netPnl, true)} 元</div>
          </div>
          <div class="pnl-hero-pct mono ${cls}">${fmtPctSigned(res.netPct)}</div>
        </div>
        <div class="pnl-kv-grid">
          <div class="pnl-kv"><span>毛盈亏</span><b class="mono ${res.grossPnl >= 0 ? 'up' : 'down'}">${fmtMoney(res.grossPnl, true)}</b></div>
          <div class="pnl-kv"><span>保本卖出价</span><b class="mono">${beTxt}</b></div>
          <div class="pnl-kv"><span>买入总额</span><b class="mono">${fmtMoney(res.buyAmt)}</b></div>
          <div class="pnl-kv"><span>卖出总额</span><b class="mono">${fmtMoney(res.sellAmt)}</b></div>
          <div class="pnl-kv pnl-kv-full">
            <span>交易税费合计</span>
            <b class="mono">${res.totalFees.toFixed(2)} 元</b>
          </div>
        </div>
        <div class="pnl-fee-detail mono">买佣 ${res.buyComm.toFixed(2)} · 卖佣 ${res.sellComm.toFixed(2)} · 印花 ${res.sellStamp.toFixed(2)} · 过户 ${(res.buyTransfer + res.sellTransfer).toFixed(2)}</div>
      `;
    };

    const renderAvg = () => {
      const box = byId("avgResultBox");
      if (!box) return;
      const res = calcAvgCost({
        oldPrice: (byId("avgOldPrice") && byId("avgOldPrice").value) || "",
        oldShares: (byId("avgOldShares") && byId("avgOldShares").value) || "",
        addPrice: (byId("avgAddPrice") && byId("avgAddPrice").value) || "",
        addShares: (byId("avgAddShares") && byId("avgAddShares").value) || "",
      });
      if (!res) {
        box.innerHTML = `<div class="pnl-empty">输入原持仓与计划补仓参数，自动计算摊薄后的成本均价</div>`;
        return;
      }
      const cls = res.avgDeltaPct < -1e-6 ? "down" : res.avgDeltaPct > 1e-6 ? "up" : "muted";
      box.innerHTML = `
        <div class="pnl-hero">
          <div>
            <div class="pnl-hero-k">补仓后新均价</div>
            <div class="pnl-hero-v mono">${res.newAvg.toFixed(3)}</div>
          </div>
          <div class="pnl-hero-pct mono ${cls}">${fmtPctSigned(res.avgDeltaPct)}</div>
        </div>
        <div class="pnl-kv-grid">
          <div class="pnl-kv"><span>合计股数</span><b class="mono">${res.totalShares.toLocaleString("zh-CN")} 股</b></div>
          <div class="pnl-kv"><span>补仓金额</span><b class="mono">${fmtMoney(res.addAmt)}</b></div>
          <div class="pnl-kv pnl-kv-full"><span>总投入本金</span><b class="mono">${fmtMoney(res.totalAmt)} 元</b></div>
        </div>
        <button type="button" class="calc-sync-btn" id="avgSyncToPnlBtn">同步到「持仓盈亏」测算 →</button>
      `;
      const syncBtn = byId("avgSyncToPnlBtn");
      if (syncBtn) {
        syncBtn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          const bp = byId("pnlBuyPrice"), sh = byId("pnlShares");
          if (bp) bp.value = res.newAvg.toFixed(3);
          if (sh) sh.value = String(res.totalShares);
          switchTab("pnl");
        };
      }
    };

    // 恢复已保存的费率参数
    const savedFees = loadSavedFees();
    if (byId("pnlCommWan")) byId("pnlCommWan").value = savedFees.commWan;
    if (byId("pnlStamp")) byId("pnlStamp").value = savedFees.stampPerMill;
    if (byId("pnlTransfer")) byId("pnlTransfer").value = savedFees.transferPerMill;
    if (byId("pnlFreeMin5")) byId("pnlFreeMin5").checked = !!savedFees.freeMin5;

    dom.calcDockBtn.onclick = (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      if (isPanelOpen()) closePanel();
      else {
        if (onBeforeOpen) onBeforeOpen();
        dom.calcDockPanel.style.display = "flex";
        if (typeof dom.calcDockBtn.setAttribute === "function") dom.calcDockBtn.setAttribute("aria-expanded", "true");
        switchTab(activeTab);
      }
    };
    if (dom.calcCloseBtn) {
      dom.calcCloseBtn.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        closePanel();
      };
    }
    if (typeof dom.calcDockPanel.querySelectorAll === "function") {
      dom.calcDockPanel.querySelectorAll("[data-calc-tab]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          switchTab(btn.getAttribute("data-calc-tab"));
        };
      });
    }
    if (dom.calcGrid && typeof dom.calcGrid.querySelectorAll === "function") {
      dom.calcGrid.querySelectorAll("[data-calc]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          handleBasicKey(btn.getAttribute("data-calc"));
        };
      });
    }
    if (dom.calcDisplay) {
      dom.calcDisplay.onclick = () => {
        const txt = dom.calcVal ? dom.calcVal.textContent : "";
        if (!txt || txt === "0" || txt === "表达式错误" || txt === "除数不能为0") return;
        const copyVal = txt.replace(/×/g, "*").replace(/÷/g, "/");
        if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(copyVal).catch(() => {});
        }
        if (dom.calcExpr) {
          const prev = dom.calcExpr.textContent;
          dom.calcExpr.textContent = "已复制结果";
          if (copyTimer) clearTimeout(copyTimer);
          copyTimer = setTimeout(() => { if (dom.calcExpr) dom.calcExpr.textContent = prev; }, 900);
        }
      };
    }

    // 绑定持仓盈亏实时计算与费率持久化
    ["pnlBuyPrice", "pnlShares", "pnlSellPrice", "pnlCommWan", "pnlStamp", "pnlTransfer", "pnlFreeMin5"].forEach(id => {
      const el = byId(id);
      if (!el) return;
      const evt = id === "pnlFreeMin5" ? "onchange" : "oninput";
      el[evt] = () => {
        if (["pnlCommWan", "pnlStamp", "pnlTransfer", "pnlFreeMin5"].includes(id)) {
          const cur = getPnlInputs();
          saveFees({
            commWan: cur.commWan,
            stampPerMill: cur.stampPerMill,
            transferPerMill: cur.transferPerMill,
            freeMin5: cur.freeMin5,
          });
        }
        renderPnl();
      };
    });
    if (typeof dom.calcDockPanel.querySelectorAll === "function") {
      dom.calcDockPanel.querySelectorAll("[data-pnl-shares]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          const sh = byId("pnlShares");
          if (sh) sh.value = btn.getAttribute("data-pnl-shares");
          renderPnl();
        };
      });
      dom.calcDockPanel.querySelectorAll("[data-pnl-pct]").forEach(btn => {
        btn.onclick = (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          const bp = Number((byId("pnlBuyPrice") && byId("pnlBuyPrice").value) || 0);
          const pct = Number(btn.getAttribute("data-pnl-pct"));
          const sp = byId("pnlSellPrice");
          if (bp > 0 && Number.isFinite(pct) && sp) {
            sp.value = (bp * (1 + pct / 100)).toFixed(2);
            renderPnl();
          }
        };
      });
    }
    const pnlReset = byId("pnlResetBtn");
    if (pnlReset) {
      pnlReset.onclick = (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (byId("pnlBuyPrice")) byId("pnlBuyPrice").value = "";
        if (byId("pnlShares")) byId("pnlShares").value = "1000";
        if (byId("pnlSellPrice")) byId("pnlSellPrice").value = "";
        renderPnl();
      };
    }

    // 绑定补仓均价实时计算
    ["avgOldPrice", "avgOldShares", "avgAddPrice", "avgAddShares"].forEach(id => {
      const el = byId(id);
      if (el) el.oninput = renderAvg;
    });

    // 仅在「常规」分页且焦点不在输入框时响应键盘运算键
    if (typeof document.addEventListener === "function") {
      document.addEventListener("keydown", (e) => {
        if (!isPanelOpen() || activeTab !== "basic" || !e) return;
        const tag = e.target && e.target.tagName ? e.target.tagName.toUpperCase() : "";
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
        const k = e.key;
        if (k === "Enter" || k === "=") { e.preventDefault(); handleBasicKey("="); }
        else if (k === "Backspace") { e.preventDefault(); handleBasicKey("back"); }
        else if (k === "Delete" || k === "c" || k === "C") { handleBasicKey("clear"); }
        else if (/^[0-9+\-*/.%()]$/.test(k)) { e.preventDefault(); handleBasicKey(k); }
      });
    }

    renderHistory();
    renderPnl();
    renderAvg();
  }

  App.calc = {
    evalCalcExpression,
    calcPositionPnL,
    calcAvgCost,
    init: initCalculatorDock,
    close: closePanel,
    isOpen: isPanelOpen,
  };
})();
