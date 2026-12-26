const nfc = document.getElementById("nfc");
const text = nfc.dataset;
const csrf = nfc.querySelector('input[name="csrfmiddlewaretoken"]').value;
const headers = {"X-CSRFToken": csrf};
let waiting = false;

async function request(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || text.failed);
  return data;
}

async function cancelWait(button, status) {
  button.disabled = true;
  try {
    const result = await request(text.cancelUrl, {method: "POST", headers});
    if (result.status !== "ok") throw new Error(result.message || text.failed);
  } catch (error) {
    console.error("Could not cancel tag operation", error);
    status.textContent = error.message;
    status.hidden = false;
    button.disabled = false;
  }
}

window.addEventListener("pagehide", () => {
  if (waiting) {
    const data = new FormData();
    data.append("csrfmiddlewaretoken", csrf);
    navigator.sendBeacon(text.cancelUrl, data);
  }
});

function resultMessage(result) {
  if (result.status === "timeout") return text.timeout;
  if (result.status === "removed") return text.removed;
  if (result.status === "other-tag") return text.other;
  if (result.status === "unsupported") return text.unsupported;
  return result.message || `${text.failed} (${result.status})`;
}

const setup = document.getElementById("tag-setup");
if (setup) {
  const notice = document.getElementById("nfc-notice");
  const scanPanel = document.getElementById("scan-panel");
  const scanVisual = document.getElementById("scan-visual");
  const scanTitle = document.getElementById("scan-title");
  const scanTitleInitial = scanTitle.textContent;
  const cancel = document.getElementById("cancel-wait");
  const scanAgain = document.getElementById("scan-again");
  const fields = document.getElementById("setup-fields");
  const save = document.getElementById("save-tag");
  const nameInput = document.getElementById("new-tag-name");
  const pictureToggle = document.getElementById("picture-toggle");
  const pictures = document.getElementById("pictures");
  const pictureImage = document.getElementById("chosen-picture");
  const pictureName = document.getElementById("picture-name");
  const options = document.getElementById("tag-options");
  const optionsRetry = document.getElementById("options-retry-row");
  const scanOther = document.getElementById("scan-other");
  const done = document.getElementById("tag-done");
  const doneLink = document.getElementById("done-link");
  const retryConfig = document.getElementById("retry-config");
  const karotzPictures = JSON.parse(document.getElementById("karotz-pictures").textContent);
  const storedApps = new Set(["nabradio", "nabwebhook", "nabiftttd"]);
  let event = null;
  let picture = "255";
  let optionsReady = false;
  let optionsVersion = 0;
  let saving = false;
  let writeUncertain = false;
  let savedOptions = null;
  let recorded = true;

  function showNotice(message) {
    notice.textContent = message;
    notice.hidden = !message;
  }

  function setStep(current) {
    const names = ["scan", "choose", "save"];
    nfc.querySelectorAll("[data-step]").forEach((item) => {
      const index = names.indexOf(item.dataset.step);
      item.classList.toggle("past", index < names.indexOf(current));
      if (item.dataset.step === current) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    });
  }

  function showPicture(value) {
    const item = [...pictures.querySelectorAll("[data-picture]")]
      .find((button) => button.dataset.picture === String(value)) ||
      pictures.querySelector('[data-picture="255"]');
    picture = item.dataset.picture;
    pictureName.textContent = item.dataset.name;
    pictureImage.src = item.querySelector("img").src;
  }

  pictureToggle.addEventListener("click", () => {
    pictures.hidden = !pictures.hidden;
    pictureToggle.setAttribute("aria-expanded", String(!pictures.hidden));
  });
  pictures.addEventListener("click", (click) => {
    const item = click.target.closest("[data-picture]");
    if (!item) return;
    showPicture(item.dataset.picture);
    pictures.hidden = true;
    pictureToggle.setAttribute("aria-expanded", "false");
    pictureToggle.focus();
  });

  function updateBook() {
    const book = options.querySelector("#bookSel");
    if (!book) return;
    options.querySelectorAll(".voice-sel").forEach((select) => {
      const active = select.dataset.book === book.value;
      select.classList.toggle("d-none", !active);
      select.disabled = !active;
      if (active) {
        select.name = "voice";
        select.id = "voiceSel";
      } else {
        select.removeAttribute("name");
        select.removeAttribute("id");
      }
    });
    const image = options.querySelector("#bookImage");
    if (image) image.src = `/static/nabbookd/books/${encodeURIComponent(book.value)}.jpg`;
  }

  async function loadOptions(app, data = "") {
    const version = ++optionsVersion;
    options.replaceChildren();
    optionsRetry.hidden = true;
    optionsReady = false;
    save.disabled = true;
    if (!app) return;
    if (app === "255") {
      optionsReady = true;
      save.disabled = writeUncertain;
      return;
    }
    try {
      const query = new URLSearchParams({uid: event.uid, data});
      const response = await fetch(`/${encodeURIComponent(app)}/rfid-data?${query}`);
      if (!response.ok) throw new Error(text.optionsFailed);
      const html = await response.text();
      if (version !== optionsVersion) return;
      options.innerHTML = html;
      options.querySelectorAll("script").forEach((script) => script.remove());
      const book = options.querySelector("#bookSel");
      if (book) {
        book.addEventListener("change", updateBook);
        updateBook();
      }
      optionsReady = true;
      save.disabled = writeUncertain;
    } catch (error) {
      if (version !== optionsVersion) return;
      console.error("Could not load tag settings", error);
      showNotice(text.optionsFailed);
      optionsRetry.hidden = false;
    }
  }

  document.getElementById("retry-options").addEventListener("click", () => {
    const app = setup.querySelector('input[name="app"]:checked')?.value;
    showNotice("");
    loadOptions(app, app === event.app ? event.data || "" : "");
  });

  setup.addEventListener("change", (change) => {
    if (change.target.name === "app") {
      showNotice(writeUncertain ? text.writeUncertain : "");
      loadOptions(change.target.value);
    }
  });

  function choose(tag) {
    event = tag;
    setStep("choose");
    scanPanel.hidden = true;
    setup.hidden = false;
    done.hidden = true;
    fields.disabled = false;
    save.hidden = false;
    pictures.hidden = true;
    pictureToggle.setAttribute("aria-expanded", "false");
    const known = [...document.querySelectorAll(".tag-list-item")]
      .find((item) => item.dataset.uid === tag.uid);
    nameInput.value = known ? known.dataset.name : "";
    const karotz = tag.tag_info && tag.tag_info.karotz;
    const key = karotz && (karotz.type === "bookz"
      ? `bookz/${karotz.pict}` : `${karotz.type}/${karotz.color}`);
    showPicture(tag.picture || karotzPictures[key] || "255");
    const app = tag.locked ? tag.app || "255" : text.preset || tag.app || "255";
    const radio = [...setup.querySelectorAll('input[name="app"]')]
      .find((item) => item.value === app);
    setup.querySelectorAll('input[name="app"]').forEach((item) => { item.checked = false; });
    if (radio) radio.checked = true;
    showNotice(tag.locked ? text.readonly :
      tag.support === "foreign-data" ? text.foreign : !radio ? text.unknownApp : "");
    loadOptions(radio ? app : "", app === tag.app ? tag.data || "" : "");
    if (tag.locked) {
      fields.disabled = true;
      save.hidden = true;
    }
  }

  async function scan() {
    if (waiting || saving) return;
    event = null;
    writeUncertain = false;
    optionsVersion++;
    setStep("scan");
    setup.hidden = true;
    done.hidden = true;
    scanPanel.hidden = false;
    scanVisual.hidden = false;
    scanTitle.textContent = scanTitleInitial;
    scanAgain.hidden = true;
    cancel.hidden = false;
    cancel.disabled = false;
    showNotice("");
    waiting = true;
    try {
      const result = await request(text.readUrl, {method: "POST", headers});
      if (result.status === "ok") {
        const tag = result.event;
        if (text.expectedUid && tag.uid !== text.expectedUid) {
          showNotice(text.other);
        } else if (tag.support === "formatted" ||
          (!tag.locked && ["empty", "foreign-data"].includes(tag.support))) {
          choose(tag);
          return;
        } else {
          showNotice(tag.locked || tag.support === "locked"
            ? text.locked : `${text.unknown} (${tag.uid})`);
        }
      } else if (result.status !== "canceled") {
        showNotice(resultMessage(result));
      }
    } catch (error) {
      console.error("Tag scan failed", error);
      showNotice(error.message || text.failed);
    } finally {
      waiting = false;
      cancel.hidden = true;
      scanAgain.hidden = false;
      scanVisual.hidden = true;
    }
  }
  scanAgain.addEventListener("click", scan);
  scanOther.addEventListener("click", () => {
    text.expectedUid = "";
    scan();
  });
  cancel.addEventListener("click", () => cancelWait(cancel, notice));

  function validateOptions(app) {
    const url = options.querySelector(app === "nabradio" ? "#streaming_url" : "#webhook_url");
    if (["nabradio", "nabwebhook"].includes(app)) {
      try {
        const parsed = new URL(url.value.trim());
        if (!["http:", "https:"].includes(parsed.protocol)) throw new Error();
      } catch {
        showNotice(text.invalidUrl);
        url.focus();
        return false;
      }
    }
    const ifttt = options.querySelector("#event_name");
    if (app === "nabiftttd" && !/^\S+$/.test(ifttt.value)) {
      showNotice(text.invalidEvent);
      ifttt.focus();
      return false;
    }
    return true;
  }

  async function saveStoredOptions() {
    retryConfig.disabled = true;
    try {
      const result = await request(savedOptions.url, {
        method: "POST", headers, body: savedOptions.body,
      });
      if (typeof result.data !== "string") throw new Error(text.configFailed);
      retryConfig.hidden = true;
      showNotice(recorded ? text.written : text.notRecorded);
    } catch (error) {
      console.error("Could not save tag action settings", error);
      showNotice(`${text.configFailed}${recorded ? "" : ` ${text.notRecorded}`}`);
      retryConfig.hidden = false;
    } finally {
      retryConfig.disabled = false;
    }
  }
  retryConfig.addEventListener("click", saveStoredOptions);

  setup.addEventListener("submit", async (submit) => {
    submit.preventDefault();
    if (!event || event.locked || waiting || saving || writeUncertain || !optionsReady) return;
    const selected = setup.querySelector('input[name="app"]:checked');
    if (!selected) return showNotice(text.chooseAction);
    const app = selected.value;
    if (!validateOptions(app)) return;
    if (event.support === "foreign-data" && !window.confirm(text.foreignConfirm)) return;
    saving = true;
    save.disabled = true;
    scanOther.disabled = true;
    showNotice("");
    let writeStarted = false;
    try {
      const formData = new FormData(setup);
      fields.disabled = true;
      let data = "";
      savedOptions = null;
      if (storedApps.has(app)) {
        data = "DATA_IN_LOCAL_DB";
        savedOptions = {url: `/${encodeURIComponent(app)}/rfid-data`, body: formData};
      } else if (app !== "255") {
        const result = await request(`/${encodeURIComponent(app)}/rfid-data`, {
          method: "POST", headers, body: formData,
        });
        if (typeof result.data !== "string") throw new Error(text.failed);
        data = result.data;
      }
      const body = new URLSearchParams({
        tech: event.tech, uid: event.uid, picture, app, data,
        name: nameInput.value,
        karotz: event.tag_info && event.tag_info.karotz
          ? JSON.stringify(event.tag_info.karotz) : "",
      });
      setStep("save");
      setup.hidden = true;
      scanPanel.hidden = false;
      scanVisual.hidden = false;
      scanTitle.textContent = text.holdAgain;
      cancel.hidden = false;
      cancel.disabled = false;
      scanAgain.hidden = true;
      showNotice(text.saving);
      waiting = true;
      writeStarted = true;
      let result;
      try {
        result = await request(text.writeUrl, {method: "POST", headers, body});
      } finally {
        waiting = false;
        cancel.hidden = true;
      }
      if (result.status !== "ok") {
        setStep("choose");
        scanPanel.hidden = true;
        setup.hidden = false;
        writeUncertain = result.status === "uncertain";
        showNotice(writeUncertain ? text.writeUncertain :
          result.status === "canceled" ? "" : resultMessage(result));
        return;
      }
      recorded = result.recorded !== false;
      scanPanel.hidden = true;
      doneLink.href = recorded ? `/rfid/?tag=${encodeURIComponent(event.uid)}` : "/rfid/";
      retryConfig.hidden = true;
      if (savedOptions) await saveStoredOptions();
      else showNotice(recorded ? text.written : text.notRecorded);
      done.hidden = false;
    } catch (error) {
      console.error("Tag write failed", error);
      setStep("choose");
      scanPanel.hidden = true;
      setup.hidden = false;
      writeUncertain = writeStarted;
      showNotice(writeUncertain ? text.writeUncertain : error.message || text.failed);
    } finally {
      saving = false;
      fields.disabled = false;
      scanOther.disabled = false;
      save.disabled = !optionsReady || writeUncertain;
    }
  });

  if (text.available === "true") scan();
  else {
    showNotice(text.unavailable);
    scanVisual.hidden = true;
    scanAgain.hidden = false;
  }
}

