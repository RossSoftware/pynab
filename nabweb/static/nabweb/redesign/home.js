const form = document.getElementById("quick-actions");
const buttons = [...form.querySelectorAll(".action")];
const message = document.getElementById("action-message");
let actionPending = false;
let currentState = "offline";

function showState(data) {
  currentState = data.state;
  document.body.dataset.state = data.state;
  document.getElementById("state-title").textContent = form.dataset[data.state];
  let detail = form.dataset[data.state + "Detail"] || "";
  if (data.scheduled_time && (data.state === "idle" || data.state === "asleep")) {
    detail = form.dataset[data.state === "idle" ? "sleep" : "wake"]
      .replace("%(time)s", data.scheduled_time);
  }
  document.getElementById("state-detail").textContent = detail;
  if (data.name !== undefined) {
    const name = document.getElementById("rabbit-name");
    name.replaceChildren();
    if (data.name) {
      name.textContent = data.name;
    } else {
      const link = document.createElement("a");
      link.href = "/system-info/#id_name";
      link.textContent = form.dataset.name;
      name.append(link);
    }
  }
  document.getElementById("role").hidden = !data.coordinator;
  buttons.forEach((button) => { button.disabled = data.state !== "idle" || actionPending; });
}

async function poll() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 4000);
  try {
    const response = await fetch(form.dataset.statusUrl, {
      cache: "no-store", signal: controller.signal,
    });
    if (!response.ok) throw new Error("Status request failed");
    const data = await response.json();
    if (!["idle", "asleep", "playing", "recording", "interactive", "offline"].includes(data.state)) {
      throw new Error("Invalid status response");
    }
    showState(data);
  } catch (error) {
    console.warn("Could not check rabbit status", error);
    showState({state: "offline", coordinator: false});
  } finally {
    clearTimeout(timeout);
    setTimeout(poll, 5000);
  }
}

buttons.forEach((button) => button.addEventListener("click", async () => {
  if (currentState !== "idle" || actionPending) return;
  actionPending = true;
  buttons.forEach((item) => { item.disabled = true; });
  message.textContent = "";
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const body = new URLSearchParams();
    if (button.dataset.value) body.set("type", button.dataset.value);
    const response = await fetch(button.dataset.url, {
      method: "PUT",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value,
      },
      body,
      signal: controller.signal,
    });
    if (!response.ok || (await response.json()).status !== "ok") {
      throw new Error("Action request failed");
    }
    message.textContent = form.dataset.sent;
  } catch (error) {
    console.error("Could not request rabbit action", error);
    message.textContent = form.dataset.error;
  } finally {
    clearTimeout(timeout);
    actionPending = false;
    buttons.forEach((item) => { item.disabled = currentState !== "idle"; });
  }
}));

poll();
