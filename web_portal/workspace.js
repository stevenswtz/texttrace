/* State and interactions for the split document workspace. */
(() => {
  const get = id => document.getElementById(id);
  const narrow = matchMedia("(max-width:900px)");
  let featureEvidence;
  const paneScroll = {editor: 0, analysis: 0};

  function editor() {
    const area = get("scan-textarea");
    const undo = get("editor-undo"), redo = get("editor-redo");
    let text = "", history = [], index = -1, formatting = false;
    const snapshot = () => ({text, nodes:[...area.childNodes].map(node=>node.cloneNode(true))});
    const buttons = () => {
      undo.disabled = index <= 0;
      redo.disabled = index >= history.length-1;
    };
    const remember = () => {
      history = history.slice(0,index+1);
      history.push(snapshot());
      if (history.length > 50) history.shift();
      index = history.length-1;
      buttons();
    };
    const record = () => {
      if (formatting) return;
      const value = area.innerText;
      if (value.length > 75000) {
        apply(index);
        get("scan-state").textContent = "Document limit is 75,000 characters";
        return;
      }
      text = value;
      remember();
    };
    const apply = next => {
      if (next < 0 || next >= history.length) return;
      area.replaceChildren(...history[next].nodes.map(node=>node.cloneNode(true)));
      text = history[next].text;
      index = next;
      buttons();
      area.dispatchEvent(new Event("workspacechange"));
      area.focus();
    };
    Object.defineProperty(area,"value",{
      get:()=>text,
      set:value=>{
        if (String(value).length > 75000) return;
        text = String(value);
        area.textContent = text;
        remember();
      }
    });
    remember();
    area.addEventListener("workspaceforget", () => {
      area.value = "";
      history = [];
      index = -1;
      remember();
    });
    const insertExact = value => {
      const selection = getSelection();
      if (!selection?.rangeCount) return;
      const range = selection.getRangeAt(0);
      if (!area.contains(range.commonAncestorContainer)) return;
      if (text.length - range.toString().length + value.length > 75000) {
        get("scan-state").textContent = "Edit exceeds the document limit";
        return;
      }
      const node = document.createTextNode(value);
      range.deleteContents();
      range.insertNode(node);
      range.setStartAfter(node);
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
      area.dispatchEvent(new Event("input",{bubbles:true}));
    };
    area.addEventListener("input", record);
    area.addEventListener("beforeinput",e=>{
      if (!e.cancelable || e.isComposing) return;
      if (e.inputType === "insertParagraph" || e.inputType === "insertLineBreak" ||
          (e.inputType === "insertText" && e.data?.includes("\n"))) {
        e.preventDefault();
        insertExact(e.data || "\n");
      }
    });
    area.addEventListener("paste", e => {
      e.preventDefault();
      const plain = e.clipboardData.getData("text/plain");
      if (!plain || text.length - (getSelection()?.toString().length || 0) + plain.length > 75000) {
        if (plain) get("scan-state").textContent = "Paste exceeds the document limit";
        return;
      }
      insertExact(plain);
    });
    area.addEventListener("drop",e=>e.preventDefault());
    area.addEventListener("keydown", e => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      if (e.key.toLowerCase() === "z" || e.key.toLowerCase() === "y") {
        e.preventDefault();
        apply(index + (e.shiftKey || e.key.toLowerCase()==="y" ? 1 : -1));
      }
    });
    const mode = () => {
      const active = window.__TT_CORE.state.inputMode === "paste";
      area.closest(".document-pane").querySelectorAll("[data-format]").forEach(b=>b.disabled=!active);
      if (active) buttons();
      else { undo.disabled=true; redo.disabled=true; }
    };
    undo.addEventListener("click",()=>apply(index-1));
    redo.addEventListener("click",()=>apply(index+1));
    const formats = area.closest(".document-pane").querySelectorAll("[data-format]");
    const pressed = () => formats.forEach(button => button.setAttribute("aria-pressed",String(
      area.contains(getSelection()?.anchorNode) && document.queryCommandState(button.dataset.format)
    )));
    document.addEventListener("selectionchange",pressed);
    formats.forEach(button => {
      button.addEventListener("pointerdown",e=>e.preventDefault());
      button.addEventListener("click",()=>{
        if (!area.contains(getSelection()?.anchorNode)) area.focus();
        const before = area.innerText;
        const previous = snapshot();
        formatting = true;
        try { document.execCommand(button.dataset.format); }
        finally { formatting = false; }
        if (area.innerText !== before) {
          area.replaceChildren(...previous.nodes);
          return;
        }
        // Keep the canonical input unchanged by presentation-only formatting.
        remember();
        pressed();
      });
    });
    const rewriteSelection = get("rewrite-editor-selection");
    const writingPane = area.closest(".document-scroll");
    const floating = matchMedia("(min-width:1100px) and (pointer:fine)");
    let selected;
    let selectionFrame;
    function placeSelectionAction(range) {
      const bounds = range.getBoundingClientRect();
      const pane = writingPane.getBoundingClientRect();
      // Keep native touch selection and the fixed toolbar on narrow screens.
      if (!floating.matches || bounds.width === 0 || bounds.top < pane.top + 48 ||
          bounds.top >= pane.bottom) return;
      rewriteSelection.dataset.floating = "true";
      const width = rewriteSelection.offsetWidth;
      const left = Math.max(pane.left + 8, Math.min(bounds.left, pane.right - width - 8));
      rewriteSelection.style.left = `${left}px`;
      rewriteSelection.style.top = `${bounds.top - rewriteSelection.offsetHeight - 8}px`;
    }
    function trackSelection() {
      selected = undefined;
      delete rewriteSelection.dataset.floating;
      const selection = document.getSelection();
      if (window.__TT_CORE.state.researchMode && window.__TT_CORE.state.inputMode === "paste" &&
          selection?.rangeCount === 1 && !selection.isCollapsed && area.textContent === text) {
        const range = selection.getRangeAt(0);
        if (area.contains(range.commonAncestorContainer)) {
          const prefix = document.createRange();
          prefix.selectNodeContents(area);
          prefix.setEnd(range.startContainer, range.startOffset);
          const start = prefix.toString().length;
          const passage = range.toString();
          const end = start + passage.length;
          if (passage.trim() && Array.from(passage).length <= 1800 && text.slice(start,end) === passage) {
            selected = {start, end, text};
            rewriteSelection.hidden = false;
            placeSelectionAction(range);
          }
        }
      }
      rewriteSelection.hidden = !selected;
    }
    for (const event of ["input","workspacechange","workspaceforget"]) area.addEventListener(event, trackSelection);
    document.addEventListener("selectionchange",trackSelection);
    writingPane.addEventListener("scroll", () => {
      if (!selected || selectionFrame) return;
      selectionFrame = requestAnimationFrame(() => {
        selectionFrame = undefined;
        trackSelection();
      });
    }, {passive:true});
    floating.addEventListener("change",trackSelection);
    rewriteSelection.addEventListener("pointerdown", event => event.preventDefault());
    rewriteSelection.addEventListener("click", () => {
      if (!selected || selected.text !== text || window.__TT_CORE.state.inputMode !== "paste") return;
      area.dispatchEvent(new CustomEvent("texttrace:edit-selection",{detail:selected}));
    });
    area.addEventListener("keydown", event => {
      if (!event.isComposing && (event.metaKey || event.ctrlKey) && event.shiftKey &&
          event.key === "Enter" && selected && !rewriteSelection.hidden) {
        event.preventDefault();
        rewriteSelection.click();
      }
    });
    get("tab-paste-btn").addEventListener("click",()=>queueMicrotask(mode));
    get("tab-upload-btn").addEventListener("click",()=>queueMicrotask(mode));
    get("editor-type-size").addEventListener("change",e=>area.style.setProperty("--editor-size",e.target.value+"px"));
    const font = get("editor-font");
    const applyTypeface = value => {
      area.dataset.font = value === "serif" ? "serif" : "sans";
      font.value = area.dataset.font;
    };
    try { applyTypeface(localStorage.getItem("texttrace-editor-typeface")); }
    catch { applyTypeface("sans"); }
    font.addEventListener("change", () => {
      applyTypeface(font.value);
      try { localStorage.setItem("texttrace-editor-typeface", font.value); } catch { /* Keep the current view preference. */ }
    });
    get("editor-spacing").addEventListener("click",e=>{
      const wide = e.currentTarget.getAttribute("aria-pressed") !== "true";
      e.currentTarget.setAttribute("aria-pressed",String(wide));
      area.style.setProperty("--editor-leading",wide ? "2" : "1.7");
    });
    get("copy-document").addEventListener("click", async()=>{
      const current = window.__TT_CORE.state.inputMode === "upload" ? get("extract-preview").textContent : text;
      try { await navigator.clipboard.writeText(current); get("scan-state").textContent = "Document copied"; }
      catch { get("scan-state").textContent = "Clipboard unavailable. Select text to copy."; }
    });
  }

  function setCollapsed(collapse) {
    const split = get("workspace-split");
    const editor = split.querySelector(".document-scroll");
    const analysis = get("assessment-scroll");
    const mobile = narrow.matches;
    const wasCollapsed = split.dataset.collapsed === "true";
    if (mobile && wasCollapsed !== collapse && (wasCollapsed ? editor : analysis).getClientRects().length) {
      if (wasCollapsed) paneScroll.editor = editor.scrollTop;
      else paneScroll.analysis = analysis.scrollTop;
    }
    split.dataset.collapsed = String(collapse);
    if (mobile && wasCollapsed !== collapse) {
      if (collapse) editor.scrollTop = paneScroll.editor;
      else analysis.scrollTop = paneScroll.analysis;
    }
    const toggle = get("toggle-assessment");
    toggle.setAttribute("aria-expanded",String(!collapse));
    toggle.textContent = collapse ? "Show analysis" : narrow.matches ? "Edit document" : "Hide analysis";
  }

  function layout() {
    const divider = get("workspace-divider"), split = get("workspace-split");
    const compact = matchMedia("(max-width:650px)");
    const disclosures = [document.querySelector(".document-options")];
    const syncDisclosures = () => disclosures.forEach(item => { item.open = !compact.matches; });
    compact.addEventListener("change", syncDisclosures);
    syncDisclosures();
    let requestedShare;
    try {
      const saved = Number(localStorage.getItem("texttrace-split-width"));
      if (saved >= 35 && saved <= 72) requestedShare = saved;
    } catch {}
    const setWidth = () => {
      const available = split.clientWidth;
      if (!available || narrow.matches) return;
      const min = Math.max(35, Math.ceil(350 / available * 100));
      const max = Math.max(min, Math.min(72, Math.floor((available - 321) / available * 100)));
      const preferred = Math.round((available - 390) / available * 100);
      const width = Math.min(max, Math.max(min, requestedShare ?? preferred));
      split.style.setProperty("--editor-share", `${Math.round(available * width / 100)}px`);
      divider.setAttribute("aria-valuemin",min);
      divider.setAttribute("aria-valuemax",max);
      divider.setAttribute("aria-valuenow",width);
      divider.setAttribute("aria-valuetext", `Editor ${width} percent, analysis ${100 - width} percent`);
    };
    const resize = value => {
      requestedShare = Math.min(72, Math.max(35, Math.round(value)));
      setWidth();
    };
    new ResizeObserver(setWidth).observe(split);
    setWidth();
    const saveWidth = () => {
      try { localStorage.setItem("texttrace-split-width", divider.getAttribute("aria-valuenow")); } catch {}
    };
    divider.addEventListener("lostpointercapture", saveWidth);
    divider.addEventListener("pointerdown",e=>divider.setPointerCapture(e.pointerId));
    divider.addEventListener("pointermove",e=>{
      if (!divider.hasPointerCapture(e.pointerId)) return;
      const rect = split.getBoundingClientRect();
      resize((e.clientX-rect.left)/rect.width*100);
    });
    divider.addEventListener("keydown",e=>{
      if (!["ArrowLeft","ArrowRight","Home","End"].includes(e.key)) return;
      e.preventDefault();
      const value = Number(divider.getAttribute("aria-valuenow"));
      resize(e.key==="Home" ? Number(divider.getAttribute("aria-valuemin"))
        : e.key==="End" ? Number(divider.getAttribute("aria-valuemax"))
        : value+(e.key==="ArrowLeft" ? -2 : 2));
      saveWidth();
    });
    get("toggle-assessment").addEventListener("click", () => setCollapsed(split.dataset.collapsed !== "true"));
    document.addEventListener("keydown", event => {
      if (event.key !== "Escape") return;
      for (const disclosure of split.parentElement.querySelectorAll(".document-options[open], .editor-options[open]")) {
        if (!disclosure.contains(document.activeElement)) continue;
        disclosure.open = false;
        disclosure.querySelector("summary").focus();
        event.preventDefault();
      }
    });
    get("scan-navigation").addEventListener("click",()=>get("mobile-menu-toggle").click());
    get("nav-more").addEventListener("click",()=>{
      window.TTProduct.setNavigation(false);
      get("workspace-more").showModal();
    });
    get("workspace-more").querySelectorAll("[data-goto]").forEach(button=>
      button.addEventListener("click",()=>get("workspace-more").close()));
    const toggle = get("workspace-fullscreen");
    toggle.addEventListener("click",async()=>{
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
      } catch { get("scan-state").textContent = "Full screen is unavailable"; }
    });
    document.addEventListener("fullscreenchange",()=>{
      toggle.setAttribute("aria-pressed",String(Boolean(document.fullscreenElement)));
      toggle.textContent = document.fullscreenElement ? "Exit full screen" : "Full screen";
    });
    narrow.addEventListener("change",()=>setCollapsed(narrow.matches));
    setCollapsed(narrow.matches);
  }

  function selectTab(name) {
    get("assessment-scroll").dataset.view = name;
    document.dispatchEvent(new CustomEvent("assessmentview", {detail: name}));
    document.querySelectorAll("[data-res-tab]").forEach(button=>{
      const active = button.dataset.resTab === name;
      button.classList.toggle("active",active);
      button.setAttribute("aria-pressed",String(active));
    });
    document.querySelectorAll("[data-analysis-panel]").forEach(panel=>panel.hidden=panel.dataset.analysisPanel!==name);
    paneScroll.analysis = 0;
    get("assessment-scroll").scrollTop=0;
    if (name==="cadence") void renderFeatures(window.__TT_CORE.state.latestReport);
  }

  async function renderFeatures(report) {
    const output = get("document-features");
    const values = report?.document_features;
    if (!values) {
      output.textContent = "Document coordinate measurements are unavailable for this scan.";
      return;
    }
    output.textContent = "Loading development reference measurements…";
    try {
      featureEvidence ||= fetch("/api/benchmarks").then(r=>{
        if (!r.ok) throw Error("Reference unavailable");
        return r.json();
      }).catch(()=>{featureEvidence=null;return {};});
      const evidence = await featureEvidence;
      if (report !== window.__TT_CORE.state.latestReport) return;
      const {esc} = window.__TT_CORE;
      const n = v=>Number.isFinite(v) ? v.toFixed(4) : "Unavailable";
      const byIndex = new Map((evidence.v53_research?.features || []).map(r=>[r.index,r]));
      const definitions = new Map((evidence.features || []).map(r=>[r.index,r.definition]));
      output.innerHTML = `<h3>Document measurements</h3>
        <p>Reference ranges are Q1 / median / Q3 for human records in the V5.3 development probe. Permutation importance describes the probe model globally. Genre, length and formatting can affect these values.</p>
        <div class="data-table-wrap"><table class="data-table"><thead><tr><th>Coordinate</th><th>Document</th><th>Human range</th><th>Probe AUROC drop</th></tr></thead>
        <tbody>${values.map((v,i)=>{
          const row=byIndex.get(i+1);
          return `<tr><td>${esc(definitions.get(i+1) || `Coordinate ${i+1}`)}</td><td>${n(v)}</td><td>${row ? row.quartiles.human.map(n).join(" / ") : "Unavailable"}</td><td>${n(row?.auc_drop_mean)}</td></tr>`;
        }).join("")}</tbody></table></div>`;
    } catch { output.textContent = "Reference measurements could not be loaded."; }
  }

  window.TTWorkspace = {editor, layout, selectTab, setCollapsed, narrow};
})();
