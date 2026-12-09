/* TextTrace Local Web Portal — Clean Single-App Controller */
(() => {
  "use strict";

  const SAMPLE_EN =
    "Furthermore, it is important to note that artificial intelligence plays a pivotal role in transforming modern educational workflows. In order to utilize these comprehensive tools effectively, organizations must take into consideration a large number of ethical and operational factors. In conclusion, leveraging these solutions fosters enhanced productivity.\n\n" +
    "Honestly, I spilled iced coffee on my notes five minutes before the 9 a.m. standup, so half my sprint checklist turned into a brown smudge. Still, we tracked down the bug—a stale cache key was breaking pagination on older iPhones. Five-line fix, two unit tests, shipped before lunch.";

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
    const contentType = res.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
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
    populateRewriteParagraphs();
  }

  function getParagraphSpans(text) {
    const spans = [];
    const sep = /(?:\r?\n)[ \t]*(?:\r?\n)(?:[ \t]*\r?\n)*/g;
    let start = 0;
    let m;
    while ((m = sep.exec(text)) !== null) {
      const raw = text.slice(start, m.index);
      if (raw.trim()) {
        const s = start + (raw.length - raw.trimStart().length);
        const e = start + raw.trimEnd().length;
        spans.push({ start: s, end: e, text: text.slice(s, e) });
      }
      start = m.index + m[0].length;
    }
    const tail = text.slice(start);
    if (tail.trim()) {
      const s = start + (tail.length - tail.trimStart().length);
      const e = start + tail.trimEnd().length;
      spans.push({ start: s, end: e, text: text.slice(s, e) });
    }
    return spans;
  }

  function populateRewriteParagraphs() {
    const sel = $("rewrite-para-select");
    const spans = getParagraphSpans($("editor-text").value);
    const prev = sel.value;
    if (!spans.length) {
      sel.innerHTML = '<option value="">No paragraphs in Workspace yet</option>';
      return;
    }
    sel.innerHTML = spans
      .map((sp, i) => {
        const preview = sp.text.slice(0, 72).replace(/\s+/g, " ");
        return `<option value="${i}">P${i + 1}: ${esc(preview)}${sp.text.length > 72 ? "…" : ""}</option>`;
      })
      .join("");
    if (prev && Number(prev) < spans.length) sel.value = prev;
  }

  /* Navigation */
  function switchTab(tab) {
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
    const titles = {
      workspace: "Workspace",
      coach: "Writing Coach",
      tools: "Similarity & Batch",
      settings: "History & Settings",
    };
    $("page-title").textContent = titles[tab] || "TextTrace";
    if (tab === "coach") {
      populateRewriteParagraphs();
      if ($("editor-text").value.trim() && !state.lastCoach) runCoach();
    }
    if (tab === "settings") {
      loadHistory();
      loadLlmConfig(false);
    }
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
    const modeSel = $("mode-select");
    const modes = (eng && eng.modes) || [{ id: "default", label: "Default" }];
    modeSel.innerHTML = modes.map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`).join("");
  }

  /* Drafts (SQLite) */
  async function loadDrafts() {
    try {
      const data = await api("/api/drafts");
      const list = $("drafts-list");
      const drafts = data.drafts || [];
      if (!drafts.length) {
        list.innerHTML = '<div class="empty-hint">No saved drafts yet</div>';
        return;
      }
      list.innerHTML = drafts
        .map(
          (d) => `
          <div class="draft-item ${d.draft_id === state.currentDraftId ? "active" : ""}" data-id="${esc(d.draft_id)}">
            <span class="draft-title" title="${esc(d.title || "Untitled")}">${esc(d.title || "Untitled")}</span>
            <button class="draft-del" data-del="${esc(d.draft_id)}" title="Delete draft" type="button">×</button>
          </div>`
        )
        .join("");
      list.querySelectorAll(".draft-item").forEach((row) => {
        row.addEventListener("click", async (e) => {
          if (e.target.dataset.del) {
            e.stopPropagation();
            await api(`/api/drafts/${encodeURIComponent(e.target.dataset.del)}`, { method: "DELETE" });
            if (state.currentDraftId === e.target.dataset.del) state.currentDraftId = null;
            showToast("Draft deleted");
            loadDrafts();
            return;
          }
          const full = await api(`/api/drafts/${encodeURIComponent(row.dataset.id)}`);
          state.currentDraftId = full.draft_id;
          $("doc-title").value = full.title || "Untitled draft";
          $("editor-text").value = full.text || "";
          state.lastCoach = null;
          updateCounts();
          switchTab("workspace");
          loadDrafts();
          showToast(`Loaded "${full.title || "Untitled"}"`);
        });
      });
    } catch (_) {
      /* ignore */
    }
  }

  async function saveDraft() {
    const title = $("doc-title").value.trim() || "Untitled draft";
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Nothing to save yet");
    try {
      const saved = await api("/api/drafts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ draft_id: state.currentDraftId, title, text }),
      });
      state.currentDraftId = saved.draft_id;
      loadDrafts();
      showToast("Draft saved locally to SQLite");
    } catch (err) {
      showToast(`Save failed: ${err.message}`);
    }
  }

  /* Analysis */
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
      renderParagraphs(paras);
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
    const meterWrap = $("meter-wrap");
    const meterFill = $("meter-fill");
    if (typeof score === "number" && Number.isFinite(score)) {
      $("verdict-score").textContent = `Signal score ${(score * 100).toFixed(1)}%`;
      meterWrap.hidden = false;
      meterFill.style.width = `${Math.max(4, Math.min(100, score * 100))}%`;
      meterFill.className = `meter-fill ${
        report.result === "AI-like" ? "ai" : report.result === "Human-like" ? "human" : "uncertain"
      }`;
    } else {
      $("verdict-score").textContent = "";
      meterWrap.hidden = true;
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

    const bits = [
      `Model: ${report.model_version || report.model_name || "local"}`,
      report.latency_ms != null ? `Latency: ${report.latency_ms} ms` : null,
      report.words != null ? `${report.words} English tokens` : null,
    ].filter(Boolean);
    $("verdict-meta").innerHTML = bits.map((b) => `<span>${esc(b)}</span>`).join("");
  }

  function renderParagraphs(pa) {
    const s = pa.summary || {};
    $("paras-summary").textContent =
      `${pa.paragraph_count} paragraph(s) · ${s.ai_like_paragraphs || 0} AI-like · ${s.human_like_paragraphs || 0} Human-like` +
      (s.mixed_signal ? " · Mixed signal detected" : "");

    const container = $("paras-list");
    if (!pa.paragraphs || !pa.paragraphs.length) {
      container.innerHTML = '<div class="empty-hint">No paragraphs detected.</div>';
      return;
    }
    container.innerHTML = pa.paragraphs
      .map((p) => {
        const m = p.stylometrics || {};
        const cls = p.classification || (p.status === "insufficient_text" ? "Short (<25w)" : p.status);
        const scoreStr = typeof p.score === "number" ? ` · ${(p.score * 100).toFixed(0)}%` : "";
        const chips = [
          `${m.word_count || 0} ${m.language_script === "cjk" ? "units" : "words"}`,
          `${m.sentence_count || 0} sents`,
          m.sentence_length_cv != null ? `CV ${m.sentence_length_cv}` : null,
          `TTR ${m.lexical_diversity != null ? m.lexical_diversity : "—"}`,
          m.formulaic_hits && m.formulaic_hits.length ? `${m.formulaic_hits.length} formulaic cues` : null,
        ].filter(Boolean);
        const notes = (m.evidence_notes || []).map((n) => `<li>${esc(n)}</li>`).join("");
        return `
          <div class="para-item" data-start="${p.start_utf16}" data-end="${p.end_utf16}">
            <div class="para-head">
              <span class="para-idx">Paragraph ${p.index}</span>
              <span class="badge ${badgeClass(p.classification)}">${esc(cls)}${esc(scoreStr)}</span>
            </div>
            <p class="para-preview">${esc(p.preview)}</p>
            <div class="metrics-row">${chips.map((c) => `<span class="metric-chip">${esc(c)}</span>`).join("")}</div>
            ${notes ? `<ul class="notes-list">${notes}</ul>` : ""}
          </div>`;
      })
      .join("");

    container.querySelectorAll(".para-item").forEach((item) => {
      item.addEventListener("click", () => {
        const ta = $("editor-text");
        const start = Number(item.dataset.start);
        const end = Number(item.dataset.end);
        ta.focus();
        ta.setSelectionRange(start, end);
      });
    });
  }

  /* Writing Coach */
  async function runCoach() {
    const text = $("editor-text").value;
    if (!text.trim()) return showToast("Add text in Workspace first");
    const locked = $("locked-terms")
      .value.split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const btn = $("btn-run-coach");
    btn.disabled = true;
    btn.textContent = "Reviewing…";
    try {
      const data = await api("/api/coach", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, locked_terms: locked }),
      });
      state.lastCoach = data;
      renderCoach(data);
    } catch (err) {
      showToast(`Coach error: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Review Draft";
    }
  }

  function renderCoach(data) {
    const llmReady = data.local_llm_available;
    $("coach-llm-banner").innerHTML = llmReady
      ? `<strong>Local LLM ready:</strong> ${esc(data.local_llm_provider)} — both deterministic rules and local AI rewrites are enabled.`
      : `<strong>Deterministic Copyedit Active:</strong> ${esc(data.local_llm_status_note)} (You can connect Ollama / LM Studio in <em>History &amp; Settings</em>.)`;

    const hasSafe = (data.paragraphs || []).some((p) => p.light_revision && p.light_revision !== p.original);
    $("btn-apply-all-safe").disabled = !hasSafe;

    const root = $("coach-results");
    if (!data.paragraphs || !data.paragraphs.length) {
      root.innerHTML = '<div class="empty-hint">No paragraphs found.</div>';
      return;
    }
    root.innerHTML = data.paragraphs
      .map((p) => {
        const findings = (p.findings || [])
          .map(
            (f) => `
            <div class="finding-item">
              <strong>${esc(f.passage)}</strong> — ${esc(f.reason)}
              <div style="color:var(--ink-soft)">Suggestion: ${esc(f.revision)} · ${esc(f.change)}</div>
            </div>`
          )
          .join("");
        const hasEdit = p.light_revision && p.light_revision !== p.original;
        return `
          <div class="coach-card">
            <div class="para-head">
              <span class="para-idx">Paragraph ${p.index} (${p.words} words)</span>
              ${hasEdit ? `<button class="btn btn-secondary btn-sm" data-apply-idx="${p.index - 1}" type="button">Apply Safe Copyedit</button>` : '<span class="metric-chip">No rule edits needed</span>'}
            </div>
            ${findings || '<div class="empty-hint">No style warnings flagged in this paragraph.</div>'}
            ${hasEdit ? `<div class="diff-box"><strong>Suggested copyedit:</strong>\n${esc(p.light_revision)}</div>` : ""}
          </div>`;
      })
      .join("");

    root.querySelectorAll("[data-apply-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.applyIdx);
        const p = state.lastCoach.paragraphs[idx];
        if (!p || !p.light_revision) return;
        applyEditorReplacement(p.original, p.light_revision);
        runCoach();
      });
    });
  }

  function applyEditorReplacement(before, after) {
    const ta = $("editor-text");
    if (!ta.value.includes(before)) return showToast("Original paragraph changed; re-run Review Draft");
    state.undoStack.push(ta.value);
    $("btn-undo-edit").disabled = false;
    ta.value = ta.value.replace(before, after);
    updateCounts();
    showToast("Applied guarded copyedit to Workspace");
  }

  async function previewRewrite() {
    const text = $("editor-text").value;
    const spans = getParagraphSpans(text);
    const idx = Number($("rewrite-para-select").value);
    if (!spans[idx]) return showToast("Select a valid paragraph first");
    const sp = spans[idx];
    const locked = $("locked-terms")
      .value.split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const method = $("rewrite-method").value;
    const mode = $("rewrite-mode").value;
    const instructions = $("rewrite-instructions").value.trim();

    const btn = $("btn-preview-rewrite");
    btn.disabled = true;
    btn.textContent = "Generating preview…";
    const box = $("rewrite-preview-box");
    try {
      const prop = await api("/api/rewrite/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          start_utf16: sp.start,
          end_utf16: sp.end,
          method,
          mode,
          strength: method === "rules" ? "light" : "balanced",
          locked_terms: locked,
          instructions: method === "local" ? instructions : "",
        }),
      });
      const diffHtml = (prop.diff || [])
        .map((d) => {
          if (d.op === "equal") return esc(d.after);
          let out = "";
          if (d.before) out += `<del class="diff-del">${esc(d.before)}</del>`;
          if (d.after) out += `<ins class="diff-ins">${esc(d.after)}</ins>`;
          return out;
        })
        .join("");
      const changed = prop.revision && prop.revision !== sp.text;
      box.hidden = false;
      box.innerHTML = `
        <div class="para-head">
          <span class="para-idx">Diff Preview (${esc(prop.engine || method)})</span>
          ${changed ? `<button id="btn-accept-rewrite" class="btn btn-primary btn-sm" type="button">Apply to Workspace</button>` : '<span class="metric-chip">No changes suggested</span>'}
        </div>
        <div class="diff-box">${diffHtml || esc(prop.revision || sp.text)}</div>
        ${prop.safety_notes && prop.safety_notes.length ? `<div class="warning-box">${esc(prop.safety_notes.join(" "))}</div>` : ""}`;
      const acc = $("btn-accept-rewrite");
      if (acc) {
        acc.addEventListener("click", () => {
          state.undoStack.push(text);
          $("btn-undo-edit").disabled = false;
          $("editor-text").value = text.slice(0, sp.start) + prop.revision + text.slice(sp.end);
          updateCounts();
          box.hidden = true;
          showToast("Applied rewrite to Workspace");
        });
      }
    } catch (err) {
      box.hidden = false;
      box.innerHTML = `<div class="warning-box">${esc(err.message)}</div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = "Preview Rewrite Diff";
    }
  }

  /* Similarity & Batch */
  async function runSimilarity() {
    const doc = $("editor-text").value;
    const ref = $("sim-ref-text").value;
    const refId = $("sim-ref-id").value.trim() || "Reference-1";
    if (!doc.trim() || !ref.trim()) return showToast("Provide both Workspace text and Reference text");
    try {
      const data = await api("/api/similarity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document: doc, reference: ref, reference_id: refId, minimum_words: 8 }),
      });
      const out = $("sim-results");
      if (!data.hit_count) {
        out.innerHTML = '<div class="status-box">No exact overlapping passages (≥ 8 words) found.</div>';
        return;
      }
      out.innerHTML =
        `<div class="status-box"><strong>${data.hit_count}</strong> exact overlap(s) found with ${esc(data.reference_id)}:</div>` +
        data.hits
          .map((h) => `<div class="diff-box" style="margin-top:8px">${esc(h.excerpt || JSON.stringify(h))}</div>`)
          .join("");
    } catch (err) {
      showToast(err.message);
    }
  }

  async function runBatch() {
    const files = $("batch-files").files;
    if (!files || !files.length) return showToast("Select one or more files first");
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
          <div class="history-item" style="margin-top:8px">
            <span><strong>${esc(r.filename)}</strong> (${r.words ?? 0}w)</span>
            <span class="badge ${badgeClass(r.classification)}">${esc(r.classification || r.error || r.status)}</span>
          </div>`
        )
        .join("");
    } catch (err) {
      showToast(err.message);
    }
  }

  /* Settings & History */
  async function loadLlmConfig(probe = false) {
    try {
      const data = await api(`/api/llm/config${probe ? "?probe=1" : ""}`);
      $("llm-topbar-status").textContent = data.ready
        ? `Local LLM: ${data.provider}`
        : "Rules Copyedit Ready";
      $("llm-url").value = data.base_url || "";
      $("llm-model").value = data.model || "";
      let html = `<strong>Active provider:</strong> ${esc(data.provider)} (${data.ready ? "Ready" : esc(data.status)})`;
      if (data.detected) {
        html += `<br/><strong>Detected running server:</strong> ${esc(data.detected.label)} at <code>${esc(data.detected.base_url)}</code> · Models: ${esc(data.detected.models.join(", "))}`;
        if (!$("llm-url").value) {
          $("llm-url").value = data.detected.base_url;
          $("llm-model").value = data.detected.default_model;
        }
      } else if (probe) {
        html += "<br/>No running Ollama (11434) or LM Studio (1234) detected on loopback.";
      }
      $("llm-status-detail").innerHTML = html;
    } catch (_) {
      /* ignore */
    }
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
      showToast(clear ? "Reset to default provider" : "Local LLM configuration saved");
      loadLlmConfig(false);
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
        list.innerHTML = '<div class="empty-hint">No scans recorded in this session yet.</div>';
        return;
      }
      list.innerHTML = items
        .map(
          (r) => `
          <div class="history-item">
            <div>
              <strong>${esc(r.document || r.document_name || "Document")}</strong>
              <div style="font-size:12px;color:var(--ink-soft)">${esc(r.model_version || r.model_name)} · ${r.words ?? 0} tokens</div>
            </div>
            <span class="badge ${badgeClass(r.result)}">${esc(r.result)}</span>
          </div>`
        )
        .join("");
    } catch (_) {
      /* ignore */
    }
  }

  /* Bind events */
  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) =>
      btn.addEventListener("click", () => switchTab(btn.dataset.tab))
    );
    $("engine-select").addEventListener("change", syncModes);
    $("editor-text").addEventListener("input", () => {
      state.lastCoach = null;
      updateCounts();
    });
    $("editor-text").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        runAnalysis();
      }
    });

    $("btn-sample-en").addEventListener("click", () => {
      $("doc-title").value = "Mixed English Sample";
      $("editor-text").value = SAMPLE_EN;
      state.lastCoach = null;
      updateCounts();
      runAnalysis();
    });
    $("btn-sample-zh").addEventListener("click", () => {
      $("doc-title").value = "中英文混合測試";
      $("editor-text").value = SAMPLE_ZH;
      state.lastCoach = null;
      updateCounts();
      runAnalysis();
    });
    $("btn-clear").addEventListener("click", () => {
      $("editor-text").value = "";
      state.currentDraftId = null;
      state.lastCoach = null;
      updateCounts();
      $("verdict-empty").hidden = false;
      $("verdict-body").hidden = true;
      $("paras-list").innerHTML = '<div class="empty-hint">Run analysis to inspect each paragraph.</div>';
    });
    $("btn-save-draft").addEventListener("click", saveDraft);
    $("btn-analyze").addEventListener("click", runAnalysis);
    $("btn-to-coach").addEventListener("click", () => {
      switchTab("coach");
      runCoach();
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
        state.lastCoach = null;
        updateCounts();
        showToast(`Imported ${file.name}`);
      } catch (err) {
        showToast(`Upload failed: ${err.message}`);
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
        const blob = await res.blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `texttrace-${(state.lastReport.report_id || "report").slice(0, 8)}.pdf`;
        a.click();
      } catch (err) {
        showToast(`PDF export failed: ${err.message}`);
      }
    });

    $("btn-run-coach").addEventListener("click", runCoach);
    $("btn-apply-all-safe").addEventListener("click", () => {
      if (!state.lastCoach) return;
      const ta = $("editor-text");
      let text = ta.value;
      let changed = 0;
      state.undoStack.push(text);
      for (const p of state.lastCoach.paragraphs || []) {
        if (p.light_revision && p.light_revision !== p.original && text.includes(p.original)) {
          text = text.replace(p.original, p.light_revision);
          changed++;
        }
      }
      if (changed) {
        ta.value = text;
        $("btn-undo-edit").disabled = false;
        updateCounts();
        showToast(`Applied safe copyedits to ${changed} paragraph(s)`);
        runCoach();
      }
    });
    $("btn-undo-edit").addEventListener("click", () => {
      if (!state.undoStack.length) return;
      $("editor-text").value = state.undoStack.pop();
      $("btn-undo-edit").disabled = !state.undoStack.length;
      updateCounts();
      showToast("Undid last edit");
    });
    $("btn-preview-rewrite").addEventListener("click", previewRewrite);

    $("btn-run-sim").addEventListener("click", runSimilarity);
    $("btn-run-batch").addEventListener("click", runBatch);
    $("btn-batch-csv").addEventListener("click", () => {
      if (!state.lastBatchCsv) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([state.lastBatchCsv], { type: "text/csv" }));
      a.download = "texttrace-batch.csv";
      a.click();
    });

    $("btn-probe-llm").addEventListener("click", () => loadLlmConfig(true));
    $("btn-save-llm").addEventListener("click", () => saveLlmConfig(false));
    $("btn-clear-llm").addEventListener("click", () => saveLlmConfig(true));
    $("btn-clear-history").addEventListener("click", async () => {
      await api("/api/reports/clear", { method: "POST" });
      loadHistory();
      showToast("Session history cleared");
    });
  }

  /* Init */
  bindEvents();
  updateCounts();
  loadEngines();
  loadDrafts();
  loadHistory();
  loadLlmConfig(false);
})();
