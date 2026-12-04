/* Explicit, locally saved plain-text snapshots. Drafts are never autosaved here. */
const PREFIX = "texttrace:document-version:v1:";
const LIMIT = 10;
const get = id => document.getElementById(id);

function keys() {
  return Object.keys(localStorage).filter(key => key.startsWith(PREFIX));
}

function versions() {
  return keys().flatMap(key => {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      if (value && typeof value.name === "string" && value.name.length <= 80 &&
          typeof value.text === "string" && value.text.length <= 75000 &&
          Number.isFinite(value.created)) return [{...value, key}];
    } catch { /* A damaged record can still be removed using Clear saved versions. */ }
    return [];
  }).sort((a, b) => b.created - a.created || a.key.localeCompare(b.key));
}

document.addEventListener("DOMContentLoaded", () => {
  const editor = get("scan-textarea");
  const select = get("version-select");
  const recent = get("home-recent");
  const list = get("home-version-list");
  const homeEditor = get("home-editor");
  const name = get("version-name");
  const status = get("version-status");
  const clearStatus = get("version-clear-status");
  const save = get("version-save");
  const compare = get("version-compare");
  const restore = get("version-restore");
  const download = get("version-export");
  const remove = get("version-delete");
  const clear = get("version-clear");
  const comparison = get("version-comparison");
  let rows = [];
  let canStore = true;
  const upload = () => window.__TT_CORE.state.inputMode === "upload";
  const selected = () => rows.find(entry => entry.key === select.value);

  function hideComparison() {
    comparison.hidden = true;
    get("version-saved-text").textContent = "";
    get("version-current-text").textContent = "";
  }
  function refreshControls() {
    save.disabled = !canStore || upload() || !editor.value.trim() || !name.value.trim();
    compare.disabled = restore.disabled = !select.value || upload();
    remove.disabled = download.disabled = !select.value;
  }
  function update(preferred = select.value) {
    try {
      rows = versions();
      clear.disabled = keys().length === 0;
      canStore = true;
    } catch {
      rows = [];
      clear.disabled = true;
      canStore = false;
      status.textContent = "This browser does not allow local version storage.";
    }
    select.replaceChildren(new Option(rows.length ? "Choose a version" : "No saved versions", ""),
      ...rows.map(row => new Option(row.name, row.key)));
    select.value = rows.some(row => row.key === preferred) ? preferred : "";
    select.disabled = !rows.length;
    refreshControls();
    recent.hidden = !rows.length;
    list.replaceChildren(...rows.slice(0, 3).map(version => {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-outline";
      button.textContent = version.name;
      button.setAttribute("aria-label", `Open saved version ${version.name}`);
      button.addEventListener("click", () => restoreVersion(version, true));
      const date = document.createElement("time");
      date.textContent = new Date(version.created).toLocaleDateString();
      row.append(button, date);
      return row;
    }));
  }
  function changed(event) {
    if (!comparison.hidden) status.textContent = "Compare again to see the current texts.";
    if (event?.type === "workspaceforget") {
      name.value = "";
      status.textContent = "";
    }
    hideComparison();
    refreshControls();
    homeEditor.textContent = editor.value.trim() || (upload() && get("single-file-input").files.length)
      ? "Resume current document" : "Open editor";
  }
  for (const event of ["input", "workspacechange", "workspaceforget"]) {
    editor.addEventListener(event, changed);
  }
  for (const id of ["tab-paste-btn", "tab-upload-btn"]) {
    get(id).addEventListener("click", () => queueMicrotask(changed));
  }
  homeEditor.addEventListener("click", () => {
    if (upload()) return;
    if (!editor.getClientRects().length) get("toggle-assessment").click();
    editor.focus();
  });
  window.addEventListener("texttrace:view-change", event => {
    if (event.detail === "overview") changed();
  });
  name.addEventListener("input", refreshControls);
  select.addEventListener("change", changed);
  window.addEventListener("storage", event => {
    if (event.key === null || event.key.startsWith(PREFIX)) {
      hideComparison();
      update();
    }
  });
  save.addEventListener("click", () => {
    const label = name.value.trim();
    const text = editor.value;
    if (upload() || !label || !text.trim() || label.length > 80 || text.length > 75000) return;
    try {
      if (keys().length >= LIMIT) {
        status.textContent = "Delete a saved version before adding another. This browser holds up to 10.";
        return;
      }
      const key = PREFIX + crypto.randomUUID();
      localStorage.setItem(key, JSON.stringify({name:label, text, created:Date.now()}));
      name.value = "";
      hideComparison();
      update(key);
      status.textContent = "Version saved in this browser.";
    } catch {
      status.textContent = "Could not save the version. Check browser storage.";
    }
  });
  compare.addEventListener("click", () => {
    if (upload()) return;
    const version = selected();
    if (!version) {
      changed();
      return;
    }
    get("version-saved-text").textContent = version.text;
    get("version-current-text").textContent = editor.value;
    comparison.hidden = false;
    status.textContent = version.text === editor.value ? "Both versions have the same text." : "Comparing the saved version with your draft.";
    comparison.scrollIntoView({block:"nearest"});
  });
  function restoreVersion(version, fromHome = false) {
    if (!version || (!fromHome && upload())) return;
    let current;
    try {
      current = versions().find(entry => entry.key === version.key && entry.text === version.text);
    } catch {
      status.textContent = "Could not read browser storage.";
      update();
      return;
    }
    if (!current) { update(); return; }
    if (!window.confirm("Replace the draft with this saved text? You can undo the change in the editor.")) return;
    if (fromHome) {
      window.__TT_CORE.switchView("detector");
      get("tab-paste-btn").click();
      if (!get("scan-textarea").getClientRects().length) get("toggle-assessment").click();
    }
    editor.value = current.text;
    editor.dispatchEvent(new Event("workspacechange"));
    status.textContent = "Saved version restored. Re-scan to assess this draft.";
    if (fromHome) editor.focus();
  }
  restore.addEventListener("click", () => restoreVersion(selected()));
  download.addEventListener("click", () => {
    const version = selected();
    if (!version) return;
    window.__TT_CORE.downloadBlob(version.text, "texttrace-saved-version.txt", "text/plain;charset=utf-8");
  });
  remove.addEventListener("click", () => {
    const version = selected();
    if (!version || !window.confirm("Delete this saved version from the browser?")) return;
    try {
      localStorage.removeItem(version.key);
      hideComparison();
      update();
      status.textContent = "Saved version deleted.";
    } catch {
      status.textContent = "Could not delete the saved version. Check browser storage.";
    }
  });
  clear.addEventListener("click", () => {
    if (!window.confirm("Delete all saved versions from this browser?")) return;
    try {
      for (const key of keys()) localStorage.removeItem(key);
      hideComparison();
      update();
      clearStatus.textContent = "Saved versions cleared.";
    } catch {
      clearStatus.textContent = "Could not clear all saved versions. Check browser storage.";
    }
  });
  update();
});
