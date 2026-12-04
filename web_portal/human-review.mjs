const endpoint = "/api/research/editing-review";
const get = id => document.getElementById(id);
const categories = {
  grammar: "Grammar", clarity: "Clarity", concise: "Concision", academic: "Academic",
  natural: "Natural expression", no_change: "No change"
};
const dimensions = ["fidelity", "fluency", "adherence"];
const option = (value, label) => new Option(label, value);

document.addEventListener("DOMContentLoaded", () => {
  const category = get("review-category");
  const caseInput = get("review-case");
  const candidateInput = get("review-candidate");
  const form = get("review-rating");
  const status = get("review-status");
  const loadStatus = get("review-load-status");
  const retry = get("review-retry");
  const importInput = get("review-import");
  const nextUnrated = get("review-next-unrated");
  const gradeStart = () => (selectedGrade("fidelity") || gradeInputs("fidelity")[0]).focus();
  form.querySelector(".review-save-shortcut").textContent = /Mac/.test(navigator.platform)
    ? "⌘ + Enter" : "Ctrl + Enter";
  let packet, cases, candidateMap, key, loading, caseId, candidateId;
  let ratings = {};
  let dirty = false;

  const gradeInputs = name => [...get("review-" + name).querySelectorAll("input")];
  const selectedGrade = name => gradeInputs(name).find(input => input.checked);
  for (const name of dimensions) {
    const field = get("review-" + name);
    for (const value of [0, 1, 2]) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "radio";
      input.name = name;
      input.value = String(value);
      input.required = true;
      label.append(input, Object.assign(document.createElement("span"), {textContent: value}));
      field.querySelector(".review-segments").append(label);
    }
  }
  const orderedRatings = () => [...candidateMap].flatMap(([id]) => ratings[id] ? [ratings[id]] : []);
  const sheet = () => ({schema: packet.schema, artifact_sha256: packet.artifact_sha256,
    fixtures_sha256: packet.fixtures_sha256, ratings: orderedRatings()});

  function readStored() {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || "{}");
      return Object.fromEntries(Object.entries(saved).filter(([id, row]) => {
        const candidate = candidateMap.get(id);
        return candidate && row && row.candidate_id === id && row.case_id === candidate.caseId &&
          row.candidate_sha256 === candidate.sha256 && dimensions.every(dim => [0, 1, 2].includes(row[dim])) &&
          typeof row.unnecessary_change === "boolean" && typeof row.critical_error === "boolean" &&
          typeof row.notes === "string" && row.notes.length <= 2000;
      }));
    } catch {
      return {};
    }
  }

  function persist() {
    try {
      localStorage.setItem(key, JSON.stringify(ratings));
      return true;
    } catch {
      return false;
    }
  }

  function navigationPending() {
    return !dirty || window.confirm("Discard the unsaved changes to this rating?");
  }

  function progress() {
    const complete = orderedRatings().length;
    const casesComplete = packet.cases.filter(item => item.candidates.length &&
      item.candidates.every(candidate => ratings[candidate.id])).length;
    const eligible = packet.cases.filter(item => item.candidates.length).length;
    get("review-progress").max = candidateMap.size;
    get("review-progress").value = complete;
    get("review-progress-label").textContent =
      `${complete} of ${candidateMap.size} rated · ${candidateMap.size-complete} remaining · ${casesComplete} of ${eligible} rateable cases complete`;
    get("review-export").disabled = complete === 0;
  }

  function showForm(id) {
    candidateId = id;
    candidateInput.value = id;
    const row = ratings[id];
    for (const name of dimensions) {
      for (const input of gradeInputs(name)) input.checked = Number(input.value) === row?.[name];
    }
    get("review-unnecessary").checked = row?.unnecessary_change ?? false;
    get("review-critical").checked = row?.critical_error ?? false;
    get("review-notes").value = row?.notes ?? "";
    dirty = false;
    nextUnrated.disabled = !unratedTarget();
    for (const button of get("review-candidates").querySelectorAll("button[data-candidate]")) {
      button.setAttribute("aria-pressed", String(button.dataset.candidate === id));
      button.closest("article").dataset.selected = String(button.dataset.candidate === id);
    }
  }

  function selectCandidate(id) {
    if (!navigationPending()) {
      candidateInput.value = candidateId;
      return false;
    }
    status.textContent = "";
    showForm(id);
    return true;
  }

  function unratedTarget() {
    const queue = cases.flatMap(item => item.candidates.map(candidate => [item.id, candidate.id]));
    const index = queue.findIndex(([, id]) => id === candidateId);
    const ordered = index < 0 ? queue : [...queue.slice(index + 1), ...queue.slice(0, index + 1)];
    return ordered.find(([, id]) => !ratings[id]);
  }

  function showCase(id, preferredCandidate) {
    caseId = id;
    caseInput.value = id;
    const index = cases.findIndex(item => item.id === id);
    const current = cases[index];
    get("review-previous").disabled = index === 0;
    get("review-next").disabled = index === cases.length - 1;
    get("review-original").textContent = current.original;
    get("review-request").textContent = current.request;
    const cards = current.candidates.map(candidate => {
      const article = document.createElement("article");
      const heading = document.createElement("h3");
      heading.textContent = candidate.id;
      const text = document.createElement("p");
      text.className = "review-text";
      text.textContent = candidate.text;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-outline";
      button.dataset.candidate = candidate.id;
      button.textContent = ratings[candidate.id] ? "Edit rating" : "Rate candidate";
      button.setAttribute("aria-label", `${button.textContent} ${candidate.id}`);
      button.addEventListener("click", () => {
        if (selectCandidate(candidate.id)) gradeStart();
      });
      article.append(heading, text, button);
      return article;
    });
    const host = get("review-candidates");
    host.replaceChildren(...cards);
    form.hidden = !cards.length;
    candidateInput.replaceChildren(...current.candidates.map(candidate => option(candidate.id, candidate.id)));
    if (!cards.length) {
      const message = document.createElement("p");
      message.className = "muted";
      message.textContent = "No candidate passed the safeguards for this case.";
      host.append(message);
      candidateId = "";
      dirty = false;
      nextUnrated.disabled = !unratedTarget();
      return;
    }
    const candidate = current.candidates.find(item => item.id === preferredCandidate) ||
      current.candidates.find(item => !ratings[item.id]) || current.candidates[0];
    showForm(candidate.id);
  }

  function filter(preferred) {
    cases = packet.cases.filter(item => !category.value || item.category === category.value);
    caseInput.replaceChildren(...cases.map(item => option(item.id, `${item.id} · ${categories[item.category]}`)));
    const first = cases.find(item => item.id === preferred) ||
      cases.find(item => item.candidates.some(candidate => !ratings[candidate.id])) || cases[0];
    showCase(first.id);
  }

  function setCase(id) {
    if (!navigationPending()) {
      caseInput.value = caseId;
      return;
    }
    status.textContent = "";
    showCase(id);
  }

  async function load() {
    if (packet || loading) return;
    loading = true;
    retry.hidden = true;
    loadStatus.textContent = "Loading the approved blind review packet…";
    try {
      const response = await fetch(endpoint, {signal: AbortSignal.timeout(10000)});
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "The local review packet is unavailable.");
      candidateMap = new Map(payload.cases.flatMap(item => item.candidates.map(candidate =>
        [candidate.id, {...candidate, caseId: item.id}])));
      key = `texttrace:blind-edit-review:v1:${payload.artifact_sha256}`;
      ratings = readStored();
      category.replaceChildren(option("", "All categories"),
        ...Object.entries(categories).map(([id, label]) => option(id, label)));
      get("review-exclusions").textContent =
        `${payload.cases.length} original cases. ${payload.excluded_safeguard_rejections} safeguard-rejected outputs are held in the separate raw review artifact.`;
      packet = payload;
      filter();
      progress();
      loadStatus.textContent = "";
      get("review-workspace").hidden = false;
    } catch (error) {
      packet = undefined;
      loadStatus.textContent = error.message;
      retry.hidden = false;
    } finally {
      loading = false;
    }
  }

  window.addEventListener("texttrace:review-open", load);
  retry.addEventListener("click", load);
  let activeFilter = "";
  category.addEventListener("change", () => {
    if (!navigationPending()) {
      category.value = activeFilter;
      return;
    }
    activeFilter = category.value;
    status.textContent = "";
    filter();
  });
  caseInput.addEventListener("change", () => setCase(caseInput.value));
  candidateInput.addEventListener("change", () => selectCandidate(candidateInput.value));
  for (const [button, direction] of [["review-previous", -1], ["review-next", 1]]) {
    get(button).addEventListener("click", () => {
      const target = cases[cases.findIndex(item => item.id === caseId) + direction];
      if (target) setCase(target.id);
    });
  }
  nextUnrated.addEventListener("click", () => {
    const target = unratedTarget();
    if (!target || !navigationPending()) return;
    status.textContent = "";
    showCase(...target);
    gradeStart();
  });
  form.addEventListener("keydown", event => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.isComposing && !event.repeat) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  form.addEventListener("input", event => {
    if (event.target !== candidateInput) dirty = true;
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    const candidate = candidateMap.get(candidateId);
    if (!candidate || candidate.caseId !== caseId || !form.reportValidity()) return;
    const grades = Object.fromEntries(dimensions.map(name => [name, Number(selectedGrade(name).value)]));
    ratings = {...ratings, ...readStored(), [candidateId]: {
      case_id: caseId, candidate_id: candidateId, candidate_sha256: candidate.sha256, ...grades,
      unnecessary_change: get("review-unnecessary").checked, critical_error: get("review-critical").checked,
      notes: get("review-notes").value,
    }};
    const saved = persist();
    showCase(caseId, candidateId);
    progress();
    status.textContent = saved ? "Rating saved in this browser." : "Browser storage is unavailable. Export your ratings before closing.";
    get("review-save").focus();
  });
  get("review-export").addEventListener("click", () => {
    window.__TT_CORE.downloadBlob(JSON.stringify(sheet(), null, 2), "texttrace-blind-edit-ratings.json", "application/json");
  });

  importInput.addEventListener("change", async () => {
    const file = importInput.files[0];
    importInput.value = "";
    if (!file || !packet || !navigationPending()) return;
    importInput.disabled = true;
    try {
      if (file.size > 1_000_000) throw new Error("Use a review JSON file under 1 MB.");
      const incoming = JSON.parse(await file.text());
      const response = await fetch(endpoint, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(incoming), signal: AbortSignal.timeout(10000)});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "This score sheet could not be verified.");
      const combined = {...ratings, ...readStored()};
      if (incoming.ratings.some(row => combined[row.candidate_id]) &&
          !window.confirm("Replace existing ratings for matching candidates?")) return;
      for (const row of incoming.ratings) combined[row.candidate_id] = row;
      ratings = combined;
      const saved = persist();
      showCase(caseId, candidateId);
      progress();
      status.textContent = saved ? `Imported ${result.reviewed_candidates} verified ratings.` :
        "Imported into this workspace. Export before closing because browser storage is unavailable.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      importInput.disabled = false;
    }
  });
});
