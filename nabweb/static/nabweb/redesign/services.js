const messages = document.getElementById("service-errors").dataset;
const pageUrl = new URL(window.location.href);
if (pageUrl.searchParams.has("saved")) {
  pageUrl.searchParams.delete("saved");
  document.getElementById("service-message").hidden = false;
  history.replaceState(null, "", pageUrl);
}

function csrf(container) {
  return container.querySelector('input[name="csrfmiddlewaretoken"]').value;
}

async function request(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = "";
    if ((response.headers.get("content-type") || "").includes("json")) {
      const body = await response.json();
      detail = body.message || "";
    }
    const failure = new Error(detail || messages.failed);
    failure.status = response.status;
    throw failure;
  }
  return response;
}

function saved() {
  const url = new URL(window.location.href);
  url.searchParams.set("saved", "1");
  window.location.assign(url);
}

function formValues(form) {
  const data = new FormData(form);
  form.querySelectorAll('input[type="checkbox"][name]').forEach((input) => {
    data.set(input.name, String(input.checked));
  });
  return data;
}

updateClock();
document.querySelectorAll("[data-service-form]").forEach((form) => {
  const bar = form.querySelector(".savebar");
  const error = form.querySelector(".service-error");
  const snapshot = () => JSON.stringify([...formValues(form).entries()]);
  const initial = snapshot();
  const updateDirty = () => { bar.hidden = snapshot() === initial; };
  form.addEventListener("input", updateDirty);
  form.addEventListener("change", updateDirty);
  form.addEventListener("reset", () => {
    setTimeout(() => {
      updateClock();
      updateDirty();
      error.hidden = true;
    }, 0);
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    const submit = bar.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      await request(form.action, {
        method: "POST",
        headers: {"X-CSRFToken": csrf(form)},
        body: formValues(form),
      });
      saved();
    } catch (failure) {
      console.error("Service settings failed", failure);
      error.textContent = failure.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });
});

function updateClock() {
  const perDay = document.getElementById("per-day");
  if (!perDay) return;
  document.querySelectorAll("[data-schedule]").forEach((row) => {
    row.hidden = (row.dataset.schedule === "per-day") !== perDay.checked;
    const inputs = row.querySelectorAll('input[type="time"]');
    inputs.forEach((input) => { input.disabled = row.hidden; });
    const bar = row.querySelector(".bar");
    const minutes = (value) => {
      const [hour, minute] = value.split(":").map(Number);
      return hour * 60 + minute;
    };
    const start = minutes(inputs[0].value) / 14.4;
    const end = minutes(inputs[1].value) / 14.4;
    bar.replaceChildren();
    const segment = (left, right) => {
      const part = document.createElement("i");
      part.style.left = `${left}%`;
      part.style.width = `${right - left}%`;
      bar.append(part);
    };
    if (inputs[0].value && inputs[1].value) {
      if (start < end) segment(start, end);
      else { segment(0, end); segment(start, 100); }
    }
  });
  document.getElementById("copy-monday").hidden = !perDay.checked;
}
document.querySelectorAll('[data-schedule] input, input[name="settings_per_day"]')
  .forEach((input) => input.addEventListener("input", updateClock));
document.getElementById("copy-monday")?.addEventListener("click", () => {
  const monday = document.querySelector('[data-schedule="per-day"]');
  const source = monday.querySelectorAll("input");
  document.querySelectorAll('[data-schedule="per-day"]').forEach((day) => {
    day.querySelectorAll("input").forEach((input, index) => {
      input.value = source[index].value;
      input.dispatchEvent(new Event("input", {bubbles: true}));
    });
  });
});
document.getElementById("location-search-button")?.addEventListener("click", async () => {
  const input = document.getElementById("location-search");
  const error = document.getElementById("location-error");
  const results = document.getElementById("location-results");
  const select = document.getElementById("location-choice");
  const button = document.getElementById("location-search-button");
  if (!input.value.trim()) { input.focus(); return; }
  button.disabled = true;
  error.hidden = true;
  results.hidden = true;
  select.replaceChildren(new Option(messages.choose, ""));
  select.dispatchEvent(new Event("change", {bubbles: true}));
  try {
    const response = await request(`/nabweatherd/settings?q=${encodeURIComponent(input.value.trim())}`);
    const places = await response.json();
    if (!places.length) {
      error.textContent = messages.noResults;
      error.hidden = false;
    } else {
      places.forEach((place) => select.add(new Option(place.text, place.value)));
      results.hidden = false;
      select.focus();
    }
  } catch (failure) {
    console.error("Location search failed", failure);
    error.textContent = messages.searchFailed;
    error.hidden = false;
  } finally {
    button.disabled = false;
  }
});

const mastodon = document.getElementById("mastodon-settings");
if (mastodon) {
  const error = document.getElementById("mastodon-error");
  const token = csrf(mastodon);
  let busy = false;
  async function perform(url, options, onSuccess = () => window.location.reload()) {
    if (busy) return;
    busy = true;
    const buttons = mastodon.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    error.hidden = true;
    try {
      const response = await request(url, {
        ...options,
        headers: {"X-CSRFToken": token, ...options.headers},
      });
      await onSuccess(response);
    } catch (failure) {
      console.error("Mastodon request failed", failure);
      if (url === "/nabmastodond/login" && [401, 404].includes(failure.status)) {
        window.location.reload();
        return;
      }
      error.textContent = failure.message || mastodon.dataset.error;
      error.hidden = false;
    } finally {
      busy = false;
      buttons.forEach((button) => { button.disabled = false; });
    }
  }
  document.getElementById("mastodon-connect")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    data.set("location", window.location.href);
    perform("/nabmastodond/connect", {method: "POST", body: data}, async (response) => {
      const result = await response.json();
      if (result.status !== "ok" || !result.request_url) throw new Error(mastodon.dataset.error);
      window.location.assign(result.request_url);
    });
  });
  document.getElementById("mastodon-propose")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const spouse = new FormData(event.currentTarget).get("spouse");
    perform("/nabmastodond/wedding", {
      method: "PUT", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({spouse}),
    });
  });
  document.getElementById("mastodon-disconnect")?.addEventListener("submit", (event) => {
    event.preventDefault();
    if (window.confirm(event.submitter.dataset.confirm)) {
      perform("/nabmastodond/connect", {method: "DELETE"});
    }
  });
  mastodon.querySelectorAll("[data-wedding]").forEach((button) => {
    button.addEventListener("click", () => {
      if (button.dataset.confirm && !window.confirm(button.dataset.confirm)) return;
      const spouse = mastodon.dataset.spouse;
      if (button.dataset.wedding === "delete") {
        perform("/nabmastodond/wedding", {
          method: "DELETE", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({spouse}),
        });
      } else {
        const body = new URLSearchParams({spouse, accept: String(button.dataset.wedding === "accept")});
        perform("/nabmastodond/wedding", {method: "POST", body});
      }
    });
  });
  if (mastodon.dataset.connected === "true") {
    perform("/nabmastodond/login", {method: "GET"}, async (response) => {
      const result = await response.json();
      if (result.result === "updated") window.location.reload();
    });
  }
}
