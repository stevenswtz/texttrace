/* TextTrace AI V5.0 Frontend Controller — Pure ES6, Zero External CDN Dependencies */
(function () {
  "use strict";

  const SAMPLE_HUMAN = `When I wrote the following pages, or rather the bulk of them, I lived alone, in the woods, a mile from any neighbor, in a house which I had built myself, on the shore of Walden Pond, in Concord, Massachusetts, and earned my living by the labor of my hands only. I lived there two years and two months. At present I am a sojourner in civilized life again. I should not obtrude my affairs so much on the notice of my readers if very particular inquiries had not been made by my townsmen concerning my mode of life, which some would call impertinent, though they do not appear to me at all impertinent, but, considering the circumstances, very natural and pertinent.`;

  const SAMPLE_AI = `Artificial intelligence has fundamentally transformed modern organizational workflows by streamlining complex analytical processes and enhancing strategic decision-making capabilities across diverse global sectors. Furthermore, the integration of scalable machine learning frameworks enables modern enterprises to optimize resource allocation while maintaining consistent operational excellence and measurable performance gains. In addition to improving overall team productivity, automated digital systems facilitate seamless collaboration among cross-functional departments by synthesizing vast quantities of structured data into clear, actionable insights. Moreover, deploying standardized governance protocols ensures that emerging technologies align with established ethical guidelines and regulatory expectations. Consequently, organizations that adopt responsible oversight practices alongside continuous technological innovation are well positioned to navigate evolving market dynamics, strengthen stakeholder confidence, and foster sustainable long-term institutional resilience.`;

  const state = {
    engines: [],
    currentView: "overview",
    inputMode: "paste",
    latestReport: null,
    recentReports: [],
    lastBatch: null,
    researchMode: false,
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function countWords(text) {
    const m = String(text || "").match(/[A-Za-z0-9_']+/g);
    return m ? m.length : 0;
  }

  function downloadBlob(bytesOrText, filename, mime) {
    const blob = bytesOrText instanceof Blob ? bytesOrText : new Blob([bytesOrText], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  const standardVerdicts = {
    "Human-like": "Likely human-written",
    "AI-like": "Likely AI-generated",
    "Uncertain": "Inconclusive result",
  };

  const routes = new Set(["overview", "detector", "reports", "batch", "coach", "similarity", "benchmarks", "human-review", "settings"]);
  function switchView(viewId, historyMode = "push") {
    if (!routes.has(viewId)) return;

    if (!state.researchMode && ["benchmarks", "batch", "human-review"].includes(viewId)) viewId = "detector";
    if (historyMode === "replace") history.replaceState({texttraceView: viewId}, "");
    if (historyMode === "push" && history.state?.texttraceView !== viewId) {
      history.pushState({texttraceView: viewId}, "");
    }
    state.currentView = viewId;
    document.body.dataset.view = viewId;
    const latency = document.getElementById("latency-pill");
    latency.hidden = viewId !== "detector" || !state.latestReport;
    document.querySelectorAll(".view-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `view-${viewId}`);
    });
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      const current = btn.dataset.view === viewId;
      btn.classList.toggle("active", current);
      if (current) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    const labels = {
      overview: "Home",
      detector: "AI Detector",
      reports: "Scan history",
      batch: "Batch Analysis",
      coach: "Writing Coach",
      similarity: "Local Similarity",
      benchmarks: "Research Lab",
      "human-review": "Human Review",
      settings: "Settings",
    };
    const pill = document.getElementById("breadcrumb-pill");
    if (pill) pill.textContent = labels[viewId] || viewId;
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("mobile-menu-toggle").setAttribute("aria-expanded", "false");
    const controls = document.getElementById("engine-controls");
    const slot = viewId === "detector" ? document.getElementById("scan-engine-slot") : document.querySelector(".topbar");
    if (slot && controls.parentElement !== slot) slot.append(controls);
    window.TTProduct?.setNavigation(false);
    window.TTProduct?.engineSummary();
    if (viewId === "reports" && window.__TT_CORE.loadReportsList) window.__TT_CORE.loadReportsList();
    if (viewId === "benchmarks") window.__TT_CORE.loadBenchmarksView?.();
    if (viewId === "human-review") window.dispatchEvent(new Event("texttrace:review-open"));
    window.dispatchEvent(new CustomEvent("texttrace:view-change", {detail: viewId}));
  }

  async function initEngines() {
    const res = await fetch("/api/engines");
    const data = await res.json();
    state.engines = data.engines || [];
    if (data.research_enabled === false) {
      const research = document.getElementById("research-mode-toggle");
      research.disabled = true;
      research.closest("p").hidden = true;
      document.querySelectorAll("[data-local-tools]").forEach(tool => tool.hidden = true);
      for (const id of ["nav-reports", "nav-coach", "nav-similarity", "download-pdf-btn", "download-full-btn"]) {
        const control = document.getElementById(id);
        control.hidden = true;
        control.style.display = "none";
      }
    }
    const engSel = document.getElementById("global-engine-select");
    engSel.innerHTML = state.engines
      .map((e) => `<option value="${esc(e.id)}">${esc(window.TTProduct.modelName(e.id))}</option>`)
      .join("");
    if (data.default_engine) engSel.value = data.default_engine;
    else engSel.selectedIndex = -1;
    const compare = document.getElementById("compare-engine-select");
    compare.innerHTML += state.engines.map(e =>
      `<option value="${esc(e.id)}">${esc(window.TTProduct.modelName(e.id))}</option>`).join("");
    const extras = document.getElementById("extra-comparison-models");
    extras.insertAdjacentHTML("beforeend", state.engines
      .filter(e=>["v2_cpu","v38_guarded","v50_fast","v50_hybrid"].includes(e.id))
      .map(e=>`<label><input type="checkbox" value="${esc(e.id)}"> ${esc(window.TTProduct.modelName(e.id))}</label>`).join(""));
    syncModeSelector();
    renderSettingsEngines();
  }

  function syncModeSelector() {
    const engSel = document.getElementById("global-engine-select");
    const modeSel = document.getElementById("global-mode-select");
    const chosen = state.engines.find((e) => e.id === engSel.value) || state.engines[0];
    if (!chosen) return;
    modeSel.innerHTML = (chosen.modes || [])
      .map((m) => `<option value="${esc(m.id)}">${esc(window.TTProduct.modeName(m))}</option>`)
      .join("");
    window.TTProduct?.engineSummary();
  }

  function renderSettingsEngines() {
    const box = document.getElementById("settings-engines-list");
    if (!box) return;
    box.innerHTML = `<div class="data-table-wrap" role="region" aria-label="Research engine table" tabindex="0"><table class="data-table">
      <thead><tr><th>Engine ID</th><th>Display Name</th><th>Status</th></tr></thead>
      <tbody>${state.engines
        .map(
          (e) => `<tr>
          <td><code>${esc(e.id)}</code></td>
          <td>${esc(e.name)}</td>
          <td>${e.production_default ? '<strong style="color:var(--ink);">Production Default</strong>' : "Experimental (Hash-Pinned)"}</td>
        </tr>`
        )
        .join("")}</tbody></table></div>`;
  }

  window.__TT_CORE = { standardVerdicts, SAMPLE_HUMAN, SAMPLE_AI, state, esc, countWords, downloadBlob, switchView, initEngines, syncModeSelector };
})();

(function () {
  "use strict";
  const C = window.__TT_CORE;
  const { state, esc } = C;

  function renderAnalysisReport(rep) {
    state.latestReport = rep;
    document.getElementById("result-empty-state").style.display = "none";
    document.getElementById("result-filled-state").style.display = "block";

    const lat = rep.latency_ms != null ? `${rep.latency_ms} ms` : "local";
    document.getElementById("latency-pill").hidden = state.currentView !== "detector";
    document.getElementById("latency-pill").textContent = `Analyzed in ${lat}`;
    document.getElementById("res-meta-line").textContent = `${rep.document} · ${rep.words.toLocaleString()} words · ${window.TTProduct.modelName(rep.engine || "")} (${lat})`;

    const banner = document.getElementById("res-verdict-banner");
    banner.className = "verdict-banner " + (
      rep.result === "Human-like" ? "verdict-human" : rep.result === "AI-like" ? "verdict-ai" : "verdict-uncertain"
    );
    document.getElementById("verdict-mark").textContent =
      rep.result === "Human-like" ? "H" : rep.result === "AI-like" ? "AI" : "?";
    document.getElementById("res-verdict-title").textContent = rep.result;
    document.getElementById("standard-verdict").textContent = C.standardVerdicts[rep.result];
    document.getElementById("standard-explanation").textContent = rep.result === "Uncertain"
      ? "The scan could not reliably distinguish between human and AI writing."
      : "This is an estimate based on writing patterns. It cannot verify who wrote the document.";
    const explMap = {
      "Human-like": "Resembles human-authored writing in the model's reference distributions. AI text can still receive this result.",
      "AI-like": "Resembles the AI-generated reference writing used by this model. Check independent evidence before drawing conclusions.",
      "Uncertain": "The model did not issue a document classification. A short document or ambiguous signals can lead to this outcome.",
    };
    document.getElementById("res-verdict-expl").textContent = (explMap[rep.result] || "") +
      (Number.isFinite(rep.model_risk_score) ? "" : " This model does not report a separate score.");

    const rScore = document.getElementById("res-risk-score");
    const risk = rep.model_risk_score;
    const hasScore = Number.isFinite(risk);
    const meter = document.getElementById("risk-meter");
    document.getElementById("res-risk-box").hidden = !hasScore;
    meter.hidden = !hasScore || risk < 0 || risk > 1;
    if (!meter.hidden) meter.value = risk;
    rScore.textContent = hasScore ? risk.toFixed(3) : "";

    const expBox = document.getElementById("res-exp-warning");
    if (rep.experimental_model_note || rep.model_warning) {
      expBox.style.display = "block";
      expBox.textContent = rep.model_warning || rep.experimental_model_note;
    } else {
      expBox.style.display = "none";
    }

    const sigBody = document.getElementById("res-signals-body");
    const diag = rep.v50_diagnostics;
    if (diag) {
      const channels = [
        ["Lexical & Subword Residual (z)", diag.lexical_subword_z],
        ["Topic-Masked Syntactic Frame (z)", diag.syntactic_frame_z],
        ["Structural Rhythm & Entropy (z)", diag.structural_rhythm_z],
      ];
      sigBody.innerHTML = `
        <div style="font-size:0.84rem;color:var(--ink-soft);margin-bottom:0.8rem;">
          Detected Macro-Register: <strong style="color:var(--brand);text-transform:capitalize;">${esc(diag.detected_register)}</strong>
          (${(diag.register_confidence * 100).toFixed(1)}% conf · entropy ${diag.register_entropy})
        </div>
        ${channels.map(([lbl, z]) => {
          const pct = Number.isFinite(z) ? Math.min(50, Math.abs(z)*10) : 0;
          const left = z < 0 ? 50-pct : 50;
          return `<details class="signal-row"><summary>
            <div class="signal-head"><span>${esc(lbl)}</span><span>${Number.isFinite(z) ? (z >= 0 ? "+" : "") + z : "Unavailable"}</span></div>
            <div class="signal-track signed-track"><div class="signal-fill" style="width:${pct}%;left:${left}%;"></div></div></summary><p class="muted">Standardized channel output against the reference register. It describes this model’s signal, not a standalone authorship assessment.</p></details>`;
        }).join("")}
        <p style="font-size:0.78rem;color:var(--muted);margin:0.6rem 0 0;">Normalized relative to reference human ${esc(diag.detected_register)} prose.</p>`;
    } else {
      sigBody.innerHTML = `<p style="font-size:0.87rem;color:var(--ink-soft);margin:0;">${esc(rep.model_name)} reports a document-level verdict. Select <strong>V5.0 Concordance-Guarded</strong> in Analysis settings for multi-channel residual diagnostics.</p>`;
    }

    const cadBody = document.getElementById("res-cadence-body");
    const cad = diag && diag.sentence_cadence;
    if (cad && cad.lengths && cad.lengths.length > 0) {
      const n = cad.lengths.length;
      const maxL = Math.max(32, ...cad.lengths);
      const step = Math.max(10, Math.min(44, Math.floor(320 / n)));
      const barW = Math.max(6, Math.min(28, step - 6));
      const totalW = Math.max(320, n * step + 16);
      const meanY = 82 - Math.round((cad.mean_words / maxL) * 72);
      const bars = cad.lengths.map((len, i) => {
        const h = Math.max(6, Math.round((len / maxL) * 72));
        return `<rect x="${i * step + 10}" y="${82 - h}" width="${barW}" height="${h}" rx="3" fill="#245bd6" opacity="0.86"><title>Sentence ${i + 1}: ${len} words</title></rect>`;
      }).join("");
      cadBody.innerHTML = `<div style="font-size:0.84rem;color:var(--ink-soft);margin-bottom:0.5rem;"><strong>${cad.sentence_count}</strong> sentences · Mean <strong>${cad.mean_words}</strong>w · Burstiness CV <strong>${cad.burstiness_cv}</strong></div>
        <svg viewBox="0 0 ${totalW} 88" preserveAspectRatio="none" style="width:100%;height:96px;background:var(--secondary);border:1px solid var(--line);border-radius:8px;">
          <line x1="6" y1="${meanY}" x2="${totalW - 6}" y2="${meanY}" stroke="#94a3b8" stroke-dasharray="4 3" stroke-width="1" />
          ${bars}
        </svg>`;
    } else {
      const st = rep.structure_summary || { paragraphs: 0, sentences_estimated: 0 };
      cadBody.innerHTML = `<p style="font-size:0.86rem;color:var(--ink-soft);margin:0;">Estimated ${st.paragraphs} paragraphs · ${st.sentences_estimated} sentences.</p>`;
    }

    const structural = rep.structure_summary;
    document.getElementById("assessment-facts").innerHTML = [
      ["Analyzed words", rep.words],["Paragraphs",structural?.paragraphs],["Estimated sentences",structural?.sentences_estimated],["Mean words per sentence",cad?.mean_words],["Register",diag?.detected_register],
    ].map(([name,value],index)=>`<div${index >= 3 ? " data-research-only" : ""}><dt>${name}</dt><dd>${Number.isFinite(value) ? value.toLocaleString() : esc(value || "Unavailable")}</dd></div>`).join("");
    const comparison = document.getElementById("assessment-comparison");
    const alternatives = rep.comparisons || (rep.comparison ? [rep.comparison] : []);
    comparison.hidden = !alternatives.length;
    comparison.innerHTML = alternatives.length ? `<h3>Other model results</h3><ul>${alternatives.map(item =>
      `<li><span>${esc(window.TTProduct.modelName(item.engine || ""))}</span><strong>${esc(item.result)}</strong></li>`
    ).join("")}</ul>` : "";
    document.getElementById("res-limitation-text").textContent =
      (rep.limitations || "") + " Intended input is unedited English prose of at least 100 words. Academic and essay performance can degrade on unfamiliar domains. Passage-level and mixed-authorship assessment are unavailable.";
    const modeLine = document.createElement("p");
    modeLine.className = "muted";
    modeLine.textContent = rep.threshold_description || rep.operating_mode || "Original operating point";
    document.getElementById("res-meta-line").append(document.createElement("br"), modeLine);
    document.getElementById("res-provenance-meta").textContent =
      `Report ID: ${rep.report_id} | Version: ${rep.model_version} | Mode: ${rep.operating_mode || "default"} | UTC: ${rep.analyzed_at_utc}`;
  }

  C.renderAnalysisReport = renderAnalysisReport;
})();

(function () {
  "use strict";
  const C = window.__TT_CORE;
  const { state, esc, downloadBlob } = C;

  async function refreshReportsBadge() {
    const res = await fetch("/api/reports");
    if (!res.ok) throw new Error("Could not load local reports.");
    const data = await res.json();
    state.recentReports = data.reports || [];
    const badge = document.getElementById("reports-count-badge");
    if (badge) badge.textContent = String(state.recentReports.length);
  }

  async function downloadPdfForReportId(reportId, full = false) {
    const res = await fetch("/api/report/pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ report_id: reportId, full, standard: !state.researchMode }),
    });
    if (!res.ok) throw new Error("The PDF could not be exported.");
    const blob = await res.blob();
    downloadBlob(blob, `texttrace-${full ? "full" : "summary"}-${reportId.slice(0, 8)}.pdf`, "application/pdf");
  }

  async function exportWithFeedback(button, status, reportId, full) {
    if (status.dataset.exportState === "busy") return;
    status.dataset.exportState = "busy";
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    status.textContent = "Preparing PDF…";
    try {
      await downloadPdfForReportId(reportId, full);
      status.dataset.exportState = "ready";
      status.textContent = "PDF ready.";
    } catch {
      status.dataset.exportState = "error";
      status.textContent = "Could not export this report. Try the same export again.";
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  async function loadReportsList() {
    const box = document.getElementById("reports-list-container");
    box.innerHTML = '<p class="report-message" role="status">Loading recent scans…</p>';
    try {
      await refreshReportsBadge();
    } catch {
      box.innerHTML = '<p class="report-message" role="alert">Could not load local reports.</p><button class="btn btn-outline" id="retry-reports">Try again</button>';
      box.querySelector("#retry-reports").addEventListener("click", loadReportsList);
      return;
    }
    const dateFormat = new Intl.DateTimeFormat(document.documentElement.lang || "en", {dateStyle:"medium", timeStyle:"short"});
    const reports = state.recentReports.filter(r => state.researchMode || r.engine === "v2_cpu");
    if (!reports.length) {
      box.innerHTML = '<div class="report-empty"><h2>No scans yet</h2><p>Reports from this session will appear here.</p><button class="btn btn-primary" type="button" id="empty-new-scan">New scan</button></div>';
      box.querySelector("#empty-new-scan").addEventListener("click", () => C.switchView("detector"));
      return;
    }
    const titled = new Map();
    for (const report of reports) {
      const group = titled.get(report.document) || [];
      group.push(report.report_id);
      titled.set(report.document, group);
    }
    const duplicatePosition = report => {
      const group = titled.get(report.document);
      if (group.length < 2) return "";
      return `<small class="report-duplicate-position">Scan ${group.length - group.indexOf(report.report_id)} of ${group.length} with this title</small>`;
    };
    box.innerHTML = `<div class="report-toolbar"><div><label for="report-search">Filter reports</label><input type="search" id="report-search" class="input-ctrl" placeholder="Search scans"></div><span id="report-filter-count" role="status">${reports.length} scans</span></div><div class="data-table-wrap"><table class="data-table report-table" role="table">
      <thead role="rowgroup"><tr role="row"><th>Document</th><th>Verdict</th><th data-research-only>Risk Score</th><th>Words</th><th data-research-only>Engine</th><th>Analyzed</th><th>Export</th></tr></thead>
      <tbody role="rowgroup">${reports.map((r) => `<tr role="row">
        <th scope="row" role="rowheader" class="report-document"><strong>${esc(r.document)}</strong>${duplicatePosition(r)}</th>
        <td role="cell" class="report-verdict">${esc(state.researchMode ? r.result : C.standardVerdicts[r.result])}</td>
        <td role="cell" data-research-only>${typeof r.model_risk_score === "number" ? r.model_risk_score.toFixed(3) : "—"}</td>
        <td role="cell" class="report-words">${r.words}<span class="report-small-label"> words</span></td>
        <td role="cell" data-research-only>${esc(r.model_name)}</td>
        <td role="cell">${r.analyzed_at_utc && Number.isFinite(Date.parse(r.analyzed_at_utc))
          ? `<time datetime="${esc(r.analyzed_at_utc)}">${esc(dateFormat.format(new Date(r.analyzed_at_utc)))}</time>`
          : "Unavailable"}</td>
        <td role="cell" class="report-actions"><details><summary>Review scan</summary>
          <p data-research-only>Version ${esc(r.model_version)} · ${esc(r.threshold_description || r.operating_mode || "Default")}</p>
          ${(r.comparisons || []).map(item=>`<p data-research-only>${esc(item.model_name)} · ${esc(item.result)}</p>`).join("")}
          <button class="btn btn-outline" data-pdf-id="${esc(r.report_id)}" type="button">Summary PDF</button>
          <button class="btn btn-outline" data-pdf-id="${esc(r.report_id)}" data-full type="button">Full PDF</button>
        </details></td>
      </tr>`).join("")}</tbody></table></div><div class="report-empty" id="report-no-match" hidden><h2>No matching scans</h2><p>Try a different document name or verdict.</p><button type="button" class="btn btn-outline" id="clear-report-filter">Clear search</button></div><p class="export-status" id="history-export-status" role="status"></p>`;
    const filter = document.getElementById("report-search");
    const reportTable = box.querySelector(".data-table-wrap");
    box.querySelector("#clear-report-filter").addEventListener("click", () => {
      filter.value = "";
      filter.dispatchEvent(new Event("input"));
      filter.focus();
    });
    filter.addEventListener("input", () => {
      const term = filter.value.trim().toLowerCase();
      let visible = 0;
      box.querySelectorAll("tbody tr").forEach(row => {
        row.hidden = !row.textContent.toLowerCase().includes(term);
        if (!row.hidden) visible++;
      });
      document.getElementById("report-filter-count").textContent = `${visible} of ${reports.length} scans`;
      reportTable.hidden = visible === 0;
      document.getElementById("report-no-match").hidden = visible !== 0;
    });
    box.querySelectorAll("[data-pdf-id]").forEach((btn) => {
      btn.addEventListener("click", () => exportWithFeedback(btn, document.getElementById("history-export-status"), btn.dataset.pdfId, btn.hasAttribute("data-full")));
    });
  }

  C.refreshReportsBadge = refreshReportsBadge;
  C.downloadPdfForReportId = downloadPdfForReportId;
  C.exportWithFeedback = exportWithFeedback;
  C.loadReportsList = loadReportsList;
})();
(function () {
  "use strict";
  const C = window.__TT_CORE;
  const { esc } = C;

  async function loadBenchmarksView() {
    const root = document.getElementById("benchmarks-content-root");
    if (root.dataset.loaded || root.getAttribute("aria-busy") === "true") return;
    root.setAttribute("aria-busy", "true");
    root.dataset.loadState = "loading";
    root.innerHTML = '<p role="status">Loading saved research evidence…</p>';
    try {
      await renderBenchmarks(root);
      root.dataset.loadState = root.dataset.loaded ? "ready" : "empty";
    } catch {
      root.dataset.loadState = "error";
      root.innerHTML = '<p role="alert">Research evidence could not be loaded.</p><button class="btn btn-outline" type="button">Try again</button>';
      root.querySelector("button").addEventListener("click", loadBenchmarksView);
    } finally {
      root.setAttribute("aria-busy", "false");
    }
  }

  async function renderBenchmarks(root) {
    const res = await fetch("/api/benchmarks", {signal: AbortSignal.timeout(15000)});
    if (!res.ok) throw new Error("Research evidence unavailable");
    const data = await res.json();
    const v50 = data.v50;
    if (!v50 || !v50.stage1_mega_75k) {
      root.innerHTML = '<p role="status">No benchmark receipt is available.</p><button class="btn btn-outline" type="button">Refresh evidence</button>';
      root.querySelector("button").addEventListener("click", loadBenchmarksView);
      return;
    }
    const s1 = v50.stage1_mega_75k;
    const models = Object.entries(s1.models || {}).sort(
      (a, b) => (b[1].thresholds["0.55"].overall.auroc || 0) - (a[1].thresholds["0.55"].overall.auroc || 0)
    );
    const metric = (value, digits=2, percent=false) => Number.isFinite(value)
      ? (value * (percent ? 100 : 1)).toFixed(digits) + (percent ? "%" : "") : "Not evaluated";
    let html = `<section id="lab-datasets"><h2>Dataset explorer</h2>
      <p>Development manifests. Candidate rights flags require source-level verification.</p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Policy</th><th>Documents</th><th>Partitions</th><th>Matched pairs</th><th>Clusters</th></tr></thead><tbody>
      ${(data.datasets || []).map(d => `<tr><td>${esc(d.source_policy_version)}</td><td>${d.n_records.toLocaleString()}</td><td>${Object.entries(d.partitions).map(([name,n])=>`${esc(name)} ${n.toLocaleString()}`).join(" · ")}</td><td>${d.n_pairs.toLocaleString()}</td><td>${d.n_clusters.toLocaleString()}</td></tr>`).join("")}</tbody></table></div></section>
      <section id="lab-models"><h2>Local model registry</h2><p>Stylometric dimensions · V3.8 ${esc(data.style_dimensions?.v38 ?? "Unavailable")} · V5.0 ${esc(data.style_dimensions?.v50 ?? "Unavailable")}. Lexical and encoder dimensions are separate.</p>
      <ul>${C.state.engines.map(m=>`<li><strong>${esc(window.TTProduct.modelName(m.id))}</strong> <span class="muted">${m.experimental ? "Experimental" : "Production default"}</span><details><summary>Model details</summary><dl><dt>Runtime identifier</dt><dd><code>${esc(m.id)}</code></dd><dt>Availability</dt><dd>Local runtime available</dd><dt>Operating modes</dt><dd></dd></dl><ul>${m.modes.map(mode=>`<li>${esc(mode.label)}</li>`).join("")}</ul></details></li>`).join("")}</ul></section>
      <section id="lab-features"><h2>Feature explorer</h2>
      <p>Handcrafted coordinates in model order. Diagnostic measurements, where available, describe a development model using these coordinates.</p>
      <label for="feature-search">Filter by feature or category</label>
      <input id="feature-search" class="input-ctrl" type="search">
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Coordinate</th><th>Definition</th><th>Block</th><th>Implementation</th></tr></thead>
      <tbody>${(data.features || []).map(f=>`<tr data-feature><td>${f.index}</td><td>${esc(f.definition)}</td><td>${esc(f.category)}</td><td><code>${esc(f.implementation)}</code></td></tr>`).join("")}</tbody></table></div></section>
      <section id="lab-arena"><h2>Model arena</h2><p>Development validation estimates. Independent deployment performance has not been established.</p></section>
      <h3>Multi-domain development validation</h3>
      <p>${s1.n_val.toLocaleString()} validation documents · ${s1.n_train.toLocaleString()} training documents.</p>
      <label for="arena-cutoff">Saved AI score cutoff</label>
      <select id="arena-cutoff" class="select-ctrl"><option value="0.55">0.55</option><option value="0.85">0.85</option></select>
      <div class="data-table-wrap"><table class="data-table">
      <thead><tr><th>Architecture</th><th>AUROC</th><th>AUPRC</th><th>AI recall</th><th>Human FPR</th><th>Human FP</th><th>Abstention</th></tr></thead>
      <tbody id="arena-rows"></tbody></table></div>`;

    if (v50.stage2_neural_arena && v50.stage2_neural_arena.models) {
      const s2m = Object.entries(v50.stage2_neural_arena.models).sort(
        (a, b) => (b[1].thresholds["0.55"].overall.auroc || 0) - (a[1].thresholds["0.55"].overall.auroc || 0)
      );
      html += `<h3>Neural Contextual &amp; 4-Channel Hybrid Arena (${v50.stage2_neural_arena.n_val.toLocaleString()} Held-Out Docs)</h3>
        <div class="data-table-wrap"><table class="data-table">
        <thead><tr><th>Architecture</th><th>AUROC</th><th>AI Recall @0.55</th><th>Human FPR @0.55</th><th>Wall Time</th></tr></thead>
        <tbody>${s2m.map(([n, m]) => {
          const ov = m.thresholds["0.55"].overall;
          return `<tr><td>${esc(window.TTProduct.modelName(n))}</td><td>${metric(ov.auroc,4)}</td><td>${metric(ov.ai_recall,2,true)}</td><td>${metric(ov.human_fpr,2,true)}</td><td>${m.wall_seconds}s</td></tr>`;
        }).join("")}</tbody></table></div>`;
    }

    if (v50.stage3_lodo_and_logo) {
      const lodo = v50.stage3_lodo_and_logo.lodo_by_register || {};
      const logo = v50.stage3_lodo_and_logo.logo_unseen_families || {};
      html += `<h3 id="lab-generalization" style="margin-top:1.5rem;">3. Cross-Domain Generalization (Leave-One-Macro-Register-Out LODO)</h3>
        <div class="data-table-wrap"><table class="data-table">
        <thead><tr><th>Unseen Held-Out Register</th><th>Docs</th><th>Uncalibrated TF-IDF FPR</th><th>V5.0 Concordance FPR</th><th>V5.0 AI Recall</th><th>V5.0 AUROC</th></tr></thead>
        <tbody>${Object.entries(lodo).map(([reg, r]) => `<tr>
          <td><strong style="text-transform:capitalize;">${esc(reg)}</strong></td><td>${r.n_docs}</td>
          <td>${metric(r.tfidf_uncalibrated.human_fpr,2,true)}</td>
          <td style="font-weight:700;">${metric(r.v50_concordance_fast.human_fpr,2,true)}
          ${Number.isFinite(r.v50_concordance_fast.human_fpr) ? `<meter min="0" max="1" value="${r.v50_concordance_fast.human_fpr}" aria-label="${esc(reg)} human false-positive rate"></meter>` : ""}</td>
          <td>${metric(r.v50_concordance_fast.ai_recall,2,true)}</td>
          <td>${metric(r.v50_concordance_fast.auroc,4)}</td>
        </tr>`).join("")}</tbody></table></div>`;

      html += `<h3 style="margin-top:1.5rem;">4. Unseen Generator Family Transfer (Zero-Shot LOGO)</h3>
        <div class="data-table-wrap"><table class="data-table">
        <thead><tr><th>Held-Out Unseen Generator Family</th><th>Unseen AI Docs</th><th>AUROC</th><th>AI Recall @0.55</th><th>Human FPR @0.55</th></tr></thead>
        <tbody>${Object.entries(logo).map(([fam, r]) => `<tr>
          <td><strong>${esc(fam)}</strong></td><td>${r.n_unseen_ai}</td><td>${metric(r.auroc,4)}</td>
          <td>${metric(r.ai_recall_055,2,true)}</td><td>${metric(r.human_fpr_055,2,true)}</td>
        </tr>`).join("")}</tbody></table></div>`;
    }
    if (data.corpus_audit?.corpora) {
      html += `<section id="lab-governance"><h2>Provenance audit</h2><p>Missing identity and session fields limit independence claims.</p>${data.corpus_audit.corpora.map(c =>
        `<details><summary>${esc(c.manifest)}</summary><p>Observed cross-partition keys: ${Object.entries(c.cross_partition_keys).map(([k,v])=>`${esc(k)} ${v}`).join(" · ")}.</p><p>Missing metadata: ${Object.entries(c.missing_values).map(([k,v])=>`${esc(k)} ${v.toLocaleString()}`).join(" · ")}.</p>
        ${Object.entries(c.counts).map(([field, values])=>`<details><summary>${esc(field.replaceAll("_", " "))}</summary><ul>${Object.entries(values).map(([k,v])=>`<li>${esc(k)} · ${v.toLocaleString()}</li>`).join("")}</ul></details>`).join("")}</details>`).join("")}</section>`;
    }
    if (data.style_probe?.results) {
      html += `<section id="lab-ablation"><h2>Feature selection probe</h2><p>${esc(data.style_probe.scope)}</p><div class="data-table-wrap"><table class="data-table"><thead><tr><th>Configuration</th><th>Train AUROC</th><th>Validation AUROC</th><th>Human FPR</th><th>AI recall</th></tr></thead><tbody>
        ${data.style_probe.results.map(r=>`<tr><td>${esc(r.configuration || r.size)}</td><td>${metric(r.fit_auroc,4)}</td><td>${metric(r.val_auroc,4)}</td><td>${metric(r.human_fp.rate,2,true)}</td><td>${metric(r.ai_detected.rate,2,true)}</td></tr>`).join("")}</tbody></table></div></section>`;
    }
    root.innerHTML = html;
    window.TTProduct.mountLab(root, data, models);
    root.dataset.loaded = "true";
    const cutoff = document.getElementById("arena-cutoff");
    const updateArena = () => {
      document.getElementById("lab-arena").querySelectorAll("th[aria-sort]").forEach(cell => cell.removeAttribute("aria-sort"));
      document.getElementById("arena-rows").innerHTML = models.map(([name, model]) => {
        const ov = model.thresholds[cutoff.value].overall;
        const interval = ov.human_fpr_95_wilson;
        const ci = Array.isArray(interval)
          ? ` (95% CI ${metric(interval[0],2,true)}–${metric(interval[1],2,true)})` : "";
        return `<tr><td>${esc(window.TTProduct.modelName(name))}</td><td>${metric(ov.auroc,4)}</td><td>${metric(ov.auprc,4)}</td><td>${metric(ov.ai_recall,2,true)}</td><td>${metric(ov.human_fpr,2,true)}${ci}</td><td>${ov.false_positive_humans ?? "Not evaluated"}</td><td>${metric(ov.abstention,2,true)}</td></tr>`;
      }).join("");
    };
    cutoff.addEventListener("change", updateArena);
    updateArena();
    const search = document.getElementById("feature-search");
    search?.addEventListener("input", () => {
      const term = search.value.trim().toLowerCase();
      root.querySelectorAll("[data-feature]").forEach(row => {
        row.hidden = !row.textContent.toLowerCase().includes(term);
      });
    });
  }

  C.loadBenchmarksView = loadBenchmarksView;
})();


window.__TT_WIRE_MORE = function () {
  const C = window.__TT_CORE;
  const { state, esc } = C;

  const feedback = document.getElementById("coach-results-container");
  const coachJump = document.getElementById("coach-jump");
  const coachStatus = document.getElementById("coach-status");
  const coachEditor = document.getElementById("coach-textarea");
  const coachTerms = document.getElementById("coach-locked-input");
  let coachRevision = 0;
  const invalidateCoach = () => {
    coachRevision++;
    coachJump.hidden = true;
    feedback.className = "coach-empty";
    feedback.textContent = "Review this draft to see current feedback.";
    coachStatus.textContent = "";
  };
  coachEditor.addEventListener("input", invalidateCoach);
  coachTerms.addEventListener("input", invalidateCoach);
  document.getElementById("coach-from-editor").addEventListener("click", () => {
    const text = state.inputMode === "upload"
      ? document.getElementById("extract-preview").textContent : document.getElementById("scan-textarea").value;
    if (text.trim() && text !== coachEditor.value) {
      if (coachEditor.value.trim() && !window.confirm("Replace the Writing Coach draft with this document?")) return;
      coachEditor.value = text;
      coachEditor.dispatchEvent(new Event("input"));
    }
    C.switchView("coach");
    coachEditor.focus();
  });
  coachJump.addEventListener("click", () => { feedback.focus(); feedback.scrollIntoView({block: "start"}); });
  document.getElementById("coach-submit-btn").addEventListener("click", async event => {
    const button = event.currentTarget;
    if (button.disabled) return;
    button.disabled = true;
    coachJump.hidden = true;
    coachStatus.textContent = "Reviewing draft…";
    const editor = document.getElementById("coach-textarea");
    const txt = editor.value;
    const revision = coachRevision;
    const locked = coachTerms.value.split(",").map((s) => s.trim()).filter(Boolean);
    const box = document.getElementById("coach-results-container");
    let data;
    try {
      const res = await fetch("/api/coach", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: txt, locked_terms: locked }),
      });
      data = await res.json();
      if (!res.ok) throw new Error(data.error || "Draft review failed.");
      if (revision !== coachRevision || editor.value !== txt) return;
    } catch (error) {
      if (revision !== coachRevision) return;
      coachStatus.textContent = error.message === "Failed to fetch" ? "Could not reach TextTrace. Try again." : error.message;
      return;
    } finally {
      button.disabled = false;
    }
    box.className = "";
    coachStatus.textContent = "Feedback is ready.";
    coachJump.hidden = false;
    box.innerHTML = `<div class="coach-review-meta muted">${esc(data.mlx_status_note)} · ${data.paragraph_count} paragraph(s) analyzed</div>` +
      data.paragraphs.map((p, index) => `<section class="coach-paragraph" aria-labelledby="coach-paragraph-${index}">
        <h3 id="coach-paragraph-${index}">Paragraph ${p.index} <small>${p.words} words</small></h3>
        ${p.light_revision ? `<div class="coach-copyedit">
          <strong>Protected Light Copyedit</strong><p>${esc(p.light_revision)}</p><button class="btn btn-outline" type="button" data-apply-edit="${index}">Apply copyedit</button>
        </div>` : ""}
        ${p.findings.length ? `<ul style="margin:0;padding-left:1.15rem;font-size:0.84rem;color:var(--ink-soft);">
          ${p.findings.map((f) => `<li><code>${esc(f.passage)}</code> — ${esc(f.reason)} <em>(${esc(f.change)})</em></li>`).join("")}
        </ul>` : `<div style="font-size:0.84rem;color:var(--ink);">No heuristic issues flagged in this paragraph.</div>`}
      </section>`).join("");
    let searchStart = 0;
    const spans = data.paragraphs.map(p => {
      const start = txt.indexOf(p.original, searchStart);
      if (start >= 0) searchStart = start + p.original.length;
      return [start, searchStart];
    });
    box.querySelectorAll("[data-apply-edit]").forEach(button => {
      button.addEventListener("click", () => {
        const index = Number(button.dataset.applyEdit);
        const [start, end] = spans[index];
        if (editor.value !== txt || start < 0) {
          box.textContent = "The draft changed. Review the current draft for updated copyedits.";
          return;
        }
        editor.value = txt.slice(0, start) + data.paragraphs[index].light_revision + txt.slice(end);
        box.textContent = "Copyedit applied. Review the updated draft before making more changes.";
        editor.focus();
        editor.setSelectionRange(start, start + data.paragraphs[index].light_revision.length);
      });
    });
  });

  document.getElementById("sim-submit-btn").addEventListener("click", async event => {
    const button = event.currentTarget;
    if (button.disabled) return;
    const box = document.getElementById("sim-results-box");
    const fields = ["sim-doc-input", "sim-ref-input", "sim-ref-id"].map(id => document.getElementById(id));
    const values = fields.map(field => field.value);
    const [documentText, reference, referenceId] = values;
    button.disabled = true;
    box.textContent = "Checking the supplied reference…";
    let data;
    try {
      const res = await fetch("/api/similarity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({document: documentText, reference, reference_id: referenceId}),
      });
      data = await res.json();
      if (!res.ok) throw new Error(data.error || "Comparison failed.");
      if (fields.some((field, i) => field.value !== values[i])) {
        box.textContent = "The input changed. Run the comparison again.";
        return;
      }
    } catch (error) {
      box.textContent = error.message === "Failed to fetch" ? "Could not reach TextTrace. Try again." : error.message;
      return;
    } finally {
      button.disabled = false;
    }
    if (!data.hits.length) {
      box.innerHTML = `<p style="font-size:0.88rem;color:var(--ink);font-weight:600;">0 overlapping passages of ${data.minimum_words}+ words found against ${esc(data.reference_id)}.</p>`;
      return;
    }
    box.innerHTML = `<p style="font-size:0.88rem;font-weight:700;">${data.hit_count} matching passage(s) (&ge; ${data.minimum_words} words) · Reference: ${esc(data.reference_id)}</p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Words</th><th>Document Span</th><th>Matched Passage</th></tr></thead>
      <tbody>${data.hits.map((h) => `<tr><td>${h.words}</td><td>${h.document_start}–${h.document_end}</td><td style="white-space:normal;">${esc(h.document_passage)}</td></tr>`).join("")}</tbody></table></div>`;
  });

  document.getElementById("clear-session-all-btn").addEventListener("click", async event => {
    if (!window.confirm("Clear recent reports and document drafts from this local session?")) return;
    const button = event.currentTarget;
    const status = document.getElementById("settings-clear-msg");
    button.disabled = true;
    status.textContent = "Clearing session data…";
    try {
      const response = await fetch("/api/reports/clear", { method: "POST" });
      if (!response.ok) throw new Error("Clear failed");
    } catch {
      status.textContent = "Could not clear local reports. Try again.";
      return;
    } finally {
      button.disabled = false;
    }
    document.getElementById("clear-scan-btn").click();
    document.getElementById("scan-textarea").dispatchEvent(new Event("workspaceforget"));
    document.getElementById("reader-text").replaceChildren();
    state.lastBatch = null;
    document.getElementById("batch-files-input").value = "";
    document.getElementById("batch-files-input").dispatchEvent(new Event("change"));
    document.getElementById("batch-results-box").style.display = "none";
    for (const id of ["coach-results-container", "sim-results-box", "reports-list-container"]) {
      document.getElementById(id).replaceChildren();
    }
    feedback.className = "coach-empty";
    feedback.innerHTML = "<p>Review a draft to see suggestions grouped by paragraph.</p>";
    coachRevision++;
    coachEditor.value = "";
    coachTerms.value = "";
    document.getElementById("coach-jump").hidden = true;
    document.getElementById("coach-status").textContent = "";
    document.getElementById("sim-ref-id").value = "";
    document.getElementById("sim-doc-input").value = "";
    document.getElementById("sim-ref-input").value = "";
    document.getElementById("reports-count-badge").textContent = "0";
    state.recentReports = [];
    status.textContent = "Local session reports and drafts cleared.";
  });
};

window.__TT_WIRE_TOOLS = function () {
  const C = window.__TT_CORE;
  const { state, esc, downloadBlob } = C;

  const bIn = document.getElementById("batch-files-input");
  const batchButton = document.getElementById("batch-submit-btn");
  const batchError = document.getElementById("batch-error-alert");
  const batchResults = document.getElementById("batch-results-box");
  const selectedFiles = () => Array.from(bIn.files || []);
  const batchProblem = files => {
    if (!files.length || files.length > 8) return "Select 1 to 8 TXT, DOCX, or PDF files.";
    if (files.reduce((size, file) => size + file.size, 0) > 16000000) return "The batch exceeds the 16 MB limit.";
    if (files.some(file => !/\.(txt|docx|pdf)$/i.test(file.name))) return "Choose only TXT, DOCX, or PDF files.";
    return "";
  };
  function updateBatchSelection() {
    const files = selectedFiles();
    const list = document.getElementById("batch-file-list");
    list.innerHTML = files.slice(0, 8).map(file =>
      `<li><span>${esc(file.name)}</span><small>${(file.size / 1000).toLocaleString(undefined, {maximumFractionDigits: 1})} KB</small></li>`
    ).join("");
    list.hidden = !files.length;
    document.getElementById("batch-caption").textContent = files.length
      ? `${files.length} ${files.length === 1 ? "file" : "files"} selected` : "No files selected.";
    const error = files.length ? batchProblem(files) : "";
    batchError.textContent = error;
    batchError.style.display = error ? "block" : "none";
    batchButton.disabled = !files.length || !!error;
    state.lastBatch = null;
    batchResults.style.display = "none";
  }
  const batchDropzone = bIn.closest(".upload-dropzone");
  batchDropzone.addEventListener("dragover", event => {
    event.preventDefault();
    if (!bIn.disabled) batchDropzone.classList.add("dragging");
  });
  batchDropzone.addEventListener("dragleave", () => batchDropzone.classList.remove("dragging"));
  batchDropzone.addEventListener("drop", event => {
    event.preventDefault();
    batchDropzone.classList.remove("dragging");
    if (bIn.disabled || !event.dataTransfer.files.length) return;
    bIn.files = event.dataTransfer.files;
    updateBatchSelection();
  });
  bIn.addEventListener("change", updateBatchSelection);
  updateBatchSelection();
  batchButton.addEventListener("click", async () => {
    if (batchButton.disabled) return;
    const files = selectedFiles();
    if (batchProblem(files)) return;
    batchError.style.display = "none";
    batchButton.disabled = bIn.disabled = true;
    batchButton.setAttribute("aria-busy", "true");
    batchButton.textContent = "Analyzing locally…";
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("engine", document.getElementById("global-engine-select").value);
    fd.append("mode", document.getElementById("global-mode-select").value);

    let data;
    try {
      const res = await fetch("/api/batch", { method: "POST", body: fd });
      data = await res.json();
      if (!res.ok) throw new Error(data.error || "Batch scan failed.");
    } catch (error) {
      batchError.textContent = error.message === "Failed to fetch" ? "Could not reach TextTrace. Try again." : error.message;
      batchError.style.display = "block";
      return;
    } finally {
      batchButton.disabled = bIn.disabled = false;
      batchButton.removeAttribute("aria-busy");
      batchButton.textContent = "Analyze files";
    }
    if (files.some((file, i) => selectedFiles()[i] !== file)) return;
    state.lastBatch = data;
    const analyzed = data.rows.filter(row => row.status === "Analyzed").length;
    document.getElementById("batch-result-summary").textContent =
      `${analyzed} of ${data.rows.length} files analyzed`;
    document.getElementById("batch-results-box").style.display = "block";
    document.getElementById("batch-table-wrap").innerHTML = `<table class="data-table">
      <thead><tr><th>File</th><th>Words</th><th>Model</th><th>Classification</th><th>Risk Score</th><th>Status</th><th>Details</th></tr></thead>
      <tbody>${data.rows.map((r) => `<tr>
        <td><strong>${esc(r.filename)}</strong></td>
        <td>${r.words != null ? r.words : "—"}</td>
        <td>${esc(r.model || "—")}</td>
        <td>${esc(r.classification || "—")}</td>
        <td>${typeof r.risk_score === "number" ? r.risk_score.toFixed(3) : "—"}</td>
        <td>${esc(r.status)}</td>
        <td>${esc(r.error || "OK")}</td>
      </tr>`).join("")}</tbody></table>`;
    await C.refreshReportsBadge();
  });

  document.getElementById("batch-csv-btn").addEventListener("click", () => {
    if (state.lastBatch) downloadBlob(state.lastBatch.csv, "texttrace-batch.csv", "text/csv");
  });
  document.getElementById("batch-json-btn").addEventListener("click", () => {
    if (state.lastBatch) downloadBlob(JSON.stringify(state.lastBatch.rows, null, 2), "texttrace-batch.json", "application/json");
  });
  if (window.__TT_WIRE_MORE) window.__TT_WIRE_MORE();
};

document.addEventListener("DOMContentLoaded", async () => {
  const C = window.__TT_CORE;
  const { SAMPLE_HUMAN, SAMPLE_AI, state, esc, countWords, downloadBlob, switchView, initEngines, syncModeSelector } = C;

  document.getElementById("main-views-root").innerHTML = window.TT_VIEWS_HTML;

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  document.querySelectorAll("[data-goto]").forEach((el) => {
    el.addEventListener("click", () => switchView(el.dataset.goto));
  });
  document.getElementById("mobile-menu-toggle").addEventListener("click", () => {
    window.TTProduct.setNavigation(!document.getElementById("sidebar").classList.contains("open"));
  });
  document.getElementById("global-engine-select").addEventListener("change", syncModeSelector);
  document.getElementById("global-mode-select").addEventListener("change", () => window.TTProduct.engineSummary());

  const scanArea = document.getElementById("scan-textarea");
  window.TTWorkspace.editor();
  window.TTWorkspace.layout();
  const fileIn = document.getElementById("single-file-input");
  const removeUpload = document.getElementById("remove-upload");
  removeUpload.addEventListener("click", () => {
    fileIn.value = "";
    fileIn.dispatchEvent(new Event("change"));
    fileIn.focus();
  });
  const title = document.getElementById("document-title");
  let automaticTitle = "";
  const extraModels = () => [...document.querySelectorAll("#extra-comparison-models input:checked")].map(el=>el.value);
  let scanned = null, documentGeneration = 0, failedInput = null;
  const errBox = document.getElementById("scan-error-alert");
  const sameInput = (a, b) => a.every((value, i) => value === b[i]);
  const toggle = document.getElementById("research-mode-toggle");
  function setResearchMode(enabled) {
    state.researchMode = enabled;
    document.documentElement.dataset.research = String(enabled);
    toggle.checked = enabled;
    if (!enabled) resetIncompatibleResult();
    window.TTWorkspace.selectTab("assessment");
    updateState();
    if (state.currentView === "reports") C.loadReportsList();
  }
  function resetIncompatibleResult() {
    if (state.latestReport && state.latestReport.engine !== "v2_cpu") {
      state.latestReport = null;
      scanned = null;
      document.getElementById("result-filled-state").style.display = "none";
      document.getElementById("result-export-status").textContent = "";
      document.getElementById("result-empty-state").style.display = "flex";
    }
  }
  toggle.addEventListener("change", () => {
    documentGeneration++;
    setResearchMode(toggle.checked);
  });
  const analysisOptions = () => state.researchMode ? [
    document.getElementById("global-engine-select").value, document.getElementById("global-mode-select").value,
    document.getElementById("compare-engine-select").value, extraModels(),
  ] : ["v2_cpu", "default", "", []];
  const inputs = () => [state.inputMode, state.inputMode === "upload" ? fileIn.files?.[0] : scanArea.value,
    title.value, ...analysisOptions().map(value => Array.isArray(value) ? value.join(",") : value)];
  function updateState() {
    const current = inputs();
    if (failedInput && !sameInput(failedInput, current)) {
      errBox.hidden = true;
      failedInput = null;
    }
    const dirty = scanned && !sameInput(scanned, current);
    document.getElementById("snapshot-notice").hidden = !dirty;
    const sub = document.getElementById("analyze-submit-btn");
    if (sub.disabled) return;
    document.getElementById("scan-state").textContent = dirty ? "Draft or settings changed" : scanned ? "Analysis current" : "Ready to scan";
    sub.textContent = scanned ? "Re-scan" : "Analyze document";
  }
  const updateCounter = () => {
    const txt = state.inputMode === "upload" ? document.getElementById("extract-preview").textContent : scanArea.value;
    const w = countWords(txt);
    document.getElementById("word-counter-text").textContent =
      `${w.toLocaleString()} words · ${txt.length.toLocaleString()} characters`;
    document.getElementById("scan-footer-count").textContent = document.getElementById("word-counter-text").textContent;
    updateState();
  };
  scanArea.addEventListener("input", updateCounter);
  scanArea.addEventListener("workspacechange", updateCounter);
  title.addEventListener("input",updateState);
  for (const id of ["global-engine-select","global-mode-select","compare-engine-select","extra-comparison-models"]) {
    document.getElementById(id).addEventListener("change",updateState);
  }
  updateCounter();

  document.getElementById("tab-paste-btn").addEventListener("click", () => {
    state.inputMode = "paste";
    document.getElementById("tab-paste-btn").setAttribute("aria-pressed", "true");
    document.getElementById("tab-upload-btn").setAttribute("aria-pressed", "false");
    document.getElementById("tab-paste-btn").classList.add("active");
    document.getElementById("tab-upload-btn").classList.remove("active");
    document.getElementById("input-paste-pane").style.display = "block";
    document.getElementById("input-upload-pane").style.display = "none";
    updateCounter();
  });
  document.getElementById("tab-upload-btn").addEventListener("click", () => {
    state.inputMode = "upload";
    document.getElementById("tab-upload-btn").setAttribute("aria-pressed", "true");
    document.getElementById("tab-paste-btn").setAttribute("aria-pressed", "false");
    document.getElementById("tab-upload-btn").classList.add("active");
    document.getElementById("tab-paste-btn").classList.remove("active");
    document.getElementById("input-upload-pane").style.display = "block";
    document.getElementById("input-paste-pane").style.display = "none";
    updateCounter();
  });

  const dropzone = fileIn.closest(".upload-dropzone");
  dropzone.addEventListener("dragover", event => {
    event.preventDefault();
    dropzone.classList.add("dragging");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragging"));
  dropzone.addEventListener("drop", event => {
    event.preventDefault();
    dropzone.classList.remove("dragging");
    const files = event.dataTransfer.files;
    if (files.length !== 1) {
      document.getElementById("selected-file-caption").textContent = "Drop one document at a time.";
      return;
    }
    fileIn.files = files;
    fileIn.dispatchEvent(new Event("change"));
  });
  fileIn.addEventListener("change", async () => {
    const f = fileIn.files?.[0];
    const panel = document.getElementById("extract-preview-panel");
    const caption = document.getElementById("selected-file-caption");
    panel.hidden = true;
    panel.open = false;
    document.getElementById("extract-preview").textContent = "";
    removeUpload.hidden = !f;
    caption.textContent = f ? `Preparing ${f.name}…` : "";
    if (!f && automaticTitle && title.value === automaticTitle) title.value = "";
    if (!f) automaticTitle = "";
    updateCounter();
    if (!f) return;
    if (f.size > 4000000) { caption.textContent = "This file exceeds the 4 MB limit."; return; }
    try {
      const form = new FormData();
      form.append("file", f);
      const res = await fetch("/api/extract", {method: "POST", body: form});
      const body = await res.json();
      if (fileIn.files?.[0] !== f) return;
      if (!res.ok) throw new Error(body.error || "Extraction failed.");
      document.getElementById("extract-preview").textContent = body.text;
      const warnings = body.extraction?.warnings || [];
      document.getElementById("extract-notes").textContent = Array.isArray(warnings) ? warnings.join(" ") : "";
      caption.textContent = `${f.name} · ${body.words.toLocaleString()} extracted words`;
      panel.hidden = false;
      if (!title.value || title.value === automaticTitle) {
        title.value = f.name.slice(0, title.maxLength);
        automaticTitle = title.value;
      }
      updateCounter();
      document.dispatchEvent(new Event("nextsourcechange"));
    } catch (e) {
      if (fileIn.files?.[0] === f) caption.textContent = e.message;
    }
  });
  document.getElementById("sample-human-btn").addEventListener("click", () => { scanArea.value = SAMPLE_HUMAN; updateCounter(); });
  document.getElementById("sample-ai-btn").addEventListener("click", () => { scanArea.value = SAMPLE_AI; updateCounter(); });
  document.getElementById("clear-scan-btn").addEventListener("click", () => {
    scanArea.value = "";
    fileIn.value = "";
    removeUpload.hidden = true;
    document.getElementById("extract-preview-panel").hidden = true;
    document.getElementById("extract-preview").textContent = "";
    state.latestReport = null;
    scanned = null;
    documentGeneration++;
    title.value = "";
    automaticTitle = "";
    failedInput = null;
    document.getElementById("latency-pill").hidden = true;
    document.getElementById("selected-file-caption").textContent = "";
    document.getElementById("scan-error-alert").hidden = true;
    document.getElementById("result-filled-state").style.display = "none";
    document.getElementById("result-empty-state").style.display = "flex";
    updateCounter();
  });

  document.querySelectorAll("[data-res-tab]").forEach(btn => {
    btn.addEventListener("click", () => window.TTWorkspace.selectTab(btn.dataset.resTab));
  });

  const subBtn = document.getElementById("analyze-submit-btn");
  subBtn.addEventListener("click", async () => {
    if (subBtn.disabled) return;
    errBox.hidden = true;
    failedInput = null;
    const [engine, mode, compare, additional] = analysisOptions();
    if (new Set([compare, ...additional].filter(model=>model && model !== engine)).size > 3) {
      failedInput = inputs();
      errBox.textContent = "Choose up to three comparison models.";
      errBox.hidden = false;
      return;
    }
    const started = inputs();
    const generation = documentGeneration;
    subBtn.disabled = true;
    subBtn.textContent = "Analyzing locally…";
    subBtn.setAttribute("aria-busy", "true");
    const signal = AbortSignal.timeout(120000);
    try {
      let res;
      if (state.inputMode === "upload") {
        const f = fileIn.files && fileIn.files[0];
        if (!f) throw new Error("Choose a TXT, DOCX, or PDF file first.");
        const fd = new FormData();
        fd.append("file", f);
        fd.append("engine", engine);
        fd.append("mode", mode);
        if (compare) fd.append("compare_engine", compare);
        additional.forEach(model=>fd.append("comparison_engines",model));
        if (state.researchMode) fd.append("document_features","true");
        res = await fetch("/api/analyze", { method: "POST", body: fd, signal });
      } else {
        res = await fetch("/api/analyze", {
          method: "POST", signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: scanArea.value, document_name: title.value.trim() || "Untitled document", engine, mode, compare_engine: compare, comparison_engines: additional, document_features: state.researchMode }),
        });
      }
      const payload = await res.json();
      if (!res.ok) {
        const error = payload.error;
        throw new Error(!state.researchMode && error?.startsWith("Inference failed:")
          ? "The scan could not finish. Try again." : error || "The scan could not finish.");
      }
      if (generation !== documentGeneration) return;
      scanned = started;
      document.getElementById("result-export-status").textContent = "";
      C.renderAnalysisReport(payload);
      window.TTProduct.renderComparison(payload);
      window.TTWorkspace.selectTab("assessment");
      if (window.TTWorkspace.narrow.matches) window.TTWorkspace.setCollapsed(false);
      await C.refreshReportsBadge().catch(() => {});
    } catch (err) {
      if (generation === documentGeneration && sameInput(started, inputs())) {
        failedInput = started;
        errBox.textContent = err.name === "TimeoutError" ? "TextTrace did not reply within two minutes. Your document is still here. Try again shortly." : err.message;
        errBox.hidden = false;
      }
    } finally {
      subBtn.disabled = false;
      updateState();
      subBtn.removeAttribute("aria-busy");
    }
  });

  document.getElementById("download-pdf-btn").addEventListener("click", event => {
    if (state.latestReport) C.exportWithFeedback(event.currentTarget, document.getElementById("result-export-status"), state.latestReport.report_id, false);
  });
  document.getElementById("download-full-btn").addEventListener("click", event => {
    if (state.latestReport) C.exportWithFeedback(event.currentTarget, document.getElementById("result-export-status"), state.latestReport.report_id, true);
  });
  document.getElementById("download-json-btn").addEventListener("click", () => {
    if (state.researchMode && state.latestReport) {
      downloadBlob(JSON.stringify(state.latestReport, null, 2), "texttrace-analysis.json", "application/json");
    }
  });

  if (window.__TT_WIRE_TOOLS) window.__TT_WIRE_TOOLS();
  const theme = document.getElementById("theme-choice");
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const applyTheme = () => {
    document.documentElement.dataset.theme = theme.value === "system"
      ? (media.matches ? "dark" : "light") : theme.value;
  };
  try { theme.value = localStorage.getItem("texttrace-theme") || "system"; } catch {}
  theme.addEventListener("change", () => {
    applyTheme();
    try { localStorage.setItem("texttrace-theme", theme.value); } catch {}
  });
  media.addEventListener("change", applyTheme);
  applyTheme();
  setResearchMode(false);
  switchView("detector", "replace");
  window.addEventListener("popstate", event => switchView(event.state?.texttraceView || "detector", "none"));
  await initEngines();
  updateState();
  await C.refreshReportsBadge().catch(() => {});
});
