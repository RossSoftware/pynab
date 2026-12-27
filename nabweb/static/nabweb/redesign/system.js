const messages = document.getElementById("system-messages").dataset;
const csrfInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
const csrfToken = csrfInput ? csrfInput.value : "";

async function jsonRequest(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok || data.status === "error") {
    throw new Error(data.message || messages.failed);
  }
  return data;
}

if (location.hash) {
  const target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (target && document.getElementById("rabbit-settings")?.contains(target)) {
    document.getElementById("system-layout").dataset.open = "true";
    target.focus();
  }
}

const rabbitForm = document.getElementById("rabbit-settings");
if (rabbitForm) {
  const bar = rabbitForm.querySelector(".savebar");
  const select = document.getElementById("location-choice");
  const search = document.getElementById("location-search");
  const error = document.getElementById("location-error");
  const searchButton = document.getElementById("location-search-button");
  const initial = JSON.stringify([...new FormData(rabbitForm).entries()]);
  const updateDirty = () => {
    bar.hidden = JSON.stringify([...new FormData(rabbitForm).entries()]) === initial;
  };
  rabbitForm.addEventListener("input", updateDirty);
  rabbitForm.addEventListener("change", updateDirty);
  rabbitForm.addEventListener("reset", (event) => {
    event.preventDefault();
    location.assign("/system-info/?section=rabbit");
  });
  search.addEventListener("input", () => {
    select.value = "";
    select.hidden = true;
    error.hidden = true;
    updateDirty();
  });
  rabbitForm.addEventListener("submit", () => {
    bar.querySelector('[type="submit"]').disabled = true;
  });
  searchButton.addEventListener("click", async () => {
    if (!search.value.trim()) { search.focus(); return; }
    searchButton.disabled = true;
    error.hidden = true;
    try {
      const response = await fetch(`/nabweatherd/settings?q=${encodeURIComponent(search.value.trim())}`);
      if (!response.ok) throw new Error(messages.searchFailed);
      const places = await response.json();
      if (!places.length) {
        error.textContent = messages.noResults;
        error.hidden = false;
      } else {
        select.replaceChildren(new Option(messages.choose, ""));
        places.forEach((place) => select.add(new Option(place.text, place.value)));
        select.hidden = false;
        select.focus();
        updateDirty();
      }
    } catch (failure) {
      console.error("Location search failed", failure);
      error.textContent = messages.searchFailed;
      error.hidden = false;
    } finally {
      searchButton.disabled = false;
    }
  });
}

document.querySelectorAll(".hardware-test").forEach((button) => {
  button.addEventListener("click", async () => {
    const result = document.getElementById("hardware-result");
    button.disabled = true;
    result.hidden = false;
    result.textContent = messages.testing;
    try {
      await jsonRequest(button.dataset.url, {
        method: "POST", headers: {"X-CSRFToken": csrfToken},
      });
      result.textContent = messages.tested;
    } catch (failure) {
      console.error("Hardware test failed", failure);
      result.textContent = failure.message;
    } finally {
      button.disabled = false;
    }
  });
});

const microphone = document.getElementById("microphone");
if (microphone) {
  const gain = document.getElementById("microphone-gain");
  const gainValue = document.getElementById("microphone-gain-value");
  const save = document.getElementById("microphone-save");
  const start = document.getElementById("microphone-start");
  const level = document.getElementById("microphone-level");
  const result = document.getElementById("microphone-result");
  const clipping = document.getElementById("microphone-clipping");
  let editing = false;
  let timer = null;
  let generation = 0;

  function display(data) {
    if (!editing) {
      gain.value = data.gain;
      gainValue.value = data.gain;
    }
    gain.disabled = false;
    save.disabled = false;
    level.value = data.test.level;
    const active = ["starting", "recording", "playing"].includes(data.test.state);
    start.disabled = active;
    result.textContent = microphone.dataset[data.test.state] || microphone.dataset.ready;
    clipping.hidden = data.test.peak < 99;
    clipping.textContent = microphone.dataset.clipping;
    if (active) timer = setTimeout(refresh, 300);
  }

  async function refresh() {
    const request = ++generation;
    try {
      const data = await jsonRequest(microphone.dataset.url, {cache: "no-store"});
      if (request === generation) display(data);
    } catch (failure) {
      if (request !== generation) return;
      console.error("Microphone status failed", failure);
      result.textContent = failure.message;
      start.disabled = true;
    }
  }

  async function send(action, value) {
    const body = new URLSearchParams({action});
    if (value !== undefined) body.set("gain", value);
    return jsonRequest(microphone.dataset.url, {
      method: "POST", headers: {"X-CSRFToken": csrfToken}, body,
    });
  }

  gain.addEventListener("input", () => {
    editing = true;
    gainValue.value = gain.value;
  });
  save.addEventListener("click", async () => {
    generation++;
    clearTimeout(timer);
    save.disabled = true;
    start.disabled = true;
    try {
      const data = await send("gain", gain.value);
      editing = false;
      display(data);
    } catch (failure) {
      result.textContent = failure.message;
      save.disabled = false;
      start.disabled = false;
    }
  });
  start.addEventListener("click", async () => {
    generation++;
    clearTimeout(timer);
    start.disabled = true;
    save.disabled = true;
    result.textContent = microphone.dataset.starting;
    try {
      display(await send("start"));
    } catch (failure) {
      result.textContent = failure.message;
      start.disabled = false;
      save.disabled = false;
    }
  });
  refresh();
}

