/* TextTrace v0.4 — Flagship Detect & Humanize Local Controller */
(() => {
  "use strict";

  const SAMPLE_MIXED =
    "Furthermore, it is important to note that artificial intelligence plays a pivotal role in transforming modern educational workflows. In order to utilize these comprehensive tools effectively, organizations must take into consideration a large number of ethical and operational factors, which can significantly impact long-term adoption. In conclusion, leveraging these innovative solutions fosters enhanced productivity.\n\n" +
    "Honestly, I spilled iced coffee on my notes five minutes before the 9 a.m. standup, so half my sprint checklist turned into a brown smudge. Still, we tracked down the bug—a stale cache key was breaking pagination on older iPhones. Five-line fix, two unit tests, shipped before lunch.";

  const SAMPLE_AI =
    "Furthermore, it is important to note that artificial intelligence plays a pivotal role in transforming modern educational workflows. In order to utilize these comprehensive tools effectively, organizations must take into consideration a large number of ethical and operational factors, which can significantly impact long-term adoption. Moreover, leveraging these innovative solutions fosters enhanced productivity and streamlined workflows across diverse domains. In conclusion, teams must implement robust strategies to navigate this ever-evolving landscape.";

  const SAMPLE_ZH =
    "總而言之，人工智能在當今社會扮演著至關重要的角色。值得注意的是，深入探討這項技術對教育與職場的影響不言而喻。與此同時，這也是一把雙刃劍，我們必須審慎面對。\n\n" +
    "今朝返工差啲遲到，落樓買杯凍啡仲要排長龍，結果趕到地鐵門閂前最後一秒先入到車廂。上到公司開會又傾咗成個鐘都未定到 deadline，真係好想快啲放工。";

  const state = {
    engines: [],
    defaultEngine: null,
    currentDraftId: null,
    lastReport: null,
    lastParagraphs: null,
    lastCoach: null,
    lastBatchCsv: "",
    undoStack: [],
    humMode: "deep",
    humImp: "subtle",
    humEngine: "cpu",
    humSeed: 1,
    lastHum: null,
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
  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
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

  function badgeClass(label) {
    if (label === "AI-like") return "badge-ai";
    if (label === "Human-like") return "badge-human";
    if (label === "Uncertain") return "badge-uncertain";
    return "badge-neutral";
  }

  function clsKey(label) {
    if (label === "AI-like") return "ai";
    if (label === "Human-like") return "human";
    if (label === "Uncertain") return "uncertain";
    return "";
  }

  /* Theme */
  function initTheme() {
    const saved = localStorage.getItem("tt_theme") || "light";
    document.documentElement.setAttribute("data-theme", saved);
  }
  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("tt_theme", next);
  }

  /* Navigation */
  function switchTab(tab) {
    document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
    if (tab === "humanize") {
      if (!$("hum-input").value.trim() && $("editor-text").value.trim()) {
        $("hum-input").value = $("editor-text").value;
      }
    }
    if (tab === "settings") {
      loadDrafts();
      loadHistory();
      loadLlmConfig(false);
    }
  }

  /* Counts */
  function updateCounts() {
    const text = $("editor-text").value;
    const trimmed = text.trim();
    const cjk = (trimmed.match(/[\u3400-\u4dbf\u4e00-\u9fff]/g) || []).length;
    const latin = (trimmed.match(/[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g) || []).length;
    const units = cjk > latin ? cjk + latin : latin;
    const paras = trimmed ? trimmed.split(/\r?\n[ \t]*\r?\n+/).filter((p) => p.trim()).length : 0;
    $("count-words").textContent = cjk > latin ? `${units} chars/words` : `${units} words`;
    $("count-paras").textContent = `${paras} ${paras === 1 ? "paragraph" : "paragraphs"}`;
    $("count-chars").textContent = `${text.length.toLocaleString()} chars`;
  }

  /* Engines */
  async function loadEngines() {
    try {
      const cat = await api("/api/engines");
      state.engines = cat.engines || [];
      state.defaultEngine = cat.default_engine || (state.engines[0] && state.engines[0].id);
      const engSel = $("engine-select");
      engSel.innerHTML = state.engines
        .map((e) => `<option value="${esc(e.id)}">${esc(e.name)}</option>`)
        .join("");
      if (state.defaultEngine) engSel.value = state.defaultEngine;
      syncModes();
    } catch (err) {
      showToast(`Engine load failed: ${err.message}`);
    }
  }

  function syncModes() {
    const eng = state.engines.find((e) => e.id === $("engine-select").value);
    const modes = (eng && eng.modes) || [{ id: "default", label: "Default" }];
    $("mode-select").innerHTML = modes
      .map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`)
      .join("");
  }

  /* =========================================================
     DETECT WORKFLOW
     ========================================================= */
  function setEditorView(mode) {
    const isHl = mode === "highlights";
    $("view-edit-btn").classList.toggle("active", !isHl);
    $("view-hl-btn").classList.toggle("active", isHl);
    $("editor-text").hidden = isHl;
    $("highlight-view").hidden = !isHl;
  }

  async function runAnalysis() {
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Paste or upload text first");
    const engine = $("engine-select").value;
    const mode = $("mode-select").value;
    const docName = $("doc-title").value.trim() || "Untitled draft";
    const btn = $("btn-analyze");
    btn.disabled = true;
    btn.textContent = "Analyzing…";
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
      renderVerdict(report);
      renderParagraphs(paras, text);
      renderHighlightView(paras, text);
      $("view-hl-btn").disabled = false;
      loadHistory();
    } catch (err) {
      showToast(`Analysis error: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Analyze Text";
    }
  }

  function renderVerdict(report) {
    $("verdict-empty").hidden = true;
    $("verdict-body").hidden = false;

    const badge = $("verdict-badge");
    badge.className = `badge ${badgeClass(report.result)}`;
    badge.textContent = report.result || "Uncertain";

    const score = report.model_risk_score;
    const gaugeWrap = $("gauge-wrap");
    const gaugeFill = $("gauge-fill");
    if (typeof score === "number" && Number.isFinite(score)) {
      $("verdict-score").textContent = `${(score * 100).toFixed(1)}%`;
      gaugeWrap.hidden = false;
      gaugeFill.style.width = `${Math.max(4, Math.min(100, score * 100))}%`;
      gaugeFill.className = `gauge-fill ${clsKey(report.result)}`;
    } else {
      $("verdict-score").textContent = "";
      gaugeWrap.hidden = true;
    }

    const diag = report.v50_diagnostics || {};
    const warnings = [];
    if (diag.language_warning) warnings.push(diag.language_warning);
    if (diag.short_text_warning) warnings.push(diag.short_text_warning);
    const warnBox = $("verdict-warnings");
    if (warnings.length) {
      warnBox.hidden = false;
      warnBox.textContent = warnings.join(" ");
    } else {
      warnBox.hidden = true;
    }

    // Channel breakdown bars (English V7.1 or Chinese CJK v1)
    const ch = diag.channels || {};
    const chKeys = [
      ["word_lr", "Word Lexical"],
      ["char_lr", "Subword Char"],
      ["hard_lr", "Hard-Neg Linear"],
      ["style_hgb", "Stylometric"],
      ["cjk_char_lr", "CJK Char N-Gram"],
      ["cjk_style_hgb", "CJK Stylometric"],
      ["cjk_cliche_cue", "CJK Cliché Cues"],
    ].filter(([k]) => typeof ch[k] === "number");

    if (chKeys.length) {
      $("channels-box").hidden = false;
      $("channels-grid").innerHTML = chKeys
        .map(([k, label]) => {
          const pct = Math.round(ch[k] * 100);
          return `
            <div class="ch-row">
              <div class="ch-top"><span>${esc(label)}</span><span>${pct}%</span></div>
              <div class="ch-bar"><div class="ch-fill" style="width:${pct}%"></div></div>
            </div>`;
        })
        .join("");
    } else {
      $("channels-box").hidden = true;
    }

    const bits = [
      `Model: ${report.model_version || report.model_name || "local"}`,
      report.latency_ms != null ? `${report.latency_ms} ms` : null,
      report.words != null ? `${report.words} tokens` : null,
    ].filter(Boolean);
    $("verdict-meta").innerHTML = bits.map((b) => `<span>${esc(b)}</span>`).join("");
  }

  function sendToHumanizer(snippet) {
    $("hum-input").value = snippet;
    state.humSeed = 1;
    switchTab("humanize");
    runHumanize();
  }

  function renderHighlightView(pa, fullText) {
    const box = $("highlight-view");
    const paras = pa.paragraphs || [];
    if (!paras.length) {
      box.innerHTML = '<div class="muted-hint">No paragraphs found.</div>';
      return;
    }
    box.innerHTML = paras
      .map((p) => {
        const raw = fullText.slice(p.start_utf16, p.end_utf16);
        const key = clsKey(p.classification);
        const scoreStr = typeof p.score === "number" ? ` · ${(p.score * 100).toFixed(0)}%` : "";
        return `
          <div class="hl-para ${key}">
            <div>${esc(raw)}</div>
            <div class="hl-para-foot">
              <span><strong>P${p.index}</strong> · ${esc(p.classification || p.status)}${esc(scoreStr)}</span>
              <button class="chip-btn" data-hl-hum="${p.index - 1}" type="button">Humanize P${p.index} →</button>
            </div>
          </div>`;
      })
      .join("");
    box.querySelectorAll("[data-hl-hum]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = paras[Number(btn.dataset.hlHum)];
        if (p) sendToHumanizer(fullText.slice(p.start_utf16, p.end_utf16));
      });
    });
  }

  function renderParagraphs(pa, fullText) {
    const s = pa.summary || {};
    $("paras-summary").textContent =
      `${pa.paragraph_count} paragraph(s) · ${s.ai_like_paragraphs || 0} AI-like · ${s.human_like_paragraphs || 0} Human-like` +
      (s.mixed_signal ? " · Mixed signal" : "");

    const list = $("paras-list");
    const paras = pa.paragraphs || [];
    if (!paras.length) {
      list.innerHTML = '<div class="muted-hint">No paragraphs detected.</div>';
      return;
    }
    list.innerHTML = paras
      .map((p) => {
        const m = p.stylometrics || {};
        const cls = p.classification || (p.status === "insufficient_text" ? "Short (<25w)" : p.status);
        const scoreStr = typeof p.score === "number" ? ` · ${(p.score * 100).toFixed(0)}%` : "";
        const chips = [
          `${m.word_count || 0} ${m.language_script === "cjk" ? "units" : "words"}`,
          `${m.sentence_count || 0} sents`,
          m.sentence_length_cv != null ? `CV ${m.sentence_length_cv}` : null,
          `TTR ${m.lexical_diversity ?? "—"}`,
          m.formulaic_hits && m.formulaic_hits.length ? `${m.formulaic_hits.length} formulaic cues` : null,
        ].filter(Boolean);
        const notes = (m.evidence_notes || []).map((n) => `<li>${esc(n)}</li>`).join("");
        return `
          <div class="para-item">
            <div class="para-head">
              <strong>Paragraph ${p.index}</strong>
              <div class="btn-group">
                <span class="badge ${badgeClass(p.classification)}">${esc(cls)}${esc(scoreStr)}</span>
                <button class="chip-btn" data-para-hum="${p.index - 1}" type="button">Humanize →</button>
              </div>
            </div>
            <p class="para-preview">${esc(p.preview)}</p>
            <div class="metrics-row">${chips.map((c) => `<span class="metric-chip">${esc(c)}</span>`).join("")}</div>
            ${notes ? `<ul class="notes-list">${notes}</ul>` : ""}
          </div>`;
      })
      .join("");
    list.querySelectorAll("[data-para-hum]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = paras[Number(btn.dataset.paraHum)];
        if (p) sendToHumanizer(fullText.slice(p.start_utf16, p.end_utf16));
      });
    });
  }

  /* =========================================================
     HUMANIZE STUDIO WORKFLOW
     ========================================================= */
  function setHumOutputView(mode) {
    const isDiff = mode === "diff";
    $("hum-view-clean").classList.toggle("active", !isDiff);
    $("hum-view-diff").classList.toggle("active", isDiff);
    $("hum-output").hidden = isDiff;
    $("hum-diff-view").hidden = !isDiff;
  }

  async function runHumanize() {
    const text = $("hum-input").value;
    if (!text.trim()) return showToast("Paste text into Original Text first");
    const locked = $("hum-locked")
      .value.split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const btn = $("btn-run-humanize");
    btn.disabled = true;
    btn.textContent = "Humanizing…";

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
          instructions: $("hum-instructions").value.trim(),
          rescan: true,
          engine: $("engine-select").value,
          detect_mode: $("mode-select").value,
        }),
      });
      state.lastHum = res;
      $("hum-output").value = res.humanized || "";
      $("btn-hum-variation").disabled = false;
      $("btn-hum-copy").disabled = false;
      $("btn-hum-apply").disabled = false;
      $("hum-view-diff").disabled = false;

      // Render word diff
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

      // Render Before -> After score badges
      const rs = res.rescan;
      if (rs) {
        const bScore = typeof rs.before_score === "number" ? ` · ${(rs.before_score * 100).toFixed(0)}%` : "";
        const aScore = typeof rs.after_score === "number" ? ` · ${(rs.after_score * 100).toFixed(0)}%` : "";
        $("hum-before-badge").className = `badge ${badgeClass(rs.before_result)}`;
        $("hum-before-badge").textContent = `Before: ${rs.before_result || "—"}${bScore}`;
        $("hum-after-badge").className = `badge ${badgeClass(rs.after_result)}`;
        $("hum-after-badge").textContent = `After: ${rs.after_result || "—"}${aScore}`;
      } else {
        $("hum-after-badge").className = "badge badge-neutral";
        $("hum-after-badge").textContent = res.changed ? "Rewritten" : "No changes";
      }

      // Changes chips
      const chBox = $("hum-changes");
      if (res.changes_summary && res.changes_summary.length) {
        chBox.hidden = false;
        chBox.innerHTML = res.changes_summary.map((c) => `<span class="change-chip">${esc(c)}</span>`).join("");
      } else {
        chBox.hidden = true;
      }

      const notesBox = $("hum-notes");
      if (res.safety_notes && res.safety_notes.length) {
        notesBox.hidden = false;
        notesBox.textContent = res.safety_notes.join(" ");
      } else {
        notesBox.hidden = true;
      }
    } catch (err) {
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Humanize & Re-Scan";
    }
  }

  /* =========================================================
     COACH, TOOLS, SETTINGS & HISTORY
     ========================================================= */
  async function runCoach() {
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Add text in the Detect tab first");
    try {
      const data = await api("/api/coach", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      state.lastCoach = data;
      const root = $("coach-results");
      root.innerHTML = (data.paragraphs || [])
        .map((p) => {
          const findings = (p.findings || [])
            .map((f) => `<div style="font-size:12.5px;margin-top:4px"><strong>${esc(f.passage)}</strong> — ${esc(f.reason)} <span style="color:var(--ink-3)">(${esc(f.revision)})</span></div>`)
            .join("");
          const hasEdit = p.light_revision && p.light_revision !== p.original;
          return `
            <div class="para-item">
              <div class="para-head">
                <strong>Paragraph ${p.index} (${p.words}w)</strong>
                ${hasEdit ? `<button class="btn btn-secondary btn-sm" data-coach-apply="${p.index - 1}" type="button">Apply Safe Copyedit</button>` : '<span class="metric-chip">Clean</span>'}
              </div>
              ${findings || '<div class="muted-hint">No rule findings.</div>'}
            </div>`;
        })
        .join("");
      root.querySelectorAll("[data-coach-apply]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const p = state.lastCoach.paragraphs[Number(btn.dataset.coachApply)];
          const ta = $("editor-text");
          if (p && p.light_revision && ta.value.includes(p.original)) {
            state.undoStack.push(ta.value);
            $("btn-undo-edit").disabled = false;
            ta.value = ta.value.replace(p.original, p.light_revision);
            updateCounts();
            showToast("Applied safe copyedit");
            runCoach();
          }
        });
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  async function runSimilarity() {
    const doc = $("editor-text").value;
    const ref = $("sim-ref-text").value;
    const refId = $("sim-ref-id").value.trim() || "Reference-1";
    if (!doc.trim() || !ref.trim()) return showToast("Provide both Draft text and Reference text");
    try {
      const data = await api("/api/similarity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document: doc, reference: ref, reference_id: refId, minimum_words: 8 }),
      });
      $("sim-results").innerHTML = !data.hit_count
        ? '<div class="status-box">No exact overlapping passages (≥ 8 words) found.</div>'
        : `<div class="status-box"><strong>${data.hit_count}</strong> exact overlap(s) with ${esc(data.reference_id)}</div>`;
    } catch (err) {
      showToast(err.message);
    }
  }

  async function runBatch() {
    const files = $("batch-files").files;
    if (!files || !files.length) return showToast("Select files first");
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    fd.append("engine", $("engine-select").value);
    fd.append("mode", $("mode-select").value);
    try {
      const data = await api("/api/batch", { method: "POST", body: fd });
      state.lastBatchCsv = data.csv || "";
      $("btn-batch-csv").hidden = !state.lastBatchCsv;
      $("batch-results").innerHTML = (data.rows || [])
        .map(
          (r) => `
          <div class="list-row" style="margin-top:6px">
            <span><strong>${esc(r.filename)}</strong> (${r.words ?? 0}w)</span>
            <span class="badge ${badgeClass(r.classification)}">${esc(r.classification || r.error || r.status)}</span>
          </div>`
        )
        .join("");
    } catch (err) {
      showToast(err.message);
    }
  }

  async function loadDrafts() {
    try {
      const data = await api("/api/drafts");
      const list = $("drafts-list");
      const drafts = data.drafts || [];
      if (!drafts.length) {
        list.innerHTML = '<div class="muted-hint">No saved drafts yet.</div>';
        return;
      }
      list.innerHTML = drafts
        .map(
          (d) => `
          <div class="list-row">
            <span style="cursor:pointer;flex:1" data-open-draft="${esc(d.draft_id)}"><strong>${esc(d.title || "Untitled")}</strong></span>
            <button class="btn btn-ghost btn-sm" data-del-draft="${esc(d.draft_id)}" type="button">Delete</button>
          </div>`
        )
        .join("");
      list.querySelectorAll("[data-open-draft]").forEach((el) => {
        el.addEventListener("click", async () => {
          const full = await api(`/api/drafts/${encodeURIComponent(el.dataset.openDraft)}`);
          state.currentDraftId = full.draft_id;
          $("doc-title").value = full.title || "Untitled draft";
          $("editor-text").value = full.text || "";
          updateCounts();
          switchTab("detect");
          showToast(`Loaded "${full.title || "Untitled"}"`);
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
    const title = $("doc-title").value.trim() || "Untitled draft";
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Nothing to save");
    try {
      const saved = await api("/api/drafts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ draft_id: state.currentDraftId, title, text }),
      });
      state.currentDraftId = saved.draft_id;
      showToast("Saved locally to SQLite");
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
        list.innerHTML = '<div class="muted-hint">No scans yet in this session.</div>';
        return;
      }
      list.innerHTML = items
        .map(
          (r) => `
          <div class="list-row">
            <div>
              <strong>${esc(r.document || r.document_name || "Document")}</strong>
              <div style="font-size:12px;color:var(--ink-3)">${esc(r.model_version || r.model_name)} · ${r.words ?? 0} tokens</div>
            </div>
            <span class="badge ${badgeClass(r.result)}">${esc(r.result)}</span>
          </div>`
        )
        .join("");
    } catch (_) {}
  }

  async function loadLlmConfig(probe = false) {
    try {
      const data = await api(`/api/llm/config${probe ? "?probe=1" : ""}`);
      $("llm-url").value = data.base_url || "";
      $("llm-model").value = data.model || "";
      let html = `<strong>Active:</strong> ${esc(data.provider)} (${data.ready ? "Ready" : esc(data.status)})`;
      if (data.detected) {
        html += `<br/><strong>Detected:</strong> ${esc(data.detected.label)} at <code>${esc(data.detected.base_url)}</code>`;
        if (!$("llm-url").value) {
          $("llm-url").value = data.detected.base_url;
          $("llm-model").value = data.detected.default_model;
        }
      } else if (probe) {
        html += "<br/>No running Ollama (11434) or LM Studio (1234) found on loopback.";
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
      showToast(clear ? "Reset local LLM config" : "Saved local LLM config");
      loadLlmConfig(false);
    } catch (err) {
      showToast(err.message);
    }
  }

  /* Bind events */
  function bindEvents() {
    document.querySelectorAll(".seg-btn").forEach((b) =>
      b.addEventListener("click", () => switchTab(b.dataset.tab))
    );
    $("btn-theme").addEventListener("click", toggleTheme);
    $("engine-select").addEventListener("change", syncModes);

    $("editor-text").addEventListener("input", () => {
      updateCounts();
      $("view-hl-btn").disabled = true;
    });
    $("editor-text").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        runAnalysis();
      }
    });

    $("view-edit-btn").addEventListener("click", () => setEditorView("edit"));
    $("view-hl-btn").addEventListener("click", () => setEditorView("highlights"));

    $("btn-sample-mixed").addEventListener("click", () => {
      $("doc-title").value = "Mixed AI + Human Sample";
      $("editor-text").value = SAMPLE_MIXED;
      setEditorView("edit");
      updateCounts();
      runAnalysis();
    });
    $("btn-sample-ai").addEventListener("click", () => {
      $("doc-title").value = "Pure AI Essay Sample";
      $("editor-text").value = SAMPLE_AI;
      setEditorView("edit");
      updateCounts();
      runAnalysis();
    });
    $("btn-sample-zh").addEventListener("click", () => {
      $("doc-title").value = "中文／廣東話測試";
      $("editor-text").value = SAMPLE_ZH;
      setEditorView("edit");
      updateCounts();
      runAnalysis();
    });
    $("btn-clear").addEventListener("click", () => {
      $("editor-text").value = "";
      state.currentDraftId = null;
      setEditorView("edit");
      $("view-hl-btn").disabled = true;
      updateCounts();
      $("verdict-empty").hidden = false;
      $("verdict-body").hidden = true;
      $("paras-list").innerHTML = '<div class="muted-hint">Run analysis to inspect paragraphs.</div>';
    });

    $("btn-save-draft").addEventListener("click", saveDraft);
    $("btn-analyze").addEventListener("click", runAnalysis);
    $("btn-to-humanize").addEventListener("click", () => {
      const txt = $("editor-text").value.trim();
      if (!txt) return showToast("Add text first");
      sendToHumanizer($("editor-text").value);
    });

    $("file-upload").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const data = await api("/api/extract", { method: "POST", body: fd });
        $("doc-title").value = file.name;
        $("editor-text").value = data.text || "";
        setEditorView("edit");
        updateCounts();
        showToast(`Imported ${file.name}`);
      } catch (err) {
        showToast(err.message);
      }
      e.target.value = "";
    });

    $("btn-export-json").addEventListener("click", () => {
      if (!state.lastReport) return;
      const blob = new Blob(
        [JSON.stringify({ report: state.lastReport, paragraphs: state.lastParagraphs }, null, 2)],
        { type: "application/json" }
      );
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `texttrace-${(state.lastReport.report_id || "report").slice(0, 8)}.json`;
      a.click();
    });
    $("btn-export-pdf").addEventListener("click", async () => {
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

    // Humanizer controls
    $("hum-mode-group").querySelectorAll(".pill-opt").forEach((b) =>
      b.addEventListener("click", () => {
        state.humMode = b.dataset.hmode;
        $("hum-mode-group").querySelectorAll(".pill-opt").forEach((x) => x.classList.toggle("active", x === b));
      })
    );
    $("hum-imp-group").querySelectorAll(".pill-opt").forEach((b) =>
      b.addEventListener("click", () => {
        state.humImp = b.dataset.himp;
        $("hum-imp-group").querySelectorAll(".pill-opt").forEach((x) => x.classList.toggle("active", x === b));
      })
    );
    $("hum-eng-group").querySelectorAll(".pill-opt").forEach((b) =>
      b.addEventListener("click", () => {
        state.humEngine = b.dataset.heng;
        $("hum-eng-group").querySelectorAll(".pill-opt").forEach((x) => x.classList.toggle("active", x === b));
        $("hum-llm-inst-wrap").hidden = state.humEngine !== "llm";
      })
    );

    $("btn-run-humanize").addEventListener("click", () => {
      state.humSeed = 1;
      runHumanize();
    });
    $("btn-hum-variation").addEventListener("click", () => {
      state.humSeed += 1;
      runHumanize();
    });
    $("hum-view-clean").addEventListener("click", () => setHumOutputView("clean"));
    $("hum-view-diff").addEventListener("click", () => setHumOutputView("diff"));
    $("btn-hum-copy").addEventListener("click", async () => {
      const txt = $("hum-output").value;
      if (!txt) return;
      await navigator.clipboard.writeText(txt);
      showToast("Copied humanized text");
    });
    $("btn-hum-apply").addEventListener("click", () => {
      const txt = $("hum-output").value;
      if (!txt) return;
      $("editor-text").value = txt;
      setEditorView("edit");
      updateCounts();
      switchTab("detect");
      runAnalysis();
      showToast("Loaded humanized text into Detect");
    });

    // Coach & Tools
    $("btn-run-coach").addEventListener("click", runCoach);
    $("btn-undo-edit").addEventListener("click", () => {
      if (!state.undoStack.length) return;
      $("editor-text").value = state.undoStack.pop();
      $("btn-undo-edit").disabled = !state.undoStack.length;
      updateCounts();
      showToast("Undid last edit");
    });
    $("btn-run-sim").addEventListener("click", runSimilarity);
    $("btn-run-batch").addEventListener("click", runBatch);
    $("btn-batch-csv").addEventListener("click", () => {
      if (!state.lastBatchCsv) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([state.lastBatchCsv], { type: "text/csv" }));
      a.download = "texttrace-batch.csv";
      a.click();
    });

    // Settings
    $("btn-probe-llm").addEventListener("click", () => loadLlmConfig(true));
    $("btn-save-llm").addEventListener("click", () => saveLlmConfig(false));
    $("btn-clear-llm").addEventListener("click", () => saveLlmConfig(true));
    $("btn-clear-history").addEventListener("click", async () => {
      await api("/api/reports/clear", { method: "POST" });
      loadHistory();
      showToast("Cleared session history");
    });
  }

  initTheme();
  bindEvents();
  updateCounts();
  loadEngines();
  loadHistory();
})();
