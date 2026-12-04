/* Shared UI behaviors, display labels and the Research Lab navigation. */
(() => {
  "use strict";
  const get = id => document.getElementById(id);
  const { esc, state, switchView } = window.__TT_CORE;
  const names = {
    v2_cpu: "V2 Classical CPU", v3_cpu: "V3 Lightweight CPU", v3_hybrid: "V3 Hybrid",
    v33_multigen: "V3.3 Multi-Generator", v37_guarded: "V3.7 Guarded",
    v38_guarded: "V3.8 Concordance", v50_fast: "V5 Concordance", v50_hybrid: "V5 Neural Hybrid",
    v50_concordance_fast: "V5 Concordance", tfidf_word_char: "Word + character TF-IDF",
    v50_rhythm_mlp: "V5 Rhythm MLP", v50_modernbert_res: "V5 ModernBERT residual",
    v50_distilroberta_res: "V5 DistilRoBERTa residual", length_only: "Length-only control",
    boilerplate_only: "Boilerplate control",

  };
  const modelName = id => names[id] || state.engines.find(e => e.id === id)?.name
    .replace(/\s*[·—–]\s*(Experimental|Production Default).*$/i, "") || id.replaceAll("_", " ");
  const icons = {
    home: "M3 10 12 3l9 7v10H3z M9 20v-6h6v6",
    search: "M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12zm5 11 6 6",
    file: "M5 3h10l4 4v14H5z M8 12h8m-8 4h8",
    stack: "M6 6h14v14H6z M3 16V3h13",
    pen: "m5 17-1 4 4-1L20 8l-3-3z M14 8l3 3",
    compare: "M4 8h16l-4-4m4 12H4l4 4",
    lab: "M9 3h6m-5 0v7L5 19q-1 2 2 2h10q3 0 2-2l-5-9V3M8 15h8",
    settings: "M4 6h16M4 12h16M4 18h16M8 3v6m8 0v6m-6 0v6",
    upload: "M12 16V4m-5 5 5-5 5 5M4 16v4h16v-4",
    more: "M5 12h.01M12 12h.01M19 12h.01",
    undo: "M8 5 3 10l5 5m-5-5h11a5 5 0 1 1 0 10h-3",
    redo: "m16 5 5 5-5 5m5-5H10a5 5 0 1 0 0 10h3",
    report: "M5 3h14v18H5z M9 16v-3m3 3V8m3 8v-5",
    review: "M8 3h8l1 3h3v15H4V6h3z M8 13l2 2 5-5",
    panels: "M3 5h18v14H3z M9 5v14 m7-10-3 3 3 3",
  };
  const modeName = mode => ({default:"Default", balanced:"Balanced", conservative:"Conservative",
    sensitive:"Sensitive", commercial_cleared:"Rights-screened research"})[mode.id] || mode.label;
  const narrow = window.matchMedia("(max-width:900px)");

  function setNavigation(open) {
    const sidebar = get("sidebar");
    const active = narrow.matches && open;
    const trigger = state.currentView === "detector" ? get("scan-navigation") : get("mobile-menu-toggle");
    if (!active && narrow.matches && sidebar.contains(document.activeElement)) trigger?.focus();
    sidebar.classList.toggle("open", active);
    sidebar.inert = narrow.matches && !active;
    get("nav-scrim").hidden = !active;
    get("mobile-menu-toggle").setAttribute("aria-expanded", String(active));
    if (active) sidebar.querySelector(".nav-btn.active, .nav-btn").focus();
    get("scan-navigation")?.setAttribute("aria-expanded", String(active && state.currentView === "detector"));
  }

  function engineSummary() {
    const select = get("global-engine-select");
    if (get("engine-summary") && select?.value) {
      const engine = state.engines.find(item => item.id === select.value);
      const mode = engine?.modes.find(item => item.id === get("global-mode-select").value);
      get("engine-summary").textContent = modelName(select.value);
      get("mode-description").textContent = mode?.label || "";
    }
  }

  function renderComparison(report) {
    const panel = get("result-comparison");
    const comparisons = report.comparisons || (report.comparison ? [report.comparison] : []);
    if (!comparisons.length) {
      panel.textContent = report.comparison_error || "Choose a comparison engine in Analysis settings, then scan the document.";
      return;
    }
    const summarize = (item, role) => {
      const score = Number.isFinite(item.model_risk_score) ? item.model_risk_score.toFixed(3) : "—";
      const ms = Number.isFinite(item.latency_ms) ? `${item.latency_ms} ms` : "—";
      return `<tr><th scope="row">${esc(modelName(item.engine || ""))}<small>${role} · ${esc(item.operating_mode || "Default")}</small></th><td>${esc(item.result)}</td><td>${score}</td><td>${ms}</td></tr>`;
    };
    const agree = comparisons.every(second => second.result === report.result);
    panel.innerHTML = `<p>${agree ? "Same document verdict" : "Different document verdicts"} · Model scores use different scales.</p>
      <div class="data-table-wrap workspace-comparison" role="region" aria-label="Model comparison table" tabindex="0"><table class="data-table"><thead><tr><th>Model</th><th>Verdict</th><th>Risk score</th><th>Runtime</th></tr></thead><tbody>${summarize(report,"Primary")}${comparisons.map(second=>summarize(second,"Comparison")).join("")}</tbody></table></div>
      ${report.comparison_error ? `<p>${esc(report.comparison_error)}</p>` : ""}`;
  }

  const sections = [
    ["overview","Research overview"], ["datasets","Dataset explorer"], ["models","Model registry"],
    ["features","Feature explorer"], ["arena","Model arena"], ["calibration","Calibration lab"],
    ["generalization","Generalization"], ["ablation","Ablation studies"], ["experiments","Experiment tracker"],
    ["training","Training monitor"], ["governance","Data governance"], ["journal","Research journal"],
  ];
  const pct = value => Number.isFinite(value) ? `${(value * 100).toFixed(2)}%` : "Unavailable";
  function sortableTables(panel) {
    for (const table of panel.querySelectorAll("table.data-table:not([data-sortable])")) {
      if (table.tHead?.rows.length !== 1 || table.tBodies.length !== 1) continue;
      const heads = [...table.tHead.rows[0].cells];
      if (heads.some(cell => cell.colSpan !== 1)) continue;
      table.dataset.sortable = "true";
      heads.forEach((header, index) => {
        const label = header.textContent.trim();
        if (!label) return;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "table-sort";
        button.textContent = label;
        button.title = `Sort by ${label}`;
        button.setAttribute("aria-label", `Sort by ${label}`);
        header.scope = "col";
        header.replaceChildren(button);
        button.addEventListener("click", () => {
          const body = table.tBodies[0];
          const rows = [...body.rows];
          if (!rows.length || rows.some(row => row.cells.length !== heads.length)) return;
          const ascending = header.getAttribute("aria-sort") !== "ascending";
          heads.forEach(cell => cell.removeAttribute("aria-sort"));
          header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
          const value = row => row.cells[index].dataset.sortValue ?? row.cells[index].textContent.trim();
          rows.sort((a, b) => {
            const left = value(a), right = value(b);
            const unavailable = text => /^(?:Unavailable|—|–|-)$/i.test(text);
            if (unavailable(left) !== unavailable(right)) return unavailable(left) ? 1 : -1;
            const scalar = /^([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?:\s*(s|ms|%))?$/;
            const l = left.match(scalar), r = right.match(scalar);
            const order = l && r && l[2] === r[2]
              ? Number(l[1].replaceAll(",", "")) - Number(r[1].replaceAll(",", ""))
              : left.localeCompare(right, undefined, {numeric:true, sensitivity:"base"});
            return (ascending ? 1 : -1) * order;
          });
          body.append(...rows);
        });
      });
    }
  }
  function mountLab(root, data, models) {
    const heading = get("lab-generalization");
    const arena = get("lab-arena");
    for (let item = arena.nextElementSibling; item && item !== heading && item.tagName !== "SECTION";) {
      const next = item.nextElementSibling;
      arena.append(item);
      item = next;
    }
    if (heading) {
      const section = document.createElement("section");
      heading.before(section);
      for (let item = heading; item && item.tagName !== "SECTION";) {
        const next = item.nextElementSibling;
        section.append(item);
        item = next;
      }
      heading.id = "lab-generalization-title";
      section.id = "lab-generalization";
    }
    const panel = (key, title, content) => {
      if (get(`lab-${key}`)) return;
      const section = document.createElement("section");
      section.id = `lab-${key}`;
      section.innerHTML = `<h2>${title}</h2>${content}`;
      root.append(section);
    };
    const saved = data.v50?.stage1_mega_75k?.models?.v50_concordance_fast;
    const condition = saved?.thresholds?.["0.55"]?.overall;
    const essay = data.v50?.stage3_lodo_and_logo?.lodo_by_register?.essays;
    const validationCount = data.v50?.stage1_mega_75k?.n_val;
    const validationInterval = condition?.human_fpr_95_wilson;
    const count = value => Number.isFinite(value) ? `${value.toLocaleString()} documents` : "Document count unavailable";
    panel("overview","Research overview",`<p>Explore local model evidence by cohort. Development results and transfer tests answer different questions.</p>
      <div class="lab-cohorts"><section><h3>Development validation</h3><small>${count(validationCount)}</small><div class="lab-metrics"><div><small>AI recall</small><strong>${pct(condition?.ai_recall)}</strong></div><div><small>Human false-positive rate</small><strong>${pct(condition?.human_fpr)}</strong>
        <small>${Array.isArray(validationInterval) && validationInterval.length === 2
          ? `95% interval ${pct(validationInterval[0])} to ${pct(validationInterval[1])}` : "Interval unavailable"}</small></div></div></section>
        <section><h3>Held-out essay diagnostic</h3><small>${count(essay?.n_docs)}</small><div class="lab-metrics"><div><small>Human false-positive rate</small><strong>${pct(essay?.v50_concordance_fast?.human_fpr)}</strong><small>Interval not reported here</small></div></div></section></div>
      <p>V5 Concordance · AI threshold 0.55. Review generalization before interpreting a result for an unfamiliar document.</p>`);
    const calibration = saved?.thresholds;
    panel("calibration","Calibration lab", calibration
      ? `<p>Recorded V5 Concordance development operating points. Curves and per-document calibration data are unavailable here.</p>${Object.entries(calibration).map(([point, item])=>`<article class="lab-operating-point"><h3>AI cutoff ${esc(point)}</h3><dl><dt>AI recall</dt><dd>${pct(item.overall.ai_recall)}</dd><dt>Human false positives</dt><dd>${pct(item.overall.human_fpr)}</dd><dt>Abstention</dt><dd>${pct(item.overall.abstention)}</dd></dl></article>`).join("")}`
      : "<p>Saved operating points are unavailable.</p>");
    const observed = (value, interval) => `<td data-sort-value="${pct(value)}">${pct(value)}${interval?.length === 2
      ? `<small>95% interval ${pct(interval[0])}–${pct(interval[1])}</small>` : ""}</td>`;
    panel("experiments","Experiment tracker",`<p>Recorded development runs at AI cutoff 0.55. These are development diagnostics.</p>
      <div class="research-filter"><label for="experiment-search">Filter runs</label><input type="search" class="input-ctrl" id="experiment-search" placeholder="Model name"><span id="experiment-count" role="status"></span></div>
      <div class="data-table-wrap"><table class="data-table" id="lab-experiment-runs"><caption>Development validation · ${count(validationCount)}</caption>
      <thead><tr><th>Run</th><th>AI recall</th><th>Human FPR</th><th>Elapsed</th></tr></thead><tbody>${models.map(([name, run])=>{
        const point = run.thresholds?.["0.55"]?.overall;
        return `<tr><th scope="row">${esc(modelName(name))}</th>
          ${observed(point?.ai_recall, point?.ai_recall_95_wilson)}
          ${observed(point?.human_fpr, point?.human_fpr_95_wilson)}
          <td>${Number.isFinite(run.wall_seconds) ? run.wall_seconds.toFixed(1)+" s" : "Unavailable"}</td></tr>`;
      }).join("")}</tbody></table></div>`);
    const experimentSearch = get("experiment-search");
    const filterExperiments = () => {
      let matches = 0;
      const table = get("lab-experiment-runs");
      const query = experimentSearch.value.trim().toLowerCase();
      for (const row of table.tBodies[0].rows) {
        row.hidden = !row.cells[0].textContent.toLowerCase().includes(query);
        if (!row.hidden) matches++;
      }
      get("experiment-count").textContent = matches ? `${matches} runs` : "No runs match.";
    };
    experimentSearch.addEventListener("input", filterExperiments);
    filterExperiments();
    panel("training","Training monitor",`<p>The registered V5 offline scoring worker publishes a local stage receipt. The scheduler table covers approved development manifests.</p>
      <button type="button" class="btn btn-outline" id="refresh-run-progress">Refresh progress</button><p id="run-progress" role="status"></p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Run</th><th>Backend</th><th>Recorded state</th><th>Checkpoint</th><th>Updated</th></tr></thead><tbody id="training-runs"></tbody></table></div>
      <h3>Continuous research · V2</h3><p id="continuous-summary">No V2 controller receipt.</p><h3>Offline AutoML · local development runs</h3><p>Recorded worker telemetry and tuning results. Stale heartbeats are not live jobs. Production V2 remains unchanged.</p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Run</th><th>Recorded state</th><th>Attempts</th><th>Resources</th><th>Top tuning candidate</th><th>Updated</th></tr></thead><tbody id="automl-runs"></tbody></table></div>
      <p>Use the research CLI for pause, resume and controlled holdout evaluation.</p>`);
    async function refreshRunProgress() {
      const target = get("run-progress");
      const refresh = get("refresh-run-progress");
      if (refresh.disabled) return;
      refresh.disabled = true;
      target.textContent = "Loading saved job status…";
      try {
        const response = await fetch("/api/research/progress");
        if (!response.ok) throw new Error("Progress unavailable");
        const run = await response.json();
        get("lab-training").querySelectorAll("th[aria-sort]").forEach(cell => cell.removeAttribute("aria-sort"));
        const count = Number.isFinite(run.completed) && Number.isFinite(run.total) ? ` · ${run.completed}/${run.total} documents` : "";
        target.textContent = run.stage ? `${run.procedure} · ${run.stage}${count} · ${run.elapsed_seconds}s elapsed · Updated ${new Date(run.updated_utc).toLocaleString()}` : "No registered run receipt.";
        get("training-runs").innerHTML = run.runs.length ? run.runs.map(row => `<tr>
          <td><code>${esc(row.run)}</code></td><td>${esc(row.backend)}</td><td>${esc(row.status)}</td>
          <td>${Number.isFinite(row.completed_steps) ? `${row.completed_steps}/${row.total_steps}` : "Unavailable"}</td>
          <td>${esc(new Date(row.heartbeat_at || row.updated_at).toLocaleString())}</td></tr>`).join("") :
          '<tr><td colspan="5">No scheduler jobs available for these development manifests.</td></tr>';
        const continuous = run.continuous;
        get("continuous-summary").textContent = continuous ? `${continuous.state.replaceAll("_", " ")} · ${continuous.completed_batches}/${continuous.planned_batches} recorded batches · Windows receipts ${continuous.lan_complete}/${continuous.lan_jobs} complete · Quarantine downloads last poll: ${continuous.quarantine_downloads_last_poll ?? "Unavailable"}` : "No V2 controller receipt.";
        const auto = Array.isArray(run.autonomous) ? run.autonomous : [];
        const num = (v, unit) => Number.isFinite(v) ? `${v} ${unit}` : "Unavailable";
        get("automl-runs").innerHTML = auto.length ? auto.map(row => `<tr>
          <td><code>${esc(row.run)}</code></td><td>${esc(row.state)}${row.heartbeat_stale && row.state === "running" ? " · stale heartbeat" : ""}${row.reason ? `<small>${esc(row.reason.replaceAll("_", " "))}</small>` : ""}</td>
          <td>${num(row.attempted, "")} / ${num(row.planned, "")}<small>${num(row.completed, "completed")} · ${num(row.failed, "failed")}</small></td>
          <td>CPU ${num(row.cpu_percent, "%")}<small>RAM available ${num(row.ram_available_gb, "GB")} · Worker ${num(row.worker_rss_mib, "MiB")}</small><small>GPU ${num(row.gpu_temperature_c, "°C")} · Free VRAM ${num(row.gpu_free_mib, "MiB")}</small></td>
          <td>${esc(row.top_family || "Unavailable")}<small>Recall ${pct(row.top_tune_recall)} · FPR ${pct(row.top_tune_fpr)}</small></td>
          <td>${row.updated_at ? esc(new Date(row.updated_at).toLocaleString()) : "Unavailable"}</td></tr>`).join("") : '<tr><td colspan="6">No recorded offline AutoML runs. Start one through the research CLI.</td></tr>';
      } catch { target.textContent = "The run receipt could not be loaded."; }
      finally { refresh.disabled = false; }
    }
    get("refresh-run-progress").addEventListener("click", refreshRunProgress);
    panel("journal","Research journal", `<dl class="journal"><dt>Development benchmark</dt><dd>${esc(data.v50?.corpus_manifest_id || "Manifest unavailable")}</dd><dt>Corpus audit</dt><dd>${data.corpus_audit?.corpora?.length || 0} development cohorts recorded</dd><dt>Feature selection</dt><dd>${data.style_probe?.results?.length || 0} configurations evaluated</dd></dl>`);
    for (const [key, title] of sections) panel(key, title, "<p>Evidence is unavailable for this view.</p>");
    const nav = get("lab-navigation");
    const picker = get("lab-section-picker");
    const sectionSelect = get("lab-section-select");
    const categories = [
      ["Evidence", ["overview", "datasets", "generalization"]],
      ["Models", ["models", "features", "arena", "calibration"]],
      ["Experiments", ["ablation", "experiments", "training"]],
      ["Governance", ["governance", "journal"]],
    ];
    const labels = new Map(sections);
    sectionSelect.innerHTML = categories.map(([category, keys]) =>
      `<optgroup label="${category}">${keys.map(key => `<option value="${key}">${labels.get(key)}</option>`).join("")}</optgroup>`
    ).join("");
    picker.hidden = false;
    const makeTab = key => {
      const title = labels.get(key);
      const panel = get(`lab-${key}`);
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", `lab-tab-${key}`);
      panel.tabIndex = 0;
      return `<button type="button" role="tab" id="lab-tab-${key}" data-lab-view="${key}" aria-selected="false" aria-controls="${panel.id}" tabindex="-1">${title}</button>`;
    };
    nav.innerHTML = categories.map(([category, keys]) =>
      `<div class="lab-nav-group" role="group" aria-label="${category}"><span aria-hidden="true">${category}</span>${keys.map(makeTab).join("")}</div>`
    ).join("");
    const buttons = [...nav.querySelectorAll('[role="tab"]')];
    const select = key => {
      sectionSelect.value = key;
      if (key === "training") refreshRunProgress();
      sections.forEach(([id]) => { get(`lab-${id}`).hidden = id !== key; });
      sortableTables(get(`lab-${key}`));
      buttons.forEach(button => {
        const active = button.dataset.labView === key;
        button.setAttribute("aria-selected", String(active));
        button.tabIndex = active ? 0 : -1;
      });
    };
    sectionSelect.addEventListener("change", () => select(sectionSelect.value));
    nav.addEventListener("click", event => {
      const key = event.target.closest("[data-lab-view]")?.dataset.labView;
      if (key) select(key);
    });
    nav.addEventListener("keydown", event => {
      const index = buttons.indexOf(event.target);
      if (index < 0) return;
      const next = {Home: 0, End: buttons.length - 1,
        ArrowLeft: index - 1, ArrowUp: index - 1,
        ArrowRight: index + 1, ArrowDown: index + 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      buttons[(next + buttons.length) % buttons.length].focus();
    });
    select("overview");
    window.TTResearchCharts.mount(data.v53_research);
    window.TTResearchCharts.mountFrozenComparison(data.v55_floor_comparison || data.v54_frozen_comparison);
    const datasets = get("lab-datasets");
    const distributions = data.corpus_audit?.corpora || [];
    if (distributions.length) {
      const controls = document.createElement("div");
      controls.className = "dataset-controls";
      controls.innerHTML = `<label for="dataset-choice">Corpus</label><select id="dataset-choice" class="select-ctrl">${distributions.map((_,i)=>`<option value="${i}">${i === 0 ? "V5 mixed development" : "V5 rights-screened candidate"}</option>`).join("")}</select>
        <label for="dataset-field">Distribution</label><select id="dataset-field" class="select-ctrl"><option value="partition">Partition</option><option value="genre">Genre</option><option value="source_group">Source</option><option value="generator_family">Generator family</option><option value="rights_status">Rights status</option></select>`;
      const chart = document.createElement("div");
      chart.className = "dataset-chart";
      const draw = () => {
        const counts = distributions[Number(get("dataset-choice").value)].counts[get("dataset-field").value] || {};
        const entries = Object.entries(counts).sort((a,b)=>b[1]-a[1]);
        const max = entries[0]?.[1] || 1;
        chart.innerHTML = entries.map(([name,n])=>`<div><span>${esc(name)}</span><meter min="0" max="${max}" value="${n}" aria-label="${esc(name)}"></meter><strong>${n.toLocaleString()}</strong></div>`).join("");
      };
      datasets.append(controls, chart);
      controls.addEventListener("change", draw);
      draw();
    }
    const registry = get("lab-models");
    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = "Search local models";
    search.className = "input-ctrl";
    search.setAttribute("aria-label", "Search local models");
    const list = registry.querySelector(":scope > ul");
    list?.before(search);
    search.addEventListener("input", () => {
      for (const model of list.children) model.hidden = !model.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
    });
  }

  window.TTProduct = { engineSummary, renderComparison, mountLab, modelName, modeName, setNavigation };
  document.addEventListener("DOMContentLoaded", () => {
    narrow.addEventListener("change", () => setNavigation(false));
    get("nav-scrim").addEventListener("click", () => setNavigation(false));
    setNavigation(false);
    document.querySelectorAll("[data-icon]").forEach(node => {
      node.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[node.dataset.icon]}"/></svg>`;
    });
    get("try-demo").addEventListener("click", () => {
      switchView("detector");
      get("tab-paste-btn").click();
      get("sample-ai-btn").click();
      get("scan-textarea").focus();
    });
    get("open-config").addEventListener("click", () => get("scan-config").showModal());
    get("open-reader").addEventListener("click", () => {
      const text = state.inputMode === "upload" ? get("extract-preview").textContent : get("scan-textarea").value;
      get("reader-text").textContent = text || "Add a document to read it here.";
      get("reader").showModal();
    });
    document.querySelectorAll("[data-close-dialog]").forEach(button => button.addEventListener("click", () => get(button.dataset.closeDialog).close()));
    document.addEventListener("keydown", event => {
      const sidebar = get("sidebar");
      if (!sidebar.classList.contains("open") || document.querySelector("dialog[open]")) return;
      if (event.key === "Escape") {
        event.preventDefault();
        setNavigation(false);
        return;
      }
      if (event.key !== "Tab") return;
      const controls = [...sidebar.querySelectorAll("button:not([disabled]), a[href]")]
        .filter(control => control.getClientRects().length);
      const first = controls[0], last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    });
  });
})();