document.querySelectorAll(".power-action").forEach((button) => {
  button.addEventListener("click", async () => {
    if (!window.confirm(button.dataset.confirm)) return;
    const buttons = document.querySelectorAll(".power-action");
    const result = document.getElementById("power-result");
    buttons.forEach((item) => { item.disabled = true; });
    result.hidden = false;
    try {
      await jsonRequest(button.dataset.url, {
        method: "POST", headers: {"X-CSRFToken": csrfToken},
      });
      result.textContent = button.dataset.message;
    } catch (failure) {
      console.error("Power request failed", failure);
      result.textContent = failure.message;
      buttons.forEach((item) => { item.disabled = false; });
    }
  });
});

const updates = document.getElementById("updates");
if (updates) {
  const summary = document.getElementById("update-summary");
  const warning = document.getElementById("update-warning");
  const start = document.getElementById("start-update");
  const check = document.getElementById("check-updates");
  const progress = document.getElementById("update-progress");
  const step = document.getElementById("update-step");
  let localChanges = false;
  let pynab = null;
  let incomplete = false;

  async function loadRepositories() {
    for (const row of updates.querySelectorAll(".repository")) {
      const status = row.querySelector(".repository-status");
      try {
        const response = await fetch(`/upgrade/info/${encodeURIComponent(row.dataset.repository)}?format=json`);
        if (!response.ok) throw new Error(messages.failed);
        const info = await response.json();
        row.querySelector(".repository-version").textContent =
          [info.tag, info.branch].filter(Boolean).join(" · ");
        if (info.status !== "ok") {
          status.textContent = info.message || updates.dataset.unknown;
          incomplete = true;
        } else {
          status.textContent = info.commits_count > 0
            ? `${info.commits_count} ${updates.dataset.ready}`
            : updates.dataset.current;
        }
        const warnings = [];
        if (info.local_changes) {
          localChanges = true;
          warnings.push(updates.dataset.local);
        }
        if (info.local_commits_count > 0) warnings.push(updates.dataset.commits);
        row.querySelector(".repository-warning").textContent = warnings.join(" ");
        if (row.dataset.repository === "pynab") pynab = info;
      } catch (failure) {
        console.error("Repository check failed", failure);
        status.textContent = failure.message;
        incomplete = true;
      }
    }
    if (!pynab) {
      summary.textContent = updates.dataset.unknown;
      return;
    }
    summary.textContent = pynab.status !== "ok" ? updates.dataset.unknown :
      pynab.commits_count > 0 ? `${pynab.commits_count} ${updates.dataset.ready}` : updates.dataset.current;
    if (pynab.info_date) {
      const date = new Date(pynab.info_date);
      if (!Number.isNaN(date.valueOf())) {
        document.getElementById("update-last-check").textContent =
          `${updates.dataset.checked}: ${date.toLocaleString()}`;
      }
    }
    if (pynab.upstream_branch === "") warning.textContent = updates.dataset.localBranch;
    else if (pynab.upstream_branch && pynab.upstream_branch !== "origin/release") warning.textContent = updates.dataset.otherBranch;
    start.disabled = pynab.status !== "ok" || !(pynab.commits_count > 0) ||
      pynab.local_commits_count !== 0 || !pynab.upstream_branch;
  }

  check.addEventListener("click", async () => {
    check.disabled = true;
    start.disabled = true;
    try {
      await jsonRequest("/upgrade/checknow", {
        method: "POST", headers: {"X-CSRFToken": csrfToken},
      });
      location.reload();
    } catch (failure) {
      console.error("Update check failed", failure);
      warning.textContent = failure.message;
      check.disabled = false;
    }
  });

  let sawRunning = false;
  async function pollUpdate() {
    try {
      const data = await jsonRequest("/upgrade/now", {cache: "no-store"});
      if (data.status === "done") {
        step.textContent = sawRunning ? updates.dataset.finished : updates.dataset.noStart;
        check.disabled = false;
        return;
      }
      if (data.status !== "ok") throw new Error(messages.failed);
      sawRunning = true;
      step.textContent = data.message;
      setTimeout(pollUpdate, 2000);
    } catch (failure) {
      console.warn("Update status unavailable", failure);
      step.textContent = updates.dataset.reconnecting;
      setTimeout(pollUpdate, 5000);
    }
  }

  start.addEventListener("click", async () => {
    const confirmation = incomplete
      ? updates.dataset.confirmIncomplete
      : localChanges ? updates.dataset.confirmLocal : updates.dataset.confirm;
    if (!window.confirm(confirmation)) return;
    start.disabled = true;
    check.disabled = true;
    progress.hidden = false;
    step.textContent = updates.dataset.reconnecting;
    try {
      await jsonRequest("/upgrade/now", {
        method: "POST", headers: {"X-CSRFToken": csrfToken},
      });
      setTimeout(pollUpdate, 1000);
    } catch (failure) {
      console.error("Could not start update", failure);
      step.textContent = failure.message;
      start.disabled = false;
      check.disabled = false;
    }
  });
  loadRepositories();
}

const nabblockly = document.getElementById("nabblockly-link");
if (nabblockly) {
  const url = new URL(location.href);
  url.port = "8080";
  url.pathname = "/";
  url.search = "";
  url.hash = "";
  nabblockly.href = url.href;
}
