/* Charts represent saved development statistics and never call inference. */
(() => {
  const byId = id => document.getElementById(id);
  const { esc } = window.__TT_CORE;
  const percent = n => Number.isFinite(n) ? `${(n*100).toFixed(2)}%` : "Unavailable";
  const plotX = value => 38 + value * 285;
  const plotY = value => 167 - value * 145;
  const figure = (title, points, x, y, {diagonal = false, trackOperatingPoint = false} = {}) => {
    const line = points.filter(p => p.every(Number.isFinite))
      .map(([xx,yy]) => `${plotX(xx)},${plotY(yy)}`).join(" ");
    return `<figure class="diagnostic-figure"><figcaption>${title}</figcaption><svg viewBox="0 0 355 205" role="img" aria-label="${title}, ${y} by ${x}">
      <path class="chart-gridlines" d="M38 94.5h285 M180.5 22v145"/>
      <path class="chart-axis" d="M38 22v145h285"/>
      ${diagonal ? '<path class="chart-reference" d="M38 167 323 22"/>' : ""}
      <polyline points="${line}" class="chart-series"/>
      ${trackOperatingPoint ? '<circle id="roc-operating-point" r="4.5" aria-hidden="true"/>' : ""}
      <text x="22" y="172">0</text><text x="22" y="27">1</text><text x="320" y="184">1</text>
      <text x="180.5" y="184" text-anchor="middle">0.5</text><text x="36" y="99" text-anchor="end">0.5</text>
      <text x="179" y="200" text-anchor="middle">${x}</text><text x="10" y="101" text-anchor="middle" transform="rotate(-90 10 101)">${y}</text>
      </svg></figure>`;
  };
  const selectMarkup = (id, values) => `<select class="select-ctrl" id="${id}">${values.map((label,i)=>`<option value="${i}">${esc(label)}</option>`).join("")}</select>`;

  function mountCatalog(catalog) {
    if (!catalog?.length) return;
    const panel = document.createElement("section");
    panel.className = "research-measurements";
    const labels = ["Source","Genre","Generator family","Partition","Rights","Label"];
    panel.innerHTML = `<h3>Browse development groups</h3>
      <p>Counts come from authorized development metadata. Records are grouped to keep document text and identifiers out of the browser.</p>
      <label for="browse-corpus">Corpus</label> ${selectMarkup("browse-corpus", ["Mixed development", "Rights-screened candidate"])}
      <label for="browse-search">Search groups</label>
      <input id="browse-search" class="input-ctrl" type="search">
      <div id="browse-filters" class="dataset-controls"></div>
      <p id="browse-count" aria-live="polite"></p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr>${labels.map(l=>`<th>${l}</th>`).join("")}<th>Docs</th></tr></thead><tbody id="browse-rows"></tbody></table></div>
      <div class="dataset-controls"><button id="browse-prev" class="btn btn-outline">Previous</button><button id="browse-next" class="btn btn-outline">Next</button></div>`;
    byId("lab-datasets").append(panel);
    const pageSize = 12;
    let page = 0;
    const current = () => catalog[Number(byId("browse-corpus").value)];
    const filterValues = (part, idx) => [...new Set(part.slices.map(row=>row[idx]))].sort();
    const filters = () => {
      const part = current();
      byId("browse-filters").innerHTML = [0,1,2,3,4].map(i=>`<label>${labels[i]}
        <select data-browse-index="${i}" class="select-ctrl"><option value="">All</option>${filterValues(part,i).map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join("")}</select></label>`).join("");
    };
    const draw = () => {
      const query = byId("browse-search").value.trim().toLowerCase();
      const selected = [...panel.querySelectorAll("[data-browse-index]")];
      const rows = current().slices.filter(row => (!query || row.slice(0,6).some(v=>v.toLowerCase().includes(query)))
        && selected.every(input=>!input.value || input.value === row[Number(input.dataset.browseIndex)]));
      const pages = Math.max(1,Math.ceil(rows.length/pageSize));
      page = Math.min(page, pages-1);
      byId("browse-rows").innerHTML = rows.slice(page*pageSize,(page+1)*pageSize)
        .map(row=>`<tr>${row.map(value=>`<td>${esc(value)}</td>`).join("")}</tr>`).join("")
        || '<tr><td colspan="7">No groups match these filters.</td></tr>';
      byId("browse-count").textContent = `${rows.length} groups · ${rows.reduce((sum,r)=>sum+r[6],0).toLocaleString()} documents · Page ${page+1} of ${pages}`;
      byId("browse-prev").disabled = page === 0;
      byId("browse-next").disabled = page+1 >= pages;
    };
    const reset = () => { page = 0; draw(); };
    byId("browse-corpus").addEventListener("change",()=>{ filters(); reset(); });
    byId("browse-search").addEventListener("input",reset);
    byId("browse-filters").addEventListener("change",reset);
    byId("browse-prev").addEventListener("click",()=>{page--;draw();});
    byId("browse-next").addEventListener("click",()=>{page++;draw();});
    filters(); draw();
  }

  function mount(data) {
    if (!data?.variants) return;
    mountCatalog(data.catalog);
    const variants = Object.entries(data.variants);
    const calibration = byId("lab-calibration");
    const section = document.createElement("section");
    section.className = "research-measurements";
    section.innerHTML = `<h3>Development score explorer</h3><p>${esc(data.scope)} Binary diagnostic heads. Exploring this slider does not set model or release cutoffs.</p>
      <label for="diagnostic-model">Feature configuration</label> ${selectMarkup("diagnostic-model",variants.map(([label])=>label))}
      <div class="slider-row"><label for="diagnostic-cutoff">AI score cutoff <output id="diagnostic-value">0.550</output></label>
      <input id="diagnostic-cutoff" type="range" min="0" max="1" step=".001" value=".55"></div>
      <div id="diagnostic-summary" aria-live="polite"></div><div class="diagnostic-grid" id="diagnostic-plots"></div><p class="chart-legend muted"><span aria-hidden="true"></span>Selected cutoff on the ROC curve</p>`;
    calibration.append(section);
    const model = byId("diagnostic-model"), slider = byId("diagnostic-cutoff");
    const update = (redraw) => {
      const [,r] = variants[Number(model.value)];
      const cutoff = Number(slider.value);
      const [,tp,fp] = r.points.findLast(p=>p[0]>=cutoff) || [1,0,0];
      byId("diagnostic-value").textContent = cutoff.toFixed(3);
      byId("diagnostic-summary").innerHTML = `<p>AI recall <strong>${percent(tp/r.ai)}</strong> · Human FPR <strong>${percent(fp/r.human)}</strong> · Precision <strong>${percent(tp/(tp+fp))}</strong></p>
        <dl class="diagnostic-counts"><div><dt>True positives</dt><dd>${tp}</dd></div><div><dt>False positives</dt><dd>${fp}</dd></div>
        <div><dt>True negatives</dt><dd>${r.human-fp}</dd></div><div><dt>False negatives</dt><dd>${r.ai-tp}</dd></div></dl>`;
      if (redraw) byId("diagnostic-plots").innerHTML =
        figure(`ROC · AUC ${r.auroc.toFixed(3)}`, [[0,0], ...r.points.map(([,t,f])=>[f/r.human,t/r.ai])], "Human FPR", "AI recall", {diagonal:true, trackOperatingPoint:true})
        + figure(`Precision–recall · AP ${r.auprc.toFixed(3)}`, [[0,1], ...r.points.map(([,t,f])=>[t/r.ai,t/(t+f)])], "AI recall", "Precision")
        + figure(`Reliability · ECE ${r.ece.toFixed(3)}, Brier ${r.brier.toFixed(3)}`, r.reliability, "Mean score", "Observed AI rate", {diagonal:true});
      const point = byId("roc-operating-point");
      const x = plotX(fp/r.human), y = plotY(tp/r.ai);
      point.toggleAttribute("hidden", !Number.isFinite(x) || !Number.isFinite(y));
      if (!point.hasAttribute("hidden")) {
        point.setAttribute("cx", x);
        point.setAttribute("cy", y);
      }
    };
    model.addEventListener("change", () => update(true));
    slider.addEventListener("input", () => update(false));
    update(true);

    const features = byId("lab-features");
    const notes = document.createElement("section");
    notes.innerHTML = `<h3>Measured coordinate diagnostics</h3>
      <p>Validation quartiles and permutation importance for the 65-coordinate diagnostic head. Importance uses four shuffles. Correlations use fit records only.</p>
      <label for="diagnostic-feature">Coordinate</label> ${selectMarkup("diagnostic-feature",data.features.map(r=>String(r.index)))}
      <div id="coordinate-evidence"></div>`;
    features.prepend(notes);
    const show = () => {
      const index = Number(byId("diagnostic-feature").value), row = data.features[index];
      const related = data.training_correlation[index].map((v,i)=>[i+1,v])
        .filter(([i,v])=>i!==row.index && Number.isFinite(v))
        .sort((a,b)=>Math.abs(b[1])-Math.abs(a[1])).slice(0,5);
      const quartiles = name => row.quartiles[name].map(v=>v.toFixed(3)).join(" / ");
      byId("coordinate-evidence").innerHTML = `<p>Human Q1 / median / Q3: <strong>${quartiles("human")}</strong> · AI: <strong>${quartiles("ai")}</strong></p>
        <p>Mean validation AUROC drop: <strong>${row.auc_drop_mean.toFixed(4)}</strong> (shuffle SD ${row.auc_drop_sd.toFixed(4)}).
        Strongest fit-set correlations: ${related.map(([i,v])=>`#${i}: ${v.toFixed(2)}`).join(", ") || "Unavailable"}.</p>`;
    };
    byId("diagnostic-feature").addEventListener("change", show);
    show();

    const experiments = byId("lab-experiments");
    const run = document.createElement("section");
    run.className = "research-measurements";
    run.innerHTML = `<h3>V5.3 stylometric diagnostics</h3><dl class="journal">
      <dt>Status</dt><dd>Completed</dd><dt>Recorded</dt><dd>${esc(new Date(data.created_utc).toLocaleString())}</dd>
      <dt>Elapsed</dt><dd>${data.elapsed_seconds} s</dd><dt>Corpus</dt><dd>${esc(data.manifest)}</dd>
      <dt>Fit / calibration / validation</dt><dd>${data.samples.train} / ${data.samples.calibration} / ${data.samples.val}</dd>
      </dl><details><summary>Configuration and reproduction</summary><p>Standardized logistic regression, fixed cluster-disjoint sample, and calibration-only cutoff selection. Four validation permutation shuffles.</p>
      <code>OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python v53_research.py</code></details>`;
    experiments.append(run);

    const generalization = byId("lab-generalization");
    const breakdown = variants[0][1].breakdown;
    if (breakdown) {
      const view = document.createElement("section");
      view.className = "research-measurements";
      view.innerHTML = `<h3>Diagnostic validation slices</h3><p>65-coordinate head at its calibration-selected cutoff. Groups with fewer than 10 examples for a class show counts only.</p><label for="diagnostic-group">Group by</label>
        <select id="diagnostic-group" class="select-ctrl"><option value="genre">Genre</option><option value="source_group">Source</option></select><div id="diagnostic-groups" class="data-table-wrap"></div>`;
      generalization.append(view);
      const redraw = () => {
        const rows = breakdown[byId("diagnostic-group").value];
        byId("diagnostic-groups").innerHTML = `<table class="data-table"><thead><tr><th>Group</th><th>Human FP / human</th><th>AI detected / AI</th></tr></thead><tbody>
          ${[...rows].sort((a,b)=>(b.human>=10 ? b.fp/b.human : -1)-(a.human>=10 ? a.fp/a.human : -1)).map(r=>`<tr><td>${esc(r.group)}</td><td>${r.fp} / ${r.human}${r.human>=10 ? ` · ${percent(r.fp/r.human)}` : ""}</td><td>${r.tp} / ${r.ai}${r.ai>=10 ? ` · ${percent(r.tp/r.ai)}` : ""}</td></tr>`).join("")}</tbody></table>`;
      };
      byId("diagnostic-group").addEventListener("change",redraw);
      redraw();
    }

    byId("lab-ablation").insertAdjacentHTML("beforeend",`<h3>Regularization and coordinate blocks</h3><p>Cutoffs selected on calibration data at a common 1% empirical human FPR target. Achieved FPR varies on validation.</p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Configuration</th><th>AUROC</th><th>AI recall</th><th>Human FPR</th></tr></thead>
      <tbody>${variants.map(([name,r])=>`<tr><td>${esc(name)}</td><td>${r.auroc.toFixed(3)}</td><td>${percent(r.tp/r.ai)}</td><td>${percent(r.fp/r.human)}</td></tr>`).join("")}</tbody></table></div>`);
  }

  function mountFrozenComparison(data) {
    if (!data?.models || !byId("lab-arena")) return;
    const panel = document.createElement("section");
    panel.className = "research-measurements";
    panel.innerHTML = `<h3>Frozen V5 transfer within development</h3><p>${esc(data.scope)} Cutoffs use ${data.calibration} calibration documents. The separate development-validation partition has ${data.validation} documents.</p>
      <label for="frozen-target">Maximum calibration human FPR</label>
      <select id="frozen-target" class="select-ctrl">${data.diagnostic_policy ? '<option value="0.001">0.1%</option><option value="0.005">0.5%</option>' : ""}<option value="0.01" selected>1%</option><option value="0.02">2%</option><option value="0.05">5%</option></select>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Frozen model</th><th>Cutoff</th><th>AI recall</th><th>Human FPR</th><th>Coverage</th></tr></thead><tbody id="frozen-results"></tbody></table></div>`;
    if (data.diagnostic_policy) {
      panel.insertAdjacentHTML("beforeend", `<label for="frozen-policy">Decision policy</label>
        <select id="frozen-policy" class="select-ctrl"><option value="floor">Recorded floor and abstention</option>
        <option value="binary">Empirical cutoff without floor (diagnostic)</option></select><p>${esc(data.diagnostic_policy)}</p>`);
      panel.querySelector("#frozen-policy").addEventListener("change", () => render());
    }
    const matched = Object.values(data.descriptive_matched_validation_fpr || {});
    if (matched.length) panel.insertAdjacentHTML("beforeend", `<details><summary>Ranking at the same observed development FPR</summary>
      <p>These rows describe the development scores at equal false-positive counts. They do not select operating thresholds.</p>
      <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Human FPR</th><th>Fast recall</th><th>Hybrid recall</th></tr></thead>
      <tbody>${matched.map(row=>`<tr><td>${row.human_fpr.count}/${row.human_fpr.n} · ${percent(row.human_fpr.rate)}</td>
        <td>${percent(row.models.fast.rate)}</td><td>${percent(row.models.hybrid.rate)}</td></tr>`).join("")}</tbody></table></div></details>`);
    const slices = data.validation_slices_at_1pct_calibration_target;
    if (slices) {
      panel.insertAdjacentHTML("beforeend", `<details><summary>Source and genre at the 1% calibration target</summary>
        <label for="frozen-slice">Group by</label>
        <select id="frozen-slice" class="select-ctrl"><option value="genre">Genre</option><option value="source_group">Source</option></select>
        <p>Counts are shown for every group. Small denominators limit interpretation.</p>
        <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Group</th><th>Fast human FPs</th><th>Fast AI hits</th><th>Hybrid human FPs</th><th>Hybrid AI hits</th></tr></thead><tbody id="frozen-slice-rows"></tbody></table></div>
        </details>`);
      const select = panel.querySelector("#frozen-slice");
      const draw = () => {
        const fast = slices.fast[select.value], hybrid = slices.hybrid[select.value];
        const count = rate => rate ? `${rate.count}/${rate.n}` : "Not evaluated";
        panel.querySelector("#frozen-slice-rows").innerHTML = Object.entries(fast).map(([name, result]) =>
          `<tr><th scope="row">${esc(name)}</th><td>${count(result.human_fpr)}</td><td>${count(result.ai_recall)}</td>
            <td>${count(hybrid[name]?.human_fpr)}</td><td>${count(hybrid[name]?.ai_recall)}</td></tr>`).join("");
      };
      select.addEventListener("change", draw);
      draw();
    }
    byId("lab-arena").append(panel);
    const render = () => {
      const target = byId("frozen-target").value;
      const metric = m => `${m.count}/${m.n} · ${percent(m.rate)} (95% CI ${m.ci95.map(percent).join("–")})`;
      byId("frozen-results").innerHTML = Object.entries(data.models).map(([name,row])=>{
        const point = row.points[target];
        const binary = byId("frozen-policy")?.value === "binary";
        return `<tr><td>V5 ${name === "fast" ? "Fast" : "Hybrid"}</td><td>${(binary ? point.empirical_cutoff : point.cutoff).toFixed(3)}</td>
          <td>${metric(binary ? point.binary_ai_recall : point.ai_recall)}</td><td>${metric(binary ? point.binary_human_fpr : point.human_fpr)}</td><td>${percent(binary ? point.binary_coverage : point.coverage)}</td></tr>`;
      }).join("");
    };
    byId("frozen-target").addEventListener("change",render);
    render();
  }

  window.TTResearchCharts = { mount, mountFrozenComparison };
})();
