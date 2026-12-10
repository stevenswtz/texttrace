/* TextTrace — Apple × Grammarly × Turnitin Interactive Controller */
(() => {
  "use strict";

  const SAMPLES = {
    mixed: {
      title: "Mixed English Sample",
      text:
        "Furthermore, it is important to note that artificial intelligence plays a pivotal role in transforming modern educational workflows. In order to utilize these comprehensive tools effectively, organizations must take into consideration a large number of ethical and operational factors, which can significantly impact long-term adoption. In conclusion, leveraging these innovative solutions fosters enhanced productivity.\n\n" +
        "Honestly, I spilled iced coffee on my notes five minutes before the 9 a.m. standup, so half my sprint checklist turned into a brown smudge. Still, we tracked down the bug—a stale cache key was breaking pagination on older iPhones. Five-line fix, two unit tests, shipped before lunch.",
    },
    ai: {
      title: "AI Essay Sample",
      text:
        "Furthermore, it is important to note that artificial intelligence plays a pivotal role in transforming modern educational workflows. In order to utilize these comprehensive tools effectively, organizations must take into consideration a large number of ethical and operational factors, which can significantly impact long-term adoption. Moreover, leveraging these innovative solutions fosters enhanced productivity and streamlined workflows across diverse domains. In conclusion, teams must implement robust strategies to navigate this ever-evolving landscape.",
    },
    zh: {
      title: "中文／廣東話測試",
      text:
        "總而言之，人工智能在當今社會扮演著至關重要的角色。值得注意的是，深入探討這項技術對教育與職場的影響不言而喻。與此同時，這也是一把雙刃劍，我們必須審慎面對並制定完善的應對策略。\n\n" +
        "今朝返工差啲遲到，落樓買杯凍啡仲要排長龍，結果趕到地鐵門閂前最後一秒先入到車廂。上到公司開會又傾咗成個鐘都未定到 deadline，真係好想快啲放工。",
    },
  };

  const state = {
    engines: [],
    defaultEngine: null,
    currentDraftId: null,
    lastReport: null,
    lastParagraphs: null,
    lastBatchCsv: "",
    humMode: "deep",
    humImp: "subtle",
    humEngine: "cpu",
    humSeed: 1,
    activeParaIdx: null,
    activeSentence: null,
    popSeed: 1,
    popRewrite: null,
  };

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  let toastTimer = null;
  let toastActionHandler = null;
  function showToast(msg, actionLabel = null, onAction = null) {
    const el = $("toast");
    const msgEl = $("toast-msg");
    const actEl = $("toast-action");
    if (msgEl) msgEl.textContent = msg;
    else el.textContent = msg;
    toastActionHandler = onAction;
    if (actEl) {
      if (actionLabel && typeof onAction === "function") {
        actEl.textContent = actionLabel;
        actEl.hidden = false;
      } else {
        actEl.hidden = true;
      }
    }
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, actionLabel ? 5500 : 2800);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
      return data;
    }
    if (!res.ok) throw new Error(`Request failed (${res.status})`);
    return res;
  }

  function clsKey(label) {
    if (label === "AI-like") return "ai";
    if (label === "Human-like") return "human";
    if (label === "Uncertain") return "uncertain";
    return "";
  }

  function friendlyVerdict(label) {
    if (label === "AI-like") return "Likely AI-written";
    if (label === "Human-like") return "Likely Human";
    if (label === "Uncertain") return "Mixed / Uncertain";
    return "Not enough text";
  }

  function friendlyTag(label) {
    if (label === "AI-like") return "AI-like";
    if (label === "Human-like") return "Human";
    if (label === "Uncertain") return "Uncertain";
    return "Short";
  }

  /* ============================================================
     MODALS, DRAWER & POPOVERS
     ============================================================ */
  function closeMenus() {
    $("samples-popover").hidden = true;
    $("export-popover").hidden = true;
    if ($("engine-popover")) $("engine-popover").hidden = true;
    if ($("hum-engine-popover")) $("hum-engine-popover").hidden = true;
  }

  function hideSelectionBar() {
    if ($("selection-bar")) $("selection-bar").hidden = true;
    state._selectedText = "";
  }

  function closeCommandPalette() {
    if ($("cmd-backdrop")) $("cmd-backdrop").hidden = true;
    if ($("cmd-palette")) $("cmd-palette").hidden = true;
  }

  function closeInlinePopover() {
    $("inline-popover").hidden = true;
    state.activeParaIdx = null;
    state.activeSentence = null;
    state.popRewrite = null;
    document.querySelectorAll(".hl-block.selected, .hl-sent.selected").forEach((el) => el.classList.remove("selected"));
  }

  function openModal(id) {
    closeMenus();
    closeInlinePopover();
    closeCommandPalette();
    hideSelectionBar();
    document.querySelectorAll(".modal").forEach((m) => (m.hidden = true));
    $("modal-backdrop").hidden = false;
    $(id).hidden = false;
  }

  function closeAllModals() {
    $("modal-backdrop").hidden = true;
    document.querySelectorAll(".modal").forEach((m) => (m.hidden = true));
  }

  function openDrawer() {
    closeMenus();
    closeInlinePopover();
    $("drawer-backdrop").hidden = false;
    $("history-drawer").hidden = false;
    loadDrafts();
    loadHistory();
  }

  function closeDrawer() {
    $("drawer-backdrop").hidden = true;
    $("history-drawer").hidden = true;
  }

  /* Theme */
  function initTheme() {
    document.documentElement.setAttribute("data-theme", localStorage.getItem("tt_theme") || "light");
  }
  function toggleTheme() {
    const next = (document.documentElement.getAttribute("data-theme") || "light") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("tt_theme", next);
  }

  /* Top Mode Switcher */
  function switchTab(tab) {
    closeMenus();
    closeInlinePopover();
    document.querySelectorAll(".mode-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tab}`));
    if (tab === "rewrite" && !$("hum-input").value.trim() && $("editor-text").value.trim()) {
      $("hum-input").value = $("editor-text").value;
    }
  }

  function updateCounts() {
    const text = $("editor-text").value;
    const trimmed = text.trim();
    const cjk = (trimmed.match(/[\u3400-\u4dbf\u4e00-\u9fff]/g) || []).length;
    const latin = (trimmed.match(/[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g) || []).length;
    const units = cjk > latin ? cjk + latin : latin;
    const paras = trimmed ? trimmed.split(/\r?\n[ \t]*\r?\n+/).filter((p) => p.trim()).length : 0;
    $("count-words").textContent = cjk > latin ? `${units} characters` : `${units} ${units === 1 ? "word" : "words"}`;
    $("count-paras").textContent = `${paras} ${paras === 1 ? "paragraph" : "paragraphs"}`;
  }

  /* Engines */
  function shortEngineName(eng) {
    if (!eng) return "Local Model";
    const name = eng.name || eng.id || "Local";
    return name.replace(/\s*\([^)]*\)/g, "").trim();
  }

  function syncEngineQuickUI() {
    const curId = $("engine-select").value || state.defaultEngine;
    const cur = state.engines.find((e) => e.id === curId) || state.engines[0];
    if ($("engine-quick-label")) {
      $("engine-quick-label").textContent = shortEngineName(cur);
    }
    const pop = $("engine-popover");
    if (pop && state.engines.length) {
      pop.innerHTML = state.engines
        .map((e) => {
          const active = e.id === curId;
          return `
            <button class="menu-item" data-pick-engine="${esc(e.id)}" type="button">
              <div class="menu-item-top">
                <strong>${esc(shortEngineName(e))}</strong>
                ${active ? '<span class="menu-check">✓</span>' : ""}
              </div>
              <span>${esc(e.description || e.name || "")}</span>
            </button>`;
        })
        .join("");
      pop.querySelectorAll("[data-pick-engine]").forEach((btn) => {
        btn.addEventListener("click", () => {
          $("engine-select").value = btn.dataset.pickEngine;
          syncModes();
          syncEngineQuickUI();
          closeMenus();
          showToast(`Switched detector to ${$("engine-quick-label").textContent}`);
        });
      });
    }
  }

  function syncHumEngineUI(eng) {
    state.humEngine = eng;
    $("hum-eng-group").querySelectorAll(".pill-seg-btn").forEach((x) =>
      x.classList.toggle("active", x.dataset.heng === eng)
    );
    $("hum-llm-inst-wrap").hidden = eng === "cpu";
    const labels = { llm: "Local MLX", cloud: "Cloud API", cpu: "Instant CPU" };
    if ($("hum-engine-quick-label")) {
      $("hum-engine-quick-label").textContent = labels[eng] || "Local MLX";
    }
  }

  async function loadEngines() {
    try {
      const cat = await api("/api/engines");
      state.engines = cat.engines || [];
      state.defaultEngine = cat.default_engine || (state.engines[0] && state.engines[0].id);
      $("engine-select").innerHTML = state.engines
        .map((e) => `<option value="${esc(e.id)}">${esc(e.name)}</option>`)
        .join("");
      if (state.defaultEngine) $("engine-select").value = state.defaultEngine;
      syncModes();
      syncEngineQuickUI();
      // Auto-select Neural AI (MLX) in Rewrite Studio when Apple Silicon MLX is available
      syncHumEngineUI(cat.mlx_available ? "llm" : "cpu");
    } catch (err) {
      showToast(err.message);
    }
  }

  function syncModes() {
    const eng = state.engines.find((e) => e.id === $("engine-select").value);
    const modes = (eng && eng.modes) || [{ id: "default", label: "Default" }];
    $("mode-select").innerHTML = modes
      .map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`)
      .join("");
  }

  /* ============================================================
     CHECK WORKFLOW + GRAMMARLY INLINE HIGHLIGHTS
     ============================================================ */
  function setCanvasMode(mode) {
    const isInspect = mode === "inspect";
    $("btn-mode-edit").classList.toggle("active", !isInspect);
    $("btn-mode-inspect").classList.toggle("active", isInspect);
    $("editor-text").hidden = isInspect;
    $("inspect-canvas").hidden = !isInspect;
    if (!isInspect) closeInlinePopover();
  }

  function underlineFormulaic(rawText, hits) {
    let html = esc(rawText);
    if (!hits || !hits.length) return html;
    const sorted = [...new Set(hits)].sort((a, b) => b.length - a.length);
    for (const phrase of sorted) {
      const escaped = esc(phrase).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(`(${escaped})`, "gi");
      html = html.replace(re, '<span class="hl-phrase">$1</span>');
    }
    return html;
  }

  async function runCheck() {
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Paste or write some text first");
    closeInlinePopover();
    const engine = $("engine-select").value || state.defaultEngine || "v7_multiview";
    const mode = $("mode-select").value || "strict";
    const docName = $("doc-title").value.trim() || "Untitled Document";

    const btn = $("btn-analyze");
    btn.disabled = true;
    const btnSpan = btn.querySelector("span");
    if (btnSpan) btnSpan.textContent = "Checking…";
    else btn.textContent = "Checking…";

    if ($("score-loading")) {
      $("score-empty").hidden = true;
      $("score-result").hidden = true;
      $("score-loading").hidden = false;
    }

    try {
      const [report, paras] = await Promise.all([
        api("/api/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, document_name: docName, engine, mode }),
        }),
        api("/api/paragraph-analysis", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, engine, mode, min_words: 25 }),
        }),
      ]);
      state.lastReport = report;
      state.lastParagraphs = paras;
      if ($("score-loading")) $("score-loading").hidden = true;
      renderScoreRing(report, paras);
      renderInspectCanvas(paras, text);
      renderPassagesRail(paras);
      renderBreakdownModal(report);
      $("btn-mode-inspect").disabled = false;
      setCanvasMode("inspect");
      loadHistory();
    } catch (err) {
      if ($("score-loading")) $("score-loading").hidden = true;
      if (state.lastReport) $("score-result").hidden = false;
      else $("score-empty").hidden = false;
      showToast(err.message);
    } finally {
      btn.disabled = false;
      if (btnSpan) btnSpan.textContent = "Check Text";
      else btn.textContent = "Check Text";
    }
  }

  function renderScoreRing(report, paras) {
    $("score-empty").hidden = true;
    $("score-result").hidden = false;

    const key = clsKey(report.result);
    const score = report.model_risk_score;
    const arc = $("ring-arc");
    const circ = 264;
    arc.setAttribute("class", `ring-fg ${key}`);

    if (typeof score === "number" && Number.isFinite(score)) {
      const pct = Math.round(score * 100);
      $("ring-pct").textContent = `${pct}%`;
      arc.style.strokeDashoffset = String(circ * (1 - Math.max(0.04, Math.min(1, score))));
    } else {
      $("ring-pct").textContent = "—";
      arc.style.strokeDashoffset = String(circ);
    }

    $("verdict-label").textContent = friendlyVerdict(report.result);
    const s = (paras && paras.summary) || {};
    const total = (paras && paras.paragraph_count) || 0;
    if (s.mixed_signal) {
      $("verdict-desc").textContent = `${s.ai_like_paragraphs} of ${total} passages show AI patterns · ${s.human_like_paragraphs} read human.`;
    } else if (s.ai_like_paragraphs > 0) {
      $("verdict-desc").textContent = `${s.ai_like_paragraphs} of ${total} ${total === 1 ? "passage shows" : "passages show"} strong AI patterns.`;
    } else if (s.human_like_paragraphs > 0) {
      $("verdict-desc").textContent = `${s.human_like_paragraphs} of ${total} ${total === 1 ? "passage reads" : "passages read"} like natural human writing.`;
    } else {
      $("verdict-desc").textContent = "Add a little more text for a higher-confidence signal.";
    }

    const diag = report.v50_diagnostics || {};
    const warns = [diag.language_warning, diag.short_text_warning].filter(Boolean);
    const excl = (s && s.excluded_sections) || {};
    const exclParts = [];
    if (excl.cover_metadata) exclParts.push(`${excl.cover_metadata} cover/student header`);
    if (excl.reference) exclParts.push(`${excl.reference} reference`);
    if (excl.table_or_number) exclParts.push(`${excl.table_or_number} table/page`);
    if (exclParts.length) {
      warns.push(`Auto-excluded from AI score: ${exclParts.join(", ")}.`);
    }
    const notice = $("verdict-notice");
    if (warns.length) {
      notice.hidden = false;
      notice.textContent = warns.join(" ");
    } else {
      notice.hidden = true;
    }

    // GPTZero-style 3-way AI / Mixed / Human composition bar & profile metrics
    const aiPct = typeof s.ai_percent === "number" ? s.ai_percent : 0;
    const mixPct = typeof s.mixed_percent === "number" ? s.mixed_percent : 0;
    const humPct = typeof s.human_percent === "number" ? s.human_percent : Math.max(0, 100 - aiPct - mixPct);
    $("bar-ai").style.width = `${aiPct}%`;
    $("bar-mixed").style.width = `${mixPct}%`;
    $("bar-human").style.width = `${humPct}%`;
    $("pct-ai").textContent = `${aiPct}%`;
    $("pct-mixed").textContent = `${mixPct}%`;
    $("pct-human").textContent = `${humPct}%`;
    $("metric-pred").textContent = s.predictability || "—";
    $("metric-burst").textContent = s.burstiness || "—";
  }

  function renderInspectCanvas(pa, fullText) {
    const canvas = $("inspect-canvas");
    const paras = pa.paragraphs || [];
    if (!paras.length) {
      canvas.innerHTML = '<p class="empty-note">No passages found.</p>';
      return;
    }
    const flatSents = [];
    canvas.innerHTML = paras
      .map((p) => {
        const sents = p.sentences || [];
        if (!sents.length) {
          const raw = fullText.slice(p.start_utf16, p.end_utf16);
          return `<div class="hl-para-wrap">${esc(raw)}</div>`;
        }
        const inner = sents
          .map((s) => {
            const sidx = flatSents.length;
            flatSents.push(s);
            const tip = s.tier === "neutral"
              ? `${s.reason || "Excluded metadata / reference"}`
              : `${s.ai_percent}% AI likelihood — click to inspect or rewrite`;
            return `<span class="hl-sent ${esc(s.tier)}" data-sidx="${sidx}" title="${esc(tip)}">${underlineFormulaic(s.text, s.formulaic_hits)}</span>`;
          })
          .join(" ");
        return `<div class="hl-para-wrap">${inner}</div>`;
      })
      .join("");

    state._flatSents = flatSents;
    canvas.querySelectorAll(".hl-sent").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        const s = flatSents[Number(el.dataset.sidx)];
        if (s) openSentencePopover(s, el);
      });
    });
  }

  function renderPassagesRail(pa) {
    const top = pa.top_ai_sentences || [];
    const list = $("passages-list");
    $("passages-count").textContent = String(top.length);
    if ($("btn-fix-all-flagged")) {
      $("btn-fix-all-flagged").hidden = top.length === 0;
    }
    if (!top.length) {
      list.innerHTML = '<p class="empty-note">No strongly AI-like sentences flagged. Click any sentence on the left to inspect or polish it.</p>';
      return;
    }
    list.innerHTML = top
      .map((s, idx) => {
        const tagCls = s.tier === "high" ? "ai" : "uncertain";
        const label = s.tier === "high" ? `${s.ai_percent}% AI` : `${s.ai_percent}% Mixed`;
        return `
          <div class="passage-card" data-jump-start="${s.start_utf16}">
            <div class="passage-top">
              <span class="passage-num">Sentence #${idx + 1}</span>
              <span class="status-tag ${tagCls}">${esc(label)}</span>
            </div>
            <p class="passage-text">${esc(s.text)}</p>
          </div>`;
      })
      .join("");

    list.querySelectorAll("[data-jump-start]").forEach((card) => {
      card.addEventListener("click", () => {
        const startU16 = Number(card.dataset.jumpStart);
        setCanvasMode("inspect");
        const flat = state._flatSents || [];
        const sidx = flat.findIndex((x) => x.start_utf16 === startU16);
        const target = $("inspect-canvas").querySelector(`[data-sidx="${sidx}"]`);
        if (target && flat[sidx]) {
          target.scrollIntoView({ behavior: "smooth", block: "center" });
          setTimeout(() => openSentencePopover(flat[sidx], target), 180);
        }
      });
    });
  }

  function openSentencePopover(sent, anchorEl) {
    document.querySelectorAll(".hl-sent.selected").forEach((el) => el.classList.remove("selected"));
    anchorEl.classList.add("selected");

    state.activeSentence = sent;
    state.popSeed = 1;
    state.popRewrite = null;

    const tagCls = sent.tier === "high" ? "ai" : sent.tier === "medium" ? "uncertain" : sent.tier === "neutral" ? "" : "human";
    const label = sent.tier === "high"
      ? `${sent.ai_percent}% Likely AI`
      : sent.tier === "medium"
        ? `${sent.ai_percent}% Mixed`
        : sent.tier === "neutral"
          ? "Excluded Metadata"
          : `${sent.ai_percent}% Likely Human`;
    $("pop-tag").className = `status-tag ${tagCls}`;
    $("pop-tag").textContent = label;
    $("pop-meta").textContent = `Passage ${sent.paragraph_index || 1} · ${sent.words} units`;
    $("pop-reason").textContent = sent.reason || "Click below to rewrite this sentence into more natural human phrasing.";

    $("pop-preview-area").hidden = true;
    $("pop-rewrite-btn").hidden = false;
    $("pop-rewrite-btn").disabled = false;
    $("pop-rewrite-btn").textContent = "Rewrite this sentence";
    $("pop-retry-btn").hidden = true;
    $("pop-accept-btn").hidden = true;

    const pop = $("inline-popover");
    pop.hidden = false;

    const flat = state._flatSents || [];
    const curIdx = flat.findIndex((x) => x.start_utf16 === sent.start_utf16);
    if ($("pop-prev-btn")) $("pop-prev-btn").disabled = curIdx <= 0;
    if ($("pop-next-btn")) $("pop-next-btn").disabled = curIdx < 0 || curIdx >= flat.length - 1;

    const rect = anchorEl.getBoundingClientRect();
    const popW = Math.min(440, window.innerWidth - 32);
    const left = Math.min(window.innerWidth - popW - 16, Math.max(16, rect.left + 12));
    let top = rect.bottom + 10;
    if (top + 260 > window.innerHeight) {
      top = Math.max(76, rect.top - 240);
    }
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
  }

  function stepSentencePopover(delta) {
    const s = state.activeSentence;
    const flat = state._flatSents || [];
    if (!s || !flat.length) return;
    const curIdx = flat.findIndex((x) => x.start_utf16 === s.start_utf16);
    const nextIdx = curIdx + delta;
    if (nextIdx < 0 || nextIdx >= flat.length) return;
    const target = $("inspect-canvas").querySelector(`[data-sidx="${nextIdx}"]`);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => openSentencePopover(flat[nextIdx], target), 140);
    }
  }

  async function runInlineRewrite() {
    const s = state.activeSentence;
    if (!s) return;
    const fullText = $("editor-text").value;
    const snippet = fullText.slice(s.start_utf16, s.end_utf16);
    const locked = $("hum-locked").value.split(",").map((x) => x.trim()).filter(Boolean);

    const btn = $("pop-rewrite-btn");
    btn.disabled = true;
    btn.textContent = "Rewriting…";
    try {
      const res = await api("/api/humanize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: snippet,
          mode: state.humMode,
          imperfections: state.humImp,
          locked_terms: locked,
          use_llm: state.humEngine === "llm",
          use_cloud: state.humEngine === "cloud",
          seed: state.popSeed,
          rescan: false,
        }),
      });
      state.popRewrite = res.humanized;
      const diffHtml = (res.diff || [])
        .map((d) => {
          if (d.op === "equal") return esc(d.after);
          let out = "";
          if (d.before) out += `<del class="diff-del">${esc(d.before)}</del>`;
          if (d.after) out += `<ins class="diff-ins">${esc(d.after)}</ins>`;
          return out;
        })
        .join("");
      $("pop-diff").innerHTML = diffHtml || esc(res.humanized);
      $("pop-preview-area").hidden = false;
      btn.hidden = true;
      $("pop-retry-btn").hidden = false;
      $("pop-accept-btn").hidden = false;
      const pop = $("inline-popover");
      const curTop = parseFloat(pop.style.top) || 80;
      const maxTop = Math.max(76, window.innerHeight - pop.offsetHeight - 16);
      if (curTop > maxTop) pop.style.top = `${maxTop}px`;
    } catch (err) {
      showToast(err.message);
      btn.disabled = false;
      btn.textContent = "Rewrite this sentence";
    }
  }

  function acceptInlineRewrite() {
    const s = state.activeSentence;
    if (!s || !state.popRewrite) return;
    const prevText = $("editor-text").value;
    $("editor-text").value = prevText.slice(0, s.start_utf16) + state.popRewrite + prevText.slice(s.end_utf16);
    updateCounts();
    closeInlinePopover();
    showToast("Replaced sentence · Re-checking…", "Undo", () => {
      $("editor-text").value = prevText;
      updateCounts();
      runCheck();
    });
    runCheck();
  }

  async function fixAllFlagged() {
    const pa = state.lastParagraphs;
    const flagged = (pa && pa.top_ai_sentences) || [];
    if (!flagged.length) return showToast("No flagged sentences to fix");
    const btn = $("btn-fix-all-flagged");
    btn.disabled = true;
    const prevText = $("editor-text").value;
    const locked = $("hum-locked").value.split(",").map((x) => x.trim()).filter(Boolean);
    showToast(`Rewriting ${flagged.length} flagged sentence(s)…`);
    try {
      // Rewrite in descending offset order so earlier UTF-16 offsets stay valid
      const ordered = [...flagged].sort((a, b) => b.start_utf16 - a.start_utf16);
      let updated = prevText;
      for (const s of ordered) {
        const snippet = updated.slice(s.start_utf16, s.end_utf16);
        if (!snippet.trim()) continue;
        const res = await api("/api/humanize", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text: snippet,
            mode: state.humMode,
            imperfections: state.humImp,
            locked_terms: locked,
            use_llm: state.humEngine === "llm",
            use_cloud: state.humEngine === "cloud",
            seed: 1,
            rescan: false,
          }),
        });
        if (res.humanized) {
          updated = updated.slice(0, s.start_utf16) + res.humanized + updated.slice(s.end_utf16);
        }
      }
      $("editor-text").value = updated;
      updateCounts();
      showToast(`Rewrote ${ordered.length} flagged sentences`, "Undo", () => {
        $("editor-text").value = prevText;
        updateCounts();
        runCheck();
      });
      runCheck();
    } catch (err) {
      showToast(err.message);
    } finally {
      btn.disabled = false;
    }
  }

  async function importFileObject(file) {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const data = await api("/api/extract", { method: "POST", body: fd });
      $("doc-title").value = file.name;
      $("editor-text").value = data.text || "";
      setCanvasMode("edit");
      updateCounts();
      switchTab("check");
      showToast(`Imported ${file.name}`);
    } catch (err) {
      showToast(err.message);
    }
  }

  /* ============================================================
     COMMAND PALETTE (⌘K) & FLOATING SELECTION BAR
     ============================================================ */
  let cmdActiveIdx = 0;
  let cmdFiltered = [];

  function buildCommands() {
    const cmds = [
      { title: "Check Document", sub: "Run AI detection & highlight sentences", kbd: "⌘↵", run: () => { switchTab("check"); runCheck(); } },
      { title: "Rewrite All in Studio", sub: "Open Rewrite Studio and humanize full text", kbd: "⌘J", run: () => $("btn-check-to-rewrite").click() },
      { title: "Fix All Flagged Sentences", sub: "Rewrite only high-AI sentences in place", run: () => fixAllFlagged() },
      { title: "Save Draft", sub: "Store current document locally", kbd: "⌘S", run: () => saveDraft() },
      { title: "Open Drafts & History", sub: "View saved drafts and recent checks", run: () => openDrawer() },
      { title: "Open Settings & API Keys", sub: "Configure detection model, Local MLX, or Cloud API", run: () => { openModal("modal-settings"); loadLlmConfig(false); loadCloudConfig(); } },
      { title: "Open Similarity & Batch Tools", sub: "Compare against a reference or scan multiple files", run: () => openModal("modal-tools") },
      { title: "Export Highlighted Report", sub: "Open printable GPTZero-style report", run: () => openPrintableReport() },
      { title: "Toggle Light / Dark Mode", sub: "Switch interface appearance", kbd: "⌘⇧D", run: () => toggleTheme() },
      { title: "Load Sample: Mixed English", sub: "AI paragraph + Human paragraph", run: () => document.querySelector('[data-sample="mixed"]').click() },
      { title: "Load Sample: 中文 / 廣東話", sub: "Traditional Chinese AI + Cantonese human", run: () => document.querySelector('[data-sample="zh"]').click() },
      { title: "Keyboard Shortcuts", sub: "View all keyboard shortcuts", kbd: "?", run: () => openModal("modal-shortcuts") },
    ];
    for (const eng of state.engines) {
      cmds.push({
        title: `Switch Model: ${shortEngineName(eng)}`,
        sub: eng.description || eng.name || "",
        run: () => {
          $("engine-select").value = eng.id;
          syncModes();
          syncEngineQuickUI();
          showToast(`Switched detector to ${shortEngineName(eng)}`);
        },
      });
    }
    return cmds;
  }

  function renderCommandList(query = "") {
    const q = query.trim().toLowerCase();
    const all = buildCommands();
    cmdFiltered = q
      ? all.filter((c) => c.title.toLowerCase().includes(q) || (c.sub || "").toLowerCase().includes(q))
      : all;
    cmdActiveIdx = 0;
    const list = $("cmd-list");
    if (!cmdFiltered.length) {
      list.innerHTML = '<div style="padding:18px;text-align:center;color:var(--ink-2)">No matching commands</div>';
      return;
    }
    list.innerHTML = cmdFiltered
      .map(
        (c, i) => `
        <button class="cmd-item${i === 0 ? " active" : ""}" data-cmd-idx="${i}" type="button" role="option">
          <div class="cmd-item-left">
            <span class="cmd-item-title">${esc(c.title)}</span>
            <span class="cmd-item-sub">${esc(c.sub || "")}</span>
          </div>
          ${c.kbd ? `<kbd class="kbd-hint">${esc(c.kbd)}</kbd>` : ""}
        </button>`
      )
      .join("");
    list.querySelectorAll("[data-cmd-idx]").forEach((btn) => {
      btn.addEventListener("click", () => executeCommand(Number(btn.dataset.cmdIdx)));
    });
  }

  function executeCommand(idx) {
    const item = cmdFiltered[idx];
    closeCommandPalette();
    if (item && typeof item.run === "function") item.run();
  }

  function openCommandPalette() {
    closeMenus();
    closeInlinePopover();
    closeAllModals();
    closeDrawer();
    hideSelectionBar();
    $("cmd-backdrop").hidden = false;
    $("cmd-palette").hidden = false;
    $("cmd-input").value = "";
    renderCommandList("");
    setTimeout(() => $("cmd-input").focus(), 20);
  }

  function showSelectionBarAt(x, y, text) {
    const bar = $("selection-bar");
    if (!bar || !text || text.trim().length < 2) return hideSelectionBar();
    state._selectedText = text.trim();
    bar.hidden = false;
    const w = bar.offsetWidth || 300;
    const left = Math.min(window.innerWidth - w - 16, Math.max(16, x - w / 2));
    const top = Math.max(72, y - 52);
    bar.style.left = `${left}px`;
    bar.style.top = `${top}px`;
  }

  function openPrintableReport() {
    closeMenus();
    if (!state.lastReport || !state.lastParagraphs) return showToast("Run a check first");
    const r = state.lastReport;
    const pa = state.lastParagraphs;
    const s = pa.summary || {};
    const title = $("doc-title").value.trim() || "Untitled Document";
    const pct = typeof r.model_risk_score === "number" ? `${Math.round(r.model_risk_score * 100)}%` : "—";
    const parasHtml = (pa.paragraphs || [])
      .map((p) => {
        const inner = (p.sentences || [])
          .map((x) => {
            const bg = x.tier === "high" ? "#fee2e2" : x.tier === "medium" ? "#fef3c7" : "#dcfce7";
            return `<span style="background:${bg};padding:2px 4px;border-radius:4px;" title="${x.ai_percent}% AI">${esc(x.text)}</span>`;
          })
          .join(" ");
        return `<p style="margin:0 0 16px;line-height:1.9;font-size:16px">${inner}</p>`;
      })
      .join("");
    const topRows = (pa.top_ai_sentences || [])
      .map((x) => `<tr><td style="padding:8px;border-bottom:1px solid #e5e7eb;font-weight:700;color:#b91c1c;white-space:nowrap">${x.ai_percent}% AI</td><td style="padding:8px;border-bottom:1px solid #e5e7eb">${esc(x.text)}</td><td style="padding:8px;border-bottom:1px solid #e5e7eb;color:#6e6e73">${esc(x.reason)}</td></tr>`)
      .join("");
    const html = `<!doctype html><html><head><meta charset="utf-8"><title>TextTrace Report — ${esc(title)}</title>
      <style>body{font-family:-apple-system,BlinkMacSystemFont,Inter,PingFang HK,sans-serif;max-width:840px;margin:40px auto;padding:0 24px;color:#1d1d1f}
      .bar{display:flex;height:12px;border-radius:99px;overflow:hidden;background:#eee;margin:12px 0}.ai{background:#c62828}.mx{background:#b45309}.hu{background:#15803d}
      .card{border:1px solid #e5e5e7;border-radius:14px;padding:20px 24px;margin-bottom:20px}
      @media print{.no-print{display:none}}</style></head><body>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:20px">
        <div><h1 style="margin:0;font-size:24px">${esc(title)}</h1><div style="color:#6e6e73;margin-top:4px">TextTrace Local AI Analysis Report · ${esc(r.model_version || "")}</div></div>
        <button class="no-print" onclick="window.print()" style="padding:10px 18px;border-radius:99px;border:0;background:#0071e3;color:#fff;font-weight:600;cursor:pointer">Print / Save PDF</button>
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:baseline">
          <div style="font-size:22px;font-weight:700">${esc(friendlyVerdict(r.result))} (${pct})</div>
          <div style="color:#6e6e73">Predictability: <strong>${esc(s.predictability || "—")}</strong> · Burstiness: <strong>${esc(s.burstiness || "—")}</strong></div>
        </div>
        <div class="bar"><div class="ai" style="width:${s.ai_percent || 0}%"></div><div class="mx" style="width:${s.mixed_percent || 0}%"></div><div class="hu" style="width:${s.human_percent || 0}%"></div></div>
        <div style="display:flex;gap:24px;font-size:14px"><span>AI-generated: <strong>${s.ai_percent || 0}%</strong></span><span>Mixed: <strong>${s.mixed_percent || 0}%</strong></span><span>Human-written: <strong>${s.human_percent || 0}%</strong></span></div>
      </div>
      <div class="card"><h2 style="margin:0 0 14px;font-size:18px">Highlighted Document</h2>${parasHtml}</div>
      ${topRows ? `<div class="card"><h2 style="margin:0 0 12px;font-size:18px">Top AI-Like Sentences</h2><table style="width:100%;border-collapse:collapse;font-size:14px">${topRows}</table></div>` : ""}
      <p style="font-size:13px;color:#6e6e73">Assistive local estimate only — never use as sole proof of authorship.</p>
      </body></html>`;
    const win = window.open("", "_blank");
    if (win) {
      win.document.open();
      win.document.write(html);
      win.document.close();
    } else {
      showToast("Allow popups to open printable report");
    }
  }

  function renderBreakdownModal(report) {
    const diag = report.v50_diagnostics || {};
    const ch = diag.channels || {};
    const labels = [
      ["word_lr", "Word Choice Patterns"],
      ["char_lr", "Character & Phrasing Patterns"],
      ["hard_lr", "High-Precision Classifier"],
      ["style_hgb", "Sentence Rhythm & Style"],
      ["v10_modernbert", "V10 ModernBERT Neural (149M)"],
      ["binoculars_dual_mlx", "V11 Binoculars Dual-Model (Base / Instruct)"],
      ["mlx_curvature", "MLX Perplexity & Curvature (V9 Deep)"],
      ["cjk_char_lr", "Chinese Phrasing Model"],
      ["cjk_style_hgb", "Chinese Sentence Rhythm"],
      ["cjk_cliche_cue", "Formulaic Chinese Phrases"],
    ].filter(([k]) => typeof ch[k] === "number");

    $("modal-channels").innerHTML = labels.length
      ? labels
          .map(([k, name]) => {
            const pct = Math.round(ch[k] * 100);
            return `
              <div class="sig-row">
                <div class="sig-top"><span>${esc(name)}</span><strong>${pct}%</strong></div>
                <div class="sig-track"><div class="sig-fill" style="width:${pct}%"></div></div>
              </div>`;
          })
          .join("")
      : '<p class="empty-note">Detailed channel scores are not available for this engine.</p>';

    const meta = [
      `Model: ${report.model_version || report.model_name || "Local"}`,
      diag.binoculars_score != null ? `Binoculars Ratio: ${diag.binoculars_score}` : null,
      diag.perplexity != null ? `Neural Perplexity (PPL): ${diag.perplexity}` : null,
      diag.curvature_z != null ? `Curvature Z-Score: ${diag.curvature_z}` : null,
      report.latency_ms != null ? `Check time: ${report.latency_ms} ms` : null,
      report.words != null ? `Analyzed tokens: ${report.words}` : null,
    ].filter(Boolean);
    $("modal-meta-info").innerHTML = meta.map((line) => `<div>${esc(line)}</div>`).join("");
  }

  /* ============================================================
     REWRITE STUDIO
     ============================================================ */
  function setHumView(mode) {
    const isDiff = mode === "diff";
    const isInter = mode === "interactive";
    $("hum-view-clean").classList.toggle("active", !isDiff && !isInter);
    if ($("hum-view-interactive")) $("hum-view-interactive").classList.toggle("active", isInter);
    $("hum-view-diff").classList.toggle("active", isDiff);
    $("hum-output").hidden = isDiff || isInter;
    if ($("hum-interactive-view")) $("hum-interactive-view").hidden = !isInter;
    $("hum-diff-view").hidden = !isDiff;
  }

  function renderInteractiveRewrite(text) {
    const el = $("hum-interactive-view");
    if (!el) return;
    // Split into clickable sentences (English & Chinese) while preserving paragraphs
    const sents = [];
    const paras = String(text || "").split(/(\r?\n[ \t]*\r?\n+)/);
    const html = paras
      .map((chunk) => {
        if (!chunk.trim()) return chunk;
        const parts = chunk.match(/[^.!?。！？]+[.!?。！？]*["”’」』)]*\s*/g) || [chunk];
        return parts
          .map((raw) => {
            const trimmed = raw.trim();
            if (!trimmed) return raw;
            const idx = sents.length;
            sents.push(trimmed);
            return `<span class="qb-sent" data-qidx="${idx}" title="Click to rephrase this sentence (QuillBot-style)">${esc(trimmed)}</span> `;
          })
          .join("");
      })
      .join("");
    el.innerHTML = html || '<p class="empty-note">Run a rewrite first to click and rephrase individual sentences.</p>';
    state._qbSents = sents;
    el.querySelectorAll(".qb-sent").forEach((sp) => {
      sp.addEventListener("click", async (e) => {
        e.stopPropagation();
        const idx = Number(sp.dataset.qidx);
        const origSent = state._qbSents[idx];
        if (!origSent) return;
        el.querySelectorAll(".qb-sent.active").forEach((x) => x.classList.remove("active"));
        sp.classList.add("active");
        const locked = $("hum-locked").value.split(",").map((x) => x.trim()).filter(Boolean);
        showToast("Generating alternative phrasing…");
        try {
          state._qbSeed = (state._qbSeed || 1) + 1;
          const res = await api("/api/humanize", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              text: origSent,
              mode: state.humMode,
              imperfections: state.humImp,
              locked_terms: locked,
              use_llm: state.humEngine === "llm",
              use_cloud: state.humEngine === "cloud",
              seed: state._qbSeed,
              rescan: false,
            }),
          });
          const alt = (res.humanized || "").trim();
          if (alt && alt !== origSent) {
            const prevFull = $("hum-output").value;
            const updatedFull = prevFull.replace(origSent, alt);
            $("hum-output").value = updatedFull;
            renderInteractiveRewrite(updatedFull);
            showToast("Rephrased sentence", "Undo", () => {
              $("hum-output").value = prevFull;
              renderInteractiveRewrite(prevFull);
            });
          } else {
            showToast("Same phrasing returned — click again for another variation");
          }
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  }

  async function runHumanize() {
    const text = $("hum-input").value;
    if (!text.trim()) return showToast("Paste text in Original first");
    const locked = $("hum-locked").value.split(",").map((s) => s.trim()).filter(Boolean);
    const btn = $("btn-run-humanize");
    btn.disabled = true;
    btn.textContent = "Rewriting…";

    try {
      const res = await api("/api/humanize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          mode: state.humMode,
          imperfections: state.humImp,
          locked_terms: locked,
          seed: state.humSeed,
          use_llm: state.humEngine === "llm",
          use_cloud: state.humEngine === "cloud",
          auto_loop: Boolean($("hum-autoloop") && $("hum-autoloop").checked),
          max_rounds: 3,
          instructions: $("hum-instructions").value.trim(),
          rescan: true,
          engine: $("engine-select").value || state.defaultEngine || "v7_multiview",
          detect_mode: $("mode-select").value || "strict",
        }),
      });
      $("hum-output").value = res.humanized || "";
      $("btn-hum-variation").disabled = false;
      $("btn-hum-copy").disabled = false;
      $("btn-hum-apply").disabled = false;
      if ($("hum-view-interactive")) $("hum-view-interactive").disabled = false;
      $("hum-view-diff").disabled = false;
      renderInteractiveRewrite(res.humanized || "");

      const diffHtml = (res.diff || [])
        .map((d) => {
          if (d.op === "equal") return esc(d.after);
          let out = "";
          if (d.before) out += `<del class="diff-del">${esc(d.before)}</del>`;
          if (d.after) out += `<ins class="diff-ins">${esc(d.after)}</ins>`;
          return out;
        })
        .join("");
      $("hum-diff-view").innerHTML = diffHtml || esc(res.humanized);

      const rs = res.rescan;
      if (rs) {
        const bPct = typeof rs.before_score === "number" ? ` · ${Math.round(rs.before_score * 100)}%` : "";
        const aPct = typeof rs.after_score === "number" ? ` · ${Math.round(rs.after_score * 100)}%` : "";
        $("hum-before-pill").className = `status-tag ${clsKey(rs.before_result)}`;
        $("hum-before-pill").textContent = `${friendlyTag(rs.before_result)}${bPct}`;
        $("hum-after-pill").className = `status-tag ${clsKey(rs.after_result)}`;
        $("hum-after-pill").textContent = `${friendlyTag(rs.after_result)}${aPct}`;
      }

      const bar = $("hum-summary-bar");
      if (res.changes_summary && res.changes_summary.length) {
        bar.hidden = false;
        bar.innerHTML = res.changes_summary.map((c) => `<span class="summary-chip">${esc(c)}</span>`).join("");
      } else {
        bar.hidden = true;
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Rewrite & Re-check";
    }
  }

  /* ============================================================
     DRAFTS, HISTORY, TOOLS & SETTINGS
     ============================================================ */
  async function loadDrafts() {
    try {
      const data = await api("/api/drafts");
      const list = $("drafts-list");
      const drafts = data.drafts || [];
      if (!drafts.length) {
        list.innerHTML = '<p class="empty-note">No saved drafts yet.</p>';
        return;
      }
      list.innerHTML = drafts
        .map(
          (d) => `
          <div class="list-card">
            <div class="list-card-main" data-open-draft="${esc(d.draft_id)}">
              <div class="list-card-title">${esc(d.title || "Untitled")}</div>
            </div>
            <button class="btn-subtle" data-del-draft="${esc(d.draft_id)}" type="button">Delete</button>
          </div>`
        )
        .join("");
      list.querySelectorAll("[data-open-draft]").forEach((el) => {
        el.addEventListener("click", async () => {
          const full = await api(`/api/drafts/${encodeURIComponent(el.dataset.openDraft)}`);
          state.currentDraftId = full.draft_id;
          $("doc-title").value = full.title || "Untitled Document";
          $("editor-text").value = full.text || "";
          setCanvasMode("edit");
          updateCounts();
          closeDrawer();
          switchTab("check");
          showToast(`Opened "${full.title || "Untitled"}"`);
        });
      });
      list.querySelectorAll("[data-del-draft]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await api(`/api/drafts/${encodeURIComponent(btn.dataset.delDraft)}`, { method: "DELETE" });
          loadDrafts();
          showToast("Draft deleted");
        });
      });
    } catch (_) {}
  }

  async function saveDraft() {
    const title = $("doc-title").value.trim() || "Untitled Document";
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Nothing to save");
    try {
      const saved = await api("/api/drafts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ draft_id: state.currentDraftId, title, text }),
      });
      state.currentDraftId = saved.draft_id;
      showToast("Draft saved");
    } catch (err) {
      showToast(err.message);
    }
  }

  async function loadHistory() {
    try {
      const data = await api("/api/reports");
      const items = data.reports || [];
      $("history-count").textContent = String(items.length);
      const list = $("history-list");
      if (!items.length) {
        list.innerHTML = '<p class="empty-note">No checks yet in this session.</p>';
        return;
      }
      list.innerHTML = items
        .map(
          (r) => `
          <div class="list-card">
            <div class="list-card-main">
              <div class="list-card-title">${esc(r.document || r.document_name || "Document")}</div>
              <div class="list-card-sub">${r.words ?? 0} tokens</div>
            </div>
            <span class="status-tag ${clsKey(r.result)}">${esc(friendlyTag(r.result))}</span>
          </div>`
        )
        .join("");
    } catch (_) {}
  }

  async function loadCloudConfig() {
    try {
      const data = await api("/api/llm/cloud");
      state._cloudPresets = data.presets || {};
      $("cloud-provider").value = data.provider || "openai";
      $("cloud-model").value = data.model || "";
      $("cloud-status-detail").textContent = data.ready
        ? `Ready: ${data.provider} (${data.model}) · Key saved in memory`
        : "Not configured (stays 100% local until you add a key)";
    } catch (_) {}
  }

  async function saveCloudConfig(clear = false) {
    try {
      const body = clear
        ? { provider: $("cloud-provider").value, api_key: "", model: "" }
        : {
            provider: $("cloud-provider").value,
            model: $("cloud-model").value.trim(),
            ...($("cloud-key").value.trim() ? { api_key: $("cloud-key").value.trim() } : {}),
          };
      const res = await api("/api/llm/cloud", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      $("cloud-key").value = "";
      showToast(clear ? "Cleared Cloud API key" : `Saved ${res.provider} (${res.model})`);
      loadCloudConfig();
    } catch (err) {
      showToast(err.message);
    }
  }

  async function loadLlmConfig(probe = false) {
    try {
      const data = await api(`/api/llm/config${probe ? "?probe=1" : ""}`);
      $("llm-url").value = data.base_url || "";
      $("llm-model").value = data.model || "";
      let html = `<strong>Active:</strong> ${esc(data.provider)} (${data.ready ? "Ready" : "Rules / CPU active"})`;
      if (data.detected) {
        html += `<br/>Detected ${esc(data.detected.label)} at <code>${esc(data.detected.base_url)}</code>`;
        if (!$("llm-url").value) {
          $("llm-url").value = data.detected.base_url;
          $("llm-model").value = data.detected.default_model;
        }
      } else if (probe) {
        html += "<br/>No running Ollama or LM Studio detected on this Mac.";
      }
      $("llm-status-detail").innerHTML = html;
    } catch (_) {}
  }

  async function saveLlmConfig(clear = false) {
    try {
      const body = clear
        ? { base_url: "", model: "" }
        : { base_url: $("llm-url").value.trim(), model: $("llm-model").value.trim() };
      await api("/api/llm/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      showToast(clear ? "Reset local LLM" : "Saved local LLM");
      loadLlmConfig(false);
    } catch (err) {
      showToast(err.message);
    }
  }

  async function runSimilarity() {
    const doc = $("editor-text").value;
    const ref = $("sim-ref-text").value;
    const refId = $("sim-ref-id").value.trim() || "Reference-1";
    if (!doc.trim() || !ref.trim()) return showToast("Provide both document and reference text");
    try {
      const data = await api("/api/similarity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document: doc, reference: ref, reference_id: refId, minimum_words: 8 }),
      });
      $("sim-results").innerHTML = !data.hit_count
        ? '<div class="status-banner">No exact overlapping passages (≥ 8 words) found.</div>'
        : `<div class="status-banner"><strong>${data.hit_count}</strong> overlapping passage(s) found.</div>`;
    } catch (err) {
      showToast(err.message);
    }
  }

  async function runBatch() {
    const files = $("batch-files").files;
    if (!files || !files.length) return showToast("Select files first");
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    fd.append("engine", $("engine-select").value || "v7_multiview");
    fd.append("mode", $("mode-select").value || "strict");
    try {
      const data = await api("/api/batch", { method: "POST", body: fd });
      state.lastBatchCsv = data.csv || "";
      $("btn-batch-csv").hidden = !state.lastBatchCsv;
      $("batch-results").innerHTML = (data.rows || [])
        .map(
          (r) => `
          <div class="list-card" style="margin-top:8px">
            <div class="list-card-title">${esc(r.filename)}</div>
            <span class="status-tag ${clsKey(r.classification)}">${esc(friendlyTag(r.classification) || r.status)}</span>
          </div>`
        )
        .join("");
    } catch (err) {
      showToast(err.message);
    }
  }

  /* ============================================================
     EVENTS
     ============================================================ */
  function bindEvents() {
    document.querySelectorAll(".mode-tab").forEach((b) =>
      b.addEventListener("click", () => switchTab(b.dataset.tab))
    );
    $("btn-theme").addEventListener("click", toggleTheme);

    // Drawer & Modals
    $("btn-open-drawer").addEventListener("click", openDrawer);
    $("btn-close-drawer").addEventListener("click", closeDrawer);
    $("drawer-backdrop").addEventListener("click", closeDrawer);

    $("btn-open-tools").addEventListener("click", () => openModal("modal-tools"));
    $("btn-open-settings").addEventListener("click", () => {
      openModal("modal-settings");
      loadLlmConfig(false);
      loadCloudConfig();
    });
    $("btn-open-breakdown").addEventListener("click", () => openModal("modal-breakdown"));
    $("btn-open-rewrite-opts").addEventListener("click", () => openModal("modal-rewrite-opts"));
    $("modal-backdrop").addEventListener("click", closeAllModals);
    document.querySelectorAll("[data-close-modal]").forEach((b) => b.addEventListener("click", closeAllModals));

    // Toast Undo / Action button
    if ($("toast-action")) {
      $("toast-action").addEventListener("click", () => {
        $("toast").hidden = true;
        if (typeof toastActionHandler === "function") {
          const fn = toastActionHandler;
          toastActionHandler = null;
          fn();
        }
      });
    }

    // Command Palette (⌘K)
    if ($("btn-open-cmd")) $("btn-open-cmd").addEventListener("click", openCommandPalette);
    if ($("cmd-backdrop")) $("cmd-backdrop").addEventListener("click", closeCommandPalette);
    if ($("cmd-input")) {
      $("cmd-input").addEventListener("input", (e) => renderCommandList(e.target.value));
      $("cmd-input").addEventListener("keydown", (e) => {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          if (!cmdFiltered.length) return;
          cmdActiveIdx = (cmdActiveIdx + 1) % cmdFiltered.length;
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          if (!cmdFiltered.length) return;
          cmdActiveIdx = (cmdActiveIdx - 1 + cmdFiltered.length) % cmdFiltered.length;
        } else if (e.key === "Enter") {
          e.preventDefault();
          executeCommand(cmdActiveIdx);
          return;
        } else {
          return;
        }
        $("cmd-list").querySelectorAll(".cmd-item").forEach((el, idx) => {
          el.classList.toggle("active", idx === cmdActiveIdx);
          if (idx === cmdActiveIdx) el.scrollIntoView({ block: "nearest" });
        });
      });
    }

    // Popover menus
    $("btn-samples-menu").addEventListener("click", (e) => {
      e.stopPropagation();
      const pop = $("samples-popover");
      const willOpen = pop.hidden;
      closeMenus();
      pop.hidden = !willOpen;
    });
    $("btn-export-menu").addEventListener("click", (e) => {
      e.stopPropagation();
      const pop = $("export-popover");
      const willOpen = pop.hidden;
      closeMenus();
      pop.hidden = !willOpen;
    });
    if ($("btn-engine-quick")) {
      $("btn-engine-quick").addEventListener("click", (e) => {
        e.stopPropagation();
        const pop = $("engine-popover");
        const willOpen = pop.hidden;
        closeMenus();
        pop.hidden = !willOpen;
      });
    }
    if ($("btn-hum-engine-quick")) {
      $("btn-hum-engine-quick").addEventListener("click", (e) => {
        e.stopPropagation();
        const pop = $("hum-engine-popover");
        const willOpen = pop.hidden;
        closeMenus();
        pop.hidden = !willOpen;
      });
    }
    document.querySelectorAll("[data-quick-heng]").forEach((btn) =>
      btn.addEventListener("click", () => {
        syncHumEngineUI(btn.dataset.quickHeng);
        closeMenus();
        showToast(`Rewrite engine: ${$("hum-engine-quick-label").textContent}`);
      })
    );

    document.addEventListener("click", (e) => {
      if (!e.target.closest(".popover-anchor")) closeMenus();
      if (!e.target.closest("#inline-popover") && !e.target.closest(".hl-sent") && !e.target.closest(".passage-card")) {
        closeInlinePopover();
      }
      if (!e.target.closest("#selection-bar") && !e.target.closest("#editor-text") && !e.target.closest("#inspect-canvas")) {
        hideSelectionBar();
      }
    });
    document.addEventListener("keydown", (e) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if ($("cmd-palette") && !$("cmd-palette").hidden) closeCommandPalette();
        else openCommandPalette();
        return;
      }
      if (mod && e.key.toLowerCase() === "s") {
        e.preventDefault();
        saveDraft();
        return;
      }
      if (mod && e.key.toLowerCase() === "j") {
        e.preventDefault();
        const isCheck = $("view-check").classList.contains("active");
        switchTab(isCheck ? "rewrite" : "check");
        return;
      }
      if (mod && e.shiftKey && e.key.toLowerCase() === "d") {
        e.preventDefault();
        toggleTheme();
        return;
      }
      if (e.key === "?" && !["INPUT", "TEXTAREA", "SELECT"].includes((document.activeElement && document.activeElement.tagName) || "")) {
        e.preventDefault();
        openModal("modal-shortcuts");
        return;
      }
      if (e.key === "Escape") {
        closeMenus();
        closeInlinePopover();
        closeCommandPalette();
        hideSelectionBar();
        closeDrawer();
        closeAllModals();
      }
    });

    // Empty-state quick actions
    if ($("btn-empty-paste")) {
      $("btn-empty-paste").addEventListener("click", async () => {
        try {
          const clip = await navigator.clipboard.readText();
          if (!clip.trim()) return showToast("Clipboard is empty");
          $("editor-text").value = clip;
          setCanvasMode("edit");
          updateCounts();
          runCheck();
        } catch (_) {
          $("editor-text").focus();
          showToast("Press ⌘V to paste into the editor");
        }
      });
    }
    if ($("btn-empty-sample")) {
      $("btn-empty-sample").addEventListener("click", () => {
        const btn = document.querySelector('[data-sample="mixed"]');
        if (btn) btn.click();
      });
    }

    // Floating Selection Quick-Action Bar
    $("editor-text").addEventListener("mouseup", (e) => {
      const el = $("editor-text");
      const sel = el.value.slice(el.selectionStart, el.selectionEnd).trim();
      if (sel.length >= 2) showSelectionBarAt(e.clientX, e.clientY, sel);
      else hideSelectionBar();
    });
    $("inspect-canvas").addEventListener("mouseup", (e) => {
      const sel = (window.getSelection && window.getSelection().toString() || "").trim();
      if (sel.length >= 2) showSelectionBarAt(e.clientX, e.clientY, sel);
      else hideSelectionBar();
    });
    if ($("sel-btn-check")) {
      $("sel-btn-check").addEventListener("click", async () => {
        const text = state._selectedText;
        hideSelectionBar();
        if (!text) return;
        showToast("Checking selection…");
        try {
          const engine = $("engine-select").value || state.defaultEngine || "v7_multiview";
          const mode = $("mode-select").value || "strict";
          const res = await api("/api/analyze", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, document_name: "Selection", engine, mode }),
          });
          const pct = typeof res.model_risk_score === "number" ? `${Math.round(res.model_risk_score * 100)}%` : "—";
          showToast(`Selection: ${friendlyVerdict(res.result)} (${pct})`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    if ($("sel-btn-rewrite")) {
      $("sel-btn-rewrite").addEventListener("click", () => {
        const text = state._selectedText;
        hideSelectionBar();
        if (!text) return;
        $("hum-input").value = text;
        state.humSeed = 1;
        switchTab("rewrite");
        runHumanize();
      });
    }
    if ($("sel-btn-lock")) {
      $("sel-btn-lock").addEventListener("click", () => {
        const term = state._selectedText;
        hideSelectionBar();
        if (!term) return;
        const cur = $("hum-locked").value.split(",").map((x) => x.trim()).filter(Boolean);
        if (!cur.includes(term)) cur.push(term);
        $("hum-locked").value = cur.join(", ");
        showToast(`Locked "${term.slice(0, 32)}" — won't be changed during rewrite`);
      });
    }

    // Drag & Drop File Overlay anywhere on window
    let dragDepth = 0;
    window.addEventListener("dragenter", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
        e.preventDefault();
        dragDepth += 1;
        $("drop-overlay").hidden = false;
      }
    });
    window.addEventListener("dragover", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
        e.preventDefault();
      }
    });
    window.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) $("drop-overlay").hidden = true;
    });
    window.addEventListener("drop", (e) => {
      e.preventDefault();
      dragDepth = 0;
      $("drop-overlay").hidden = true;
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) importFileObject(file);
    });

    // Samples
    document.querySelectorAll("[data-sample]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const s = SAMPLES[btn.dataset.sample];
        if (!s) return;
        $("doc-title").value = s.title;
        $("editor-text").value = s.text;
        closeMenus();
        setCanvasMode("edit");
        updateCounts();
        runCheck();
      })
    );

    // Editor & Canvas
    $("btn-mode-edit").addEventListener("click", () => setCanvasMode("edit"));
    $("btn-mode-inspect").addEventListener("click", () => setCanvasMode("inspect"));
    $("editor-text").addEventListener("input", () => {
      updateCounts();
      $("btn-mode-inspect").disabled = true;
    });
    $("editor-text").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        runCheck();
      }
    });
    $("btn-analyze").addEventListener("click", runCheck);
    $("btn-save-draft").addEventListener("click", saveDraft);
    $("btn-clear").addEventListener("click", () => {
      $("editor-text").value = "";
      state.currentDraftId = null;
      setCanvasMode("edit");
      $("btn-mode-inspect").disabled = true;
      updateCounts();
      $("score-empty").hidden = false;
      $("score-result").hidden = true;
      $("passages-count").textContent = "0";
      $("passages-list").innerHTML = '<p class="empty-note">Click any highlighted passage to inspect why it was flagged and rewrite it in place.</p>';
    });
    $("btn-check-to-rewrite").addEventListener("click", () => {
      if (!$("editor-text").value.trim()) return showToast("Add text first");
      $("hum-input").value = $("editor-text").value;
      state.humSeed = 1;
      switchTab("rewrite");
      runHumanize();
    });

    // Inline popover actions & Fix All Flagged
    $("pop-close").addEventListener("click", closeInlinePopover);
    if ($("pop-prev-btn")) $("pop-prev-btn").addEventListener("click", () => stepSentencePopover(-1));
    if ($("pop-next-btn")) $("pop-next-btn").addEventListener("click", () => stepSentencePopover(1));
    $("pop-rewrite-btn").addEventListener("click", runInlineRewrite);
    $("pop-retry-btn").addEventListener("click", () => {
      state.popSeed += 1;
      runInlineRewrite();
    });
    $("pop-accept-btn").addEventListener("click", acceptInlineRewrite);
    if ($("btn-fix-all-flagged")) $("btn-fix-all-flagged").addEventListener("click", fixAllFlagged);

    // File upload & export
    $("file-upload").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      await importFileObject(file);
      e.target.value = "";
    });

    $("btn-export-html-report").addEventListener("click", openPrintableReport);
    $("btn-export-json").addEventListener("click", () => {
      closeMenus();
      if (!state.lastReport) return;
      const blob = new Blob([JSON.stringify({ report: state.lastReport, paragraphs: state.lastParagraphs }, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `texttrace-${(state.lastReport.report_id || "report").slice(0, 8)}.json`;
      a.click();
    });
    $("btn-export-pdf").addEventListener("click", async () => {
      closeMenus();
      if (!state.lastReport) return;
      try {
        const res = await api("/api/report/pdf", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ report_id: state.lastReport.report_id, full: true }),
        });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(await res.blob());
        a.download = `texttrace-${(state.lastReport.report_id || "report").slice(0, 8)}.pdf`;
        a.click();
      } catch (err) {
        showToast(err.message);
      }
    });

    // Rewrite controls
    $("hum-mode-group").querySelectorAll(".pill-seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        state.humMode = b.dataset.hmode;
        $("hum-mode-group").querySelectorAll(".pill-seg-btn").forEach((x) => x.classList.toggle("active", x === b));
      })
    );
    $("hum-imp-group").querySelectorAll(".pill-seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        state.humImp = b.dataset.himp;
        $("hum-imp-group").querySelectorAll(".pill-seg-btn").forEach((x) => x.classList.toggle("active", x === b));
      })
    );
    $("hum-eng-group").querySelectorAll(".pill-seg-btn").forEach((b) =>
      b.addEventListener("click", () => syncHumEngineUI(b.dataset.heng))
    );
    $("btn-run-humanize").addEventListener("click", () => {
      state.humSeed = 1;
      runHumanize();
    });
    $("btn-hum-variation").addEventListener("click", () => {
      state.humSeed += 1;
      runHumanize();
    });
    $("hum-view-clean").addEventListener("click", () => setHumView("clean"));
    if ($("hum-view-interactive")) $("hum-view-interactive").addEventListener("click", () => setHumView("interactive"));
    $("hum-view-diff").addEventListener("click", () => setHumView("diff"));
    $("btn-hum-copy").addEventListener("click", async () => {
      const txt = $("hum-output").value;
      if (!txt) return;
      await navigator.clipboard.writeText(txt);
      showToast("Copied to clipboard");
    });
    $("btn-hum-apply").addEventListener("click", () => {
      const txt = $("hum-output").value;
      if (!txt) return;
      $("editor-text").value = txt;
      updateCounts();
      switchTab("check");
      runCheck();
    });

    // Tools modal tabs
    document.querySelectorAll("[data-tool-tab]").forEach((b) =>
      b.addEventListener("click", () => {
        const key = b.dataset.toolTab;
        document.querySelectorAll("[data-tool-tab]").forEach((x) => x.classList.toggle("active", x === b));
        $("tool-pane-sim").hidden = key !== "sim";
        $("tool-pane-batch").hidden = key !== "batch";
      })
    );
    $("btn-run-sim").addEventListener("click", runSimilarity);
    $("btn-run-batch").addEventListener("click", runBatch);
    $("btn-batch-csv").addEventListener("click", () => {
      if (!state.lastBatchCsv) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([state.lastBatchCsv], { type: "text/csv" }));
      a.download = "texttrace-batch.csv";
      a.click();
    });

    // Settings & History
    $("engine-select").addEventListener("change", () => {
      syncModes();
      syncEngineQuickUI();
    });
    $("cloud-provider").addEventListener("change", () => {
      const p = state._cloudPresets && state._cloudPresets[$("cloud-provider").value];
      if (p) $("cloud-model").value = p.model;
    });
    $("btn-save-cloud").addEventListener("click", () => saveCloudConfig(false));
    $("btn-clear-cloud").addEventListener("click", () => saveCloudConfig(true));
    $("btn-probe-llm").addEventListener("click", () => loadLlmConfig(true));
    $("btn-save-llm").addEventListener("click", () => saveLlmConfig(false));
    $("btn-clear-llm").addEventListener("click", () => saveLlmConfig(true));
    $("btn-clear-history").addEventListener("click", async () => {
      await api("/api/reports/clear", { method: "POST" });
      loadHistory();
      showToast("History cleared");
    });
  }

  initTheme();
  bindEvents();
  updateCounts();
  loadEngines();
  loadHistory();
})();