const detail = document.getElementById("tag-detail");
if (detail) {
  const status = document.getElementById("detail-status");
  const rename = document.getElementById("rename-tag");
  const input = document.getElementById("tag-name");
  const bar = rename.querySelector(".savebar");
  const erase = document.getElementById("erase-tag");
  const forget = document.getElementById("forget-tag");
  const cancel = document.getElementById("cancel-reset");
  let initial = input.value;

  rename.addEventListener("input", () => { bar.hidden = input.value.trim() === initial; });
  rename.addEventListener("reset", () => { bar.hidden = true; });
  rename.addEventListener("submit", async (submit) => {
    submit.preventDefault();
    const button = rename.querySelector('[type="submit"], button:not([type])');
    button.disabled = true;
    try {
      const result = await request(detail.dataset.url, {
        method: "POST", headers, body: new FormData(rename),
      });
      if (result.status !== "ok") throw new Error(result.message || text.failed);
      input.value = result.name;
      input.defaultValue = result.name;
      initial = result.name;
      bar.hidden = true;
      status.textContent = text.nameSaved;
      status.hidden = false;
      const selected = document.querySelector(".tag-list-item[aria-current]");
      if (result.name && selected) {
        selected.querySelector("strong").textContent = result.name;
        document.querySelector(".tag-head h2").textContent = result.name;
      } else {
        location.reload();
      }
    } catch (error) {
      console.error("Could not rename tag", error);
      status.textContent = error.message || text.failed;
      status.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
  forget.addEventListener("click", async () => {
    if (!window.confirm(text.forgetConfirm)) return;
    forget.disabled = true;
    try {
      const result = await request(detail.dataset.url, {method: "DELETE", headers});
      if (result.status !== "ok") throw new Error(result.message || text.failed);
      location.assign("/rfid/");
    } catch (error) {
      console.error("Could not remove tag", error);
      status.textContent = error.message || text.failed;
      status.hidden = false;
      forget.disabled = false;
    }
  });
  erase.addEventListener("click", async () => {
    if (!window.confirm(text.resetConfirm)) return;
    erase.disabled = true;
    forget.disabled = true;
    cancel.hidden = false;
    cancel.disabled = false;
    status.textContent = text.erasing;
    status.hidden = false;
    waiting = true;
    try {
      const result = await request(detail.dataset.resetUrl, {method: "POST", headers});
      if (result.status === "ok") location.assign("/rfid/");
      else status.textContent = result.status === "canceled" ? "" :
        result.status === "uncertain" ? text.eraseUncertain : resultMessage(result);
    } catch (error) {
      console.error("Could not erase tag", error);
      status.textContent = text.eraseUncertain;
    } finally {
      waiting = false;
      cancel.hidden = true;
      erase.disabled = false;
      forget.disabled = false;
    }
  });
  cancel.addEventListener("click", () => cancelWait(cancel, status));
}
