/* Shared shell behaviors. Preserve view routing and model access in app.js. */
document.addEventListener("DOMContentLoaded", () => {
  const get = id => document.getElementById(id);
  const dialog = get("command-menu");
  const search = get("command-query");
  const results = get("command-results");
  const opener = get("open-command-menu");
  const toggle = get("toggle-sidebar");
  const focus = get("workspace-focus");
  let lastFocus, commands = [], priorPane;

  function updateSidebar(collapsed) {
    document.body.dataset.navigation = collapsed ? "compact" : "expanded";
    const label = collapsed ? "Expand navigation" : "Collapse navigation";
    toggle.setAttribute("aria-label", label);
    toggle.setAttribute("aria-expanded", String(!collapsed));
    get("toggle-sidebar-label").textContent = label;
  }
  for (const button of document.querySelectorAll(".sidebar [data-view]")) {
    button.setAttribute("aria-label", button.querySelector(".nav-btn-left").textContent.trim());
  }
  updateSidebar(false);
  toggle.addEventListener("click", () => updateSidebar(document.body.dataset.navigation !== "compact"));

  function draw() {
    const query = search.value.toLocaleLowerCase().trim();
    const fragment = document.createDocumentFragment();
    const matches = commands.filter(item => item.label.toLocaleLowerCase().includes(query));
    for (const item of matches) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-ghost command-option";
      button.textContent = item.label;
      if (item.active) button.setAttribute("aria-current", "page");
      button.addEventListener("click", () => {
        dialog.close("navigate");
        window.__TT_CORE.switchView(item.page);
        get("main-views-root").focus({preventScroll: true});
      });
      fragment.append(button);
    }
    results.replaceChildren(fragment);
    get("command-empty").hidden = matches.length > 0;
  }
  function open() {
    if (dialog.open || document.querySelector("dialog[open]")) return;
    lastFocus = document.activeElement;
    const research = window.__TT_CORE.state.researchMode;
    commands = [...document.querySelectorAll(".sidebar [data-view]")]
      .filter(button => (research || !button.hasAttribute("data-research-only")) &&
        getComputedStyle(button).display !== "none")
      .map(button => ({page: button.dataset.view, label: button.getAttribute("aria-label"),
        active: button.hasAttribute("aria-current")}));
    search.value = "";
    draw();
    dialog.showModal();
    search.focus();
  }
  opener.addEventListener("click", open);
  get("close-command-menu").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    if (dialog.returnValue !== "navigate" && lastFocus?.isConnected) lastFocus.focus({preventScroll:true});
    dialog.returnValue = "";
  });
  search.addEventListener("input", draw);
  dialog.addEventListener("keydown", event => {
    if (event.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      dialog.close();
      return;
    }
    const buttons = [...results.querySelectorAll("button")];
    const position = buttons.indexOf(event.target);
    if (event.target === search && event.key === "Enter" && buttons.length === 1) {
      event.preventDefault();
      buttons[0].click();
    } else if (event.key === "ArrowDown" && (event.target === search || position >= 0) && buttons.length) {
      event.preventDefault();
      buttons[(position + 1) % buttons.length].focus();
    } else if (event.key === "ArrowUp" && position >= 0) {
      event.preventDefault();
      (buttons[position - 1] || search).focus();
    }
  });
  document.addEventListener("keydown", event => {
    if (!event.isComposing && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]")) {
      event.preventDefault();
      open();
    }
  });

  function finishFocus() {
    if (priorPane === undefined) return;
    document.body.removeAttribute("data-focus");
    focus.setAttribute("aria-pressed", "false");
    focus.textContent = "Focus view";
    window.TTWorkspace.setCollapsed(priorPane);
    priorPane = undefined;
  }
  focus.addEventListener("click", () => {
    if (priorPane !== undefined) {
      finishFocus();
    } else {
      priorPane = get("workspace-split").dataset.collapsed === "true";
      document.body.dataset.focus = "true";
      focus.setAttribute("aria-pressed", "true");
      focus.textContent = "Exit focus view";
      window.TTWorkspace.setCollapsed(true);
    }
  });
  window.addEventListener("texttrace:view-change", event => {
    if (event.detail !== "detector") finishFocus();
  });
});
