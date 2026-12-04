import { renderSentenceOverlay, sha256 } from "./sentence-overlay.mjs";

const get = id => document.getElementById(id);

document.addEventListener("DOMContentLoaded", () => {
  const editor = get("scan-textarea");
  const sentenceSelect = get("next-sentence");
  const passageSelect = get("rewrite-passage");
  const method = get("rewrite-method");
  const mode = get("rewrite-mode");
  const strength = get("rewrite-strength");
  const previewButton = get("rewrite-preview");
  const cancel = get("rewrite-cancel");
  const status = get("rewrite-status");
  const overlay = get("next-overlay");
  const sentenceStatus = get("next-sentence-status");
  const undo = get("rewrite-undo");
  const redo = get("rewrite-redo");
  const history = [];
  const undone = [];
  const alternatives = [];
  const alternativesSelect = get("rewrite-alternatives");
  const termsInput = get("rewrite-terms");
  const instructionsInput = get("rewrite-instructions");
  const instructions = () => method.value === "rules" ? "" : instructionsInput.value.trim();
  let controller, proposal, segmentation, passageRequest;
  const passageStatus = get("next-passage-status");
  const assess = get("next-assess-passage");
  const cancelPassage = get("next-cancel-passage");
  const rewriteCopyStatus = get("rewrite-copy-status");
  let version = 0;

  const isUpload = () => window.__TT_CORE.state.inputMode === "upload";
  const source = () => isUpload() ? get("extract-preview").textContent : editor.value;
  const setText = text => {
    editor.value = text;
    editor.dispatchEvent(new CustomEvent("workspacechange", {detail:{revisionHistory:true}}));
  };
  async function copyText(text, target, isCurrent, description) {
    let message;
    try {
      await navigator.clipboard.writeText(text);
      message = `${description} copied.`;
    } catch {
      message = "Clipboard unavailable. Select the text and copy it manually.";
    }
    if (isCurrent()) target.textContent = message;
  }
  const option = (value, label) => new Option(label, value);
  const disableProposal = () => {
    proposal = undefined;
    get("rewrite-comparison").hidden = true;
    rewriteCopyStatus.textContent = "";
    for (const id of ["rewrite-before", "rewrite-after", "rewrite-diff"]) get(id).replaceChildren();
  };
  function showAlternatives() {
    alternativesSelect.replaceChildren(option("", "Choose an earlier preview"));
    alternatives.forEach((entry, index) => {
      alternativesSelect.append(option(String(index), `${names[entry.chosenMode]} · ${entry.chosenStrength} · ${entry.engine}`));
      if (entry === proposal) alternativesSelect.value = String(index);
    });
    get("rewrite-alternatives-control").hidden = alternatives.length === 0;
  }
  function clearAlternatives() {
    alternatives.length = 0;
    showAlternatives();
  }
  function refreshHistory() {
    undo.disabled = isUpload() || !history.length || editor.value !== history.at(-1).after;
    redo.disabled = isUpload() || !undone.length || editor.value !== undone.at(-1).before;
    get("rewrite-history").replaceChildren(...history.map(({chosenMode}) => {
      const entry = document.createElement("li");
      entry.textContent = `Accepted ${names[chosenMode].toLowerCase()} revision`;
      return entry;
    }));
  }
  function passages() {
    const text = source();
    passageSelect.replaceChildren();
    if (isUpload()) {
      passageSelect.append(option("", "Switch to Write to edit a draft"));
    } else {
      const breaks = /(?:\r?\n)[ \t]*(?:\r?\n)(?:[ \t]*\r?\n)*/g;
      let start = 0, ordinal = 0;
      const append = end => {
        const part = text.slice(start, end);
        if (!part.trim()) return;
        const entry = option(`${start}:${end}`, `Paragraph ${++ordinal} · ${part.trim().slice(0, 56)}`);
        entry.disabled = Array.from(part).length > 1800;
        if (entry.disabled) entry.textContent += " (too long)";
        passageSelect.append(entry);
      };
      for (const match of text.matchAll(breaks)) {
        append(match.index);
        start = match.index + match[0].length;
      }
      append(text.length);
      if (passageSelect.options.length > 1 && Array.from(text).length <= 1800) {
        passageSelect.append(option(`0:${text.length}`, "Whole draft"));
      }
      if (!passageSelect.options.length) passageSelect.append(option("", "Write or paste a draft first"));
    }
    previewButton.disabled = !!controller || isUpload() || !passageSelect.value;
    refreshHistory();
  }

  const names = { "grammar": "Grammar", "clarity": "Clarity", "academic": "Academic",
    "natural": "Natural", "concise": "Concise", "professional":"Professional", "simplify":"Simplify" };
  const clearSegmentation = () => {
    segmentation = undefined;
    overlay.replaceChildren();
    overlay.removeAttribute("tabindex");
    sentenceSelect.replaceChildren();
    sentenceSelect.disabled = true;
    get("next-paragraph-details").hidden = true;
    get("next-paragraphs").replaceChildren();
    refreshSentence();
    sentenceStatus.textContent = "";
  };
  function changed(event) {
    version++;
    if (!event.detail?.revisionHistory) undone.length = 0;
    if (proposal) status.textContent = "The draft changed. Request a new preview.";
    controller?.abort();
    disableProposal();
    clearAlternatives();
    clearSegmentation();
    passages();
    if (event.type === "workspaceforget") {
      history.length = 0;
      get("rewrite-history").replaceChildren();
      get("rewrite-terms").value = "";
      instructionsInput.value = "";
      status.textContent = "";
      refreshHistory();
    }
  }
  for (const name of ["input", "workspacechange", "workspaceforget"]) editor.addEventListener(name, changed);
  document.addEventListener("nextsourcechange", changed);
  for (const id of ["tab-paste-btn", "tab-upload-btn", "clear-scan-btn", "sample-human-btn", "sample-ai-btn"]) {
    get(id).addEventListener("click", event => queueMicrotask(() => changed(event)));
  }
  get("single-file-input").addEventListener("change", changed);
  async function request(path, body, signal) {
    const response = await fetch(path, {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(body), signal});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "The local request failed.");
    return result;
  }
  get("next-segment").addEventListener("click", async event => {
    const button = event.currentTarget;
    const text = source();
    const current = version;
    if (!text.trim()) {
      sentenceStatus.textContent = "Add text before finding sentences.";
      return;
    }
    button.disabled = true;
    sentenceStatus.textContent = "Finding sentence boundaries…";
    try {
      const result = await request("/api/sentence-analysis", {text});
      const staging = document.createElement("div");
      await renderSentenceOverlay(staging, text, result, row => {
        if (segmentation === result) selectSentence(result.spans.indexOf(row));
      });
      if (source() !== text || version !== current) return;
      overlay.replaceChildren(...staging.childNodes);
      if (result.spans.length) overlay.tabIndex = 0;
      overlay.classList.add("tt-sentence-overlay");
      segmentation = result;
      const rows = result.spans;
      const paragraphs = new Map();
      rows.forEach((row, index) => {
        const stats = paragraphs.get(row.paragraph) || {first:index, sentences:0, words:0};
        stats.sentences++;
        stats.words += row.words;
        paragraphs.set(row.paragraph, stats);
      });
      const summary = document.createDocumentFragment();
      for (const [number, stats] of paragraphs) {
        const item = document.createElement("li");
        const link = document.createElement("button");
        link.type = "button";
        link.className = "btn btn-ghost next-paragraph-jump";
        link.textContent = `Paragraph ${number + 1} · ${stats.sentences} sentence ${stats.sentences === 1 ? "span" : "spans"} · ${stats.words} words`;
        link.addEventListener("click", () => {
          selectSentence(stats.first);
          sentenceSelect.focus();
        });
        item.append(link);
        summary.append(item);
      }
      get("next-paragraphs").replaceChildren(summary);
      get("next-paragraph-details").hidden = !paragraphs.size;
      sentenceStatus.textContent = `${paragraphs.size} paragraphs · ${rows.length} sentence spans · No authorship scores`;
      sentenceSelect.replaceChildren(...rows.map((row, index) =>
        option(index, `Paragraph ${row.paragraph + 1} · ${text.slice(row.start_utf16,row.end_utf16).slice(0,64)}`)));
      sentenceSelect.disabled = !rows.length;
      refreshSentence();
    } catch (error) {
      if (version === current) sentenceStatus.textContent = error.message;
    } finally { button.disabled = false; }
  });
  function refreshSentence() {
    const index = sentenceSelect.selectedIndex;
    const rows = segmentation?.spans ?? [];
    const row = rows[index];
    const showSelection = get("next-show-selection");
    showSelection.disabled = !row;
    const nodes = overlay.querySelectorAll(".tt-sentence");
    nodes.forEach((node, i) => node.classList.toggle("tt-selected", showSelection.checked && i === index));
    if (nodes[index] && overlay.clientHeight) {
      const bounds = overlay.getBoundingClientRect();
      const sentence = nodes[index].getBoundingClientRect();
      if (sentence.top < bounds.top || sentence.bottom > bounds.bottom) {
        overlay.scrollTop += sentence.top - bounds.top - 12;
      }
    }
    get("next-sentence-position").textContent = row
      ? `Sentence ${index + 1} of ${rows.length} · Paragraph ${row.paragraph + 1} · ${row.words} words` : "";
    get("next-sentence-copy-status").textContent = "";
    get("next-sentence-previous").disabled = !row || index === 0;
    get("next-sentence-forward").disabled = !row || index === rows.length - 1;
    get("next-sentence-copy").disabled = !row;
    get("next-rewrite-selection").disabled = isUpload() || !row?.eligible;
    resetPassage();
    get("next-passage-controls").hidden = !row;
  }
  function selectSentence(index) {
    if (!segmentation?.spans[index]) return;
    sentenceSelect.selectedIndex = index;
    refreshSentence();
  }
  sentenceSelect.addEventListener("change", refreshSentence);
  get("next-show-selection").addEventListener("change", () => {
    overlay.querySelector(".tt-selected")?.classList.remove("tt-selected");
    if (get("next-show-selection").checked) overlay.querySelectorAll(".tt-sentence")[sentenceSelect.selectedIndex]?.classList.add("tt-selected");
  });
  for (const [id, step] of [["next-sentence-previous",-1],["next-sentence-forward",1]]) {
    get(id).addEventListener("click", event => {
      const button = event.currentTarget;
      const hadFocus = document.activeElement === button;
      selectSentence(sentenceSelect.selectedIndex + step);
      if (hadFocus && button.disabled) sentenceSelect.focus();
    });
  }
  get("next-sentence-copy").addEventListener("click", () => {
    const result = segmentation;
    const index = sentenceSelect.selectedIndex;
    const row = result?.spans[index];
    if (row) copyText(source().slice(row.start_utf16,row.end_utf16), get("next-sentence-copy-status"),
      () => result === segmentation && index === sentenceSelect.selectedIndex, "Sentence");
  });
  function resetPassage() {
    passageRequest?.abort();
    passageRequest = undefined;
    assess.disabled = false;
    cancelPassage.hidden = true;
    passageStatus.textContent = "";
  }
  cancelPassage.addEventListener("click", () => {
    resetPassage();
    passageStatus.textContent = "Passage analysis canceled.";
    assess.focus();
  });
  assess.addEventListener("click", async () => {
    const rows = segmentation?.spans;
    const selected = rows?.[sentenceSelect.selectedIndex];
    if (!selected || passageRequest) return;
    const paragraph = rows.filter(row => row.paragraph === selected.paragraph);
    const start_utf16 = paragraph[0].start_utf16;
    const end_utf16 = paragraph.at(-1).end_utf16;
    const text = source();
    const sourceHash = segmentation.text_sha256;
    const active = new AbortController();
    passageRequest = active;
    assess.disabled = true;
    cancelPassage.hidden = false;
    passageStatus.textContent = "Analyzing passage locally…";
    try {
      const result = await request("/api/passage-analysis", {text, start_utf16, end_utf16}, active.signal);
      if (active !== passageRequest || source() !== text) return;
      if (result.schema_version !== 1 || result.source_sha256 !== sourceHash || result.start_utf16 !== start_utf16 ||
          result.end_utf16 !== end_utf16 || result.scope !== "document_model_on_passage") {
        throw new Error("The passage result does not match the current selection.");
      }
      passageStatus.textContent = result.status === "insufficient_text"
        ? `This passage has ${result.words} words. Frozen V2 needs at least ${result.min_words}.`
        : `Document model on paragraph ${selected.paragraph + 1}: ${result.classification} · ${result.words} words`;
    } catch (error) {
      if (active === passageRequest) passageStatus.textContent = error.message;
    } finally {
      if (active === passageRequest) {
        passageRequest = undefined;
        assess.disabled = false;
        cancelPassage.hidden = true;
      }
    }
  });
  get("next-rewrite-selection").addEventListener("click", () => {
    const row = segmentation?.spans[sentenceSelect.selectedIndex];
    if (!row?.eligible || isUpload()) return;
    chooseRange(row.start_utf16, row.end_utf16, "Selected sentence");
  });
  function chooseRange(start, end, label) {
    window.TTWorkspace.selectTab("rewrite");
    passageSelect.querySelector("[data-selection]")?.remove();
    const entry = option(`${start}:${end}`, label);
    entry.dataset.selection = "";
    passageSelect.append(entry);
    passageSelect.selectedIndex = passageSelect.options.length - 1;
    passageSelect.dispatchEvent(new Event("change"));
    previewButton.disabled = !!controller;
    previewButton.focus();
  }
  editor.addEventListener("texttrace:edit-selection", event => {
    const {start, end, text} = event.detail;
    if (source() !== text || isUpload()) return;
    window.TTWorkspace.setCollapsed(false);
    chooseRange(start, end, "Editor selection");
  });

  function syncMethod() {
    const rules = method.value === "rules";
    if (rules) { mode.value = "grammar"; strength.value = "light"; }
    mode.disabled = strength.disabled = rules;
    instructionsInput.disabled = rules;
    get("rewrite-instructions-control").hidden = rules;
  }
  method.addEventListener("change", syncMethod);
  for (const control of [method, mode, strength, passageSelect, termsInput]) {
    control.addEventListener("change", () => {
      controller?.abort();
      if (proposal) status.textContent = "Options changed. Request a new preview.";
      disableProposal();
      if (control === passageSelect || control === termsInput || (control === method && instructionsInput.value.trim())) clearAlternatives();
      else showAlternatives();
    });
  }
  termsInput.addEventListener("input", () => {
    controller?.abort();
    if (proposal) status.textContent = "Protected terms changed. Request a new preview.";
    disableProposal();
    clearAlternatives();
  });
  instructionsInput.addEventListener("input", () => {
    controller?.abort();
    if (proposal) status.textContent = "Editing instructions changed. Request a new preview.";
    disableProposal();
    clearAlternatives();
  });
  cancel.addEventListener("click", () => {
    controller?.abort();
    status.textContent = "Preview canceled. A local worker may still be finishing the request.";
  });
  previewButton.addEventListener("click", async () => {
    if (controller || !passageSelect.value || isUpload()) return;
    const [start, end] = passageSelect.value.split(":").map(Number);
    const text = source();
    const current = version;
    const active = new AbortController();
    const chosenMode = mode.value;
    const chosenStrength = strength.value;
    const protectedTerms = termsInput.value;
    const requestedInstructions = instructions();
    controller = active;
    disableProposal();
    showAlternatives();
    previewButton.disabled = true;
    cancel.hidden = false;
    status.textContent = "Preparing preview locally…";
    try {
      const result = await request("/api/rewrite/preview", {
        text, start_utf16:start, end_utf16:end, method:method.value,
        mode:chosenMode, strength:chosenStrength,
        instructions:requestedInstructions,
        locked_terms:protectedTerms.split(",").map(term => term.trim()).filter(Boolean),
      }, active.signal);
      if (await sha256(text) !== result.source_sha256 || source() !== text || version !== current || active.signal.aborted) return;
      if (result.status === "unchanged") {
        status.textContent = `${result.engine}: No revision suggested.`;
        return;
      }
      if (result.status !== "review_required" || result.original !== text.slice(start,end)) {
        status.textContent = result.reason || "No reviewable revision was returned.";
        return;
      }
      const engine = result.engine === "rules_copyedit" ? "Rules copyedit" : result.engine;
      const entry = {text, start, end, result, chosenMode, chosenStrength, engine, protectedTerms, requestedInstructions};
      const prior = alternatives.findIndex(item => item.result.revision === result.revision);
      if (prior >= 0) alternatives.splice(prior, 1);
      alternatives.push(entry);
      if (alternatives.length > 5) alternatives.shift();
      display(entry);
    } catch (error) {
      if (!active.signal.aborted && version === current) status.textContent = error.message;
    } finally {
      controller = undefined;
      previewButton.disabled = isUpload() || !passageSelect.value;
      cancel.hidden = true;
    }
  });
  function display(entry) {
    const {result, engine} = entry;
    proposal = entry;
    rewriteCopyStatus.textContent = "";
    showAlternatives();
    get("rewrite-before").textContent = result.original;
    get("rewrite-after").textContent = result.revision;
    const changes = document.createDocumentFragment();
    for (const item of result.diff) {
      if (item.op === "equal") changes.append(document.createTextNode(item.before));
      else for (const [tag,value] of [["del",item.before],["ins",item.after]]) {
        if (!value) continue;
        const node = document.createElement(tag);
        node.textContent = value;
        changes.append(node);
      }
    }
    get("rewrite-diff").replaceChildren(changes);
    get("rewrite-comparison").hidden = false;
    status.textContent = `${engine}. Check that this revision preserves your meaning. ${result.notes.join(" ")}`;
  }
  alternativesSelect.addEventListener("change", () => {
    if (controller || !alternativesSelect.value) return;
    const entry = alternatives[Number(alternativesSelect.value)];
    if (!entry || source() !== entry.text || isUpload() ||
        passageSelect.value !== `${entry.start}:${entry.end}` || termsInput.value !== entry.protectedTerms ||
        instructions() !== entry.requestedInstructions) return;
    display(entry);
  });
  get("rewrite-copy").addEventListener("click", () => {
    const entry = proposal;
    if (entry) copyText(entry.result.revision, rewriteCopyStatus, () => entry === proposal, "Revision");
  });
  get("rewrite-reject").addEventListener("click", () => {
    const index = alternatives.indexOf(proposal);
    if (index >= 0) alternatives.splice(index, 1);
    disableProposal();
    showAlternatives();
    status.textContent = "Revision rejected. Your draft is unchanged.";
    previewButton.focus();
  });
  get("rewrite-accept").addEventListener("click", () => {
    if (!proposal || isUpload() || source() !== proposal.text ||
        passageSelect.value !== `${proposal.start}:${proposal.end}` || termsInput.value !== proposal.protectedTerms ||
        instructions() !== proposal.requestedInstructions) return;
    const {text, start, end, result, chosenMode} = proposal;
    const after = text.slice(0,start) + result.revision + text.slice(end);
    if (after.length > 75000) { status.textContent = "This edit would exceed the document limit."; return; }
    undone.length = 0;
    history.push({before:text, after, chosenMode});
    if (history.length > 10) history.shift();
    setText(after);
    status.textContent = "Revision accepted. Re-scan to assess the edited draft.";
    previewButton.focus();
  });
  undo.addEventListener("click", () => {
    if (undo.disabled) return;
    const entry = history.pop();
    undone.push(entry);
    setText(entry.before);
    status.textContent = "Accepted revision undone.";
    (undo.disabled ? redo : undo).focus();
  });
  redo.addEventListener("click", () => {
    if (redo.disabled) return;
    const entry = undone.pop();
    history.push(entry);
    setText(entry.after);
    status.textContent = "Accepted revision restored. Re-scan to assess the edited draft.";
    (redo.disabled ? undo : redo).focus();
  });
  syncMethod();
  passages();
});
