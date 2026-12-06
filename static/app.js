"use strict";

/* ================================================================ Hilfsfunktionen */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const MEAL_TYPES = {
  fruehstueck: "Frühstück",
  mittag: "Mittagessen",
  abend: "Abendessen",
  snack: "Snack",
};
const MEAL_ICONS = { fruehstueck: "🥐", mittag: "🍽️", abend: "🍲", snack: "🍎" };
const numberFormat = new Intl.NumberFormat("de-DE");
const fmt = (n) => numberFormat.format(Math.round(n ?? 0));

const pad = (n) => String(n).padStart(2, "0");
const dateStr = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const todayStr = () => dateStr(new Date());
const parseDay = (s) => {
  const [y, m, d] = s.split("-").map(Number);
  return new Date(y, m - 1, d);
};
const shiftDay = (s, n) => {
  const d = parseDay(s);
  d.setDate(d.getDate() + n);
  return dateStr(d);
};
const nowLocal = () => {
  const d = new Date();
  return `${dateStr(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

function dayLabel(day) {
  if (day === todayStr()) return "Heute";
  if (day === shiftDay(todayStr(), -1)) return "Gestern";
  return parseDay(day).toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long" });
}

function shortDay(day) {
  return parseDay(day).toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "numeric" });
}

function guessMealType(time) {
  const hour = Number(time.slice(11, 13));
  if (hour >= 4 && hour < 11) return "fruehstueck";
  if (hour >= 11 && hour < 15) return "mittag";
  if (hour >= 17 && hour < 22) return "abend";
  return "snack";
}

function esc(value) {
  return String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
}

let toastTimer;
function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), isError ? 5000 : 2500);
}

async function api(path, { method = "GET", json, form } = {}) {
  const options = { method, headers: {}, credentials: "same-origin" };
  if (json !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(json);
  } else if (form) {
    options.body = form;
  }
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("Server nicht erreichbar. Bist du im richtigen Netzwerk?");
  }
  if (res.status === 401) {
    location.href = "/login";
    throw new Error("Bitte neu anmelden.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    let message = data && data.detail;
    if (Array.isArray(message)) message = "Ungültige Eingabe.";
    throw new Error(message || `Fehler ${res.status}`);
  }
  return data;
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = url;
  });
}

/** Verkleinert Fotos schon im Browser: schnellerer Upload, keine GPS-Daten. */
async function shrinkImage(file, maxEdge = 1600, quality = 0.85) {
  const url = URL.createObjectURL(file);
  try {
    const img = await loadImage(url);
    const scale = Math.min(1, maxEdge / Math.max(img.naturalWidth, img.naturalHeight));
    const width = Math.round(img.naturalWidth * scale);
    const height = Math.round(img.naturalHeight * scale);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(img, 0, 0, width, height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
    return blob || file;
  } catch {
    return file; // z. B. HEIC in Browsern ohne HEIC-Unterstützung – der Server versucht es dann selbst
  } finally {
    URL.revokeObjectURL(url);
  }
}

function setBusy(dialog, busyEl, busy) {
  if (busy) dialog.scrollTop = 0;
  busyEl.hidden = !busy;
  dialog.dataset.busy = busy ? "1" : "";
}

/* ================================================================ Zustand */

const state = {
  me: null,
  day: todayStr(),
  view: "day",
  dayRequest: 0,
  addPhoto: null,
  addPreviewUrl: null,
  currentMeal: null,
};

/* ================================================================ Tagesansicht */

async function loadDay() {
  const requestId = ++state.dayRequest;
  $("#day-label").textContent = dayLabel(state.day);
  $("#next-day").disabled = state.day >= todayStr();
  try {
    const data = await api(`/api/days/${state.day}`);
    if (requestId !== state.dayRequest) return; // inzwischen anderer Tag gewählt
    renderSummary(data);
    renderMeals(data.meals);
  } catch (err) {
    toast(err.message, true);
  }
}

function renderSummary(data) {
  const total = data.total_kcal;
  const goal = data.goal || 2000;
  const over = total > goal;
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  const progress = Math.min(total / goal, 1);
  const remainingText = over
    ? `${fmt(total - goal)} kcal über dem Ziel`
    : `Noch ${fmt(goal - total)} kcal übrig`;

  $("#summary").innerHTML = `
    <div class="ring-wrap ${over ? "over" : ""}">
      <svg class="ring" viewBox="0 0 120 120" aria-hidden="true">
        <circle class="ring-bg" cx="60" cy="60" r="${radius}"></circle>
        <circle class="ring-fg" cx="60" cy="60" r="${radius}"
          stroke-dasharray="${circumference}" stroke-dashoffset="${circumference * (1 - progress)}"
          ${total === 0 ? 'stroke-opacity="0"' : ""}></circle>
      </svg>
      <div class="ring-center">
        <strong>${fmt(total)}</strong>
        <span>von ${fmt(goal)} kcal</span>
      </div>
    </div>
    <div class="summary-side">
      <div class="remaining ${over ? "over" : ""}">${remainingText}</div>
      <div class="macros">
        <div class="macro"><i class="dot-protein"></i><span>Eiweiß</span><b>${fmt(data.protein_g)} g</b></div>
        <div class="macro"><i class="dot-carbs"></i><span>Kohlenhydrate</span><b>${fmt(data.carbs_g)} g</b></div>
        <div class="macro"><i class="dot-fat"></i><span>Fett</span><b>${fmt(data.fat_g)} g</b></div>
      </div>
    </div>`;
}

function mealTitle(meal) {
  return meal.dish_name || meal.description || "Mahlzeit";
}

function renderMeals(meals) {
  const list = $("#meal-list");
  $("#empty-day").hidden = meals.length > 0;
  list.innerHTML = meals
    .map((meal) => {
      const thumb = meal.thumb_url
        ? `<img src="${esc(meal.thumb_url)}" alt="" loading="lazy">`
        : `<span aria-hidden="true">${MEAL_ICONS[meal.meal_type] || "🍽️"}</span>`;
      const failed = meal.status !== "ok";
      const meta = failed
        ? `<div class="meal-meta error">Schätzung fehlgeschlagen – antippen</div>`
        : `<div class="meal-meta">${esc(meal.eaten_at.slice(11, 16))} · ${esc(MEAL_TYPES[meal.meal_type] || "")}</div>`;
      const kcal = meal.kcal == null ? "–" : fmt(meal.kcal);
      return `
        <li>
          <button class="meal" type="button" data-id="${meal.id}">
            <div class="meal-thumb">${thumb}</div>
            <div>
              <div class="meal-title">${esc(mealTitle(meal))}</div>
              ${meta}
            </div>
            <div class="meal-kcal">${kcal} <small>kcal</small></div>
          </button>
        </li>`;
    })
    .join("");
  state.meals = new Map(meals.map((m) => [m.id, m]));
}

/* ================================================================ Mahlzeit erfassen */

function openAddDialog() {
  const form = $("#form-add");
  form.reset();
  state.addPhoto = null;
  if (state.addPreviewUrl) URL.revokeObjectURL(state.addPreviewUrl);
  state.addPreviewUrl = null;
  $("#add-preview").hidden = true;
  $("#photo-pick").classList.remove("has-photo");
  $("#photo-hint").innerHTML = '<span class="photo-icon" aria-hidden="true">📷</span>Foto aufnehmen oder auswählen';

  const time = state.day === todayStr() ? nowLocal() : `${state.day}T12:00`;
  $("#add-time").value = time;
  $("#add-time").max = `${todayStr()}T23:59`;
  const type = guessMealType(time);
  $$('input[name="meal_type"]').forEach((r) => (r.checked = r.value === type));
  setBusy($("#dlg-add"), $("#add-busy"), false);
  $("#dlg-add").showModal();
}

async function onPhotoChosen(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const blob = await shrinkImage(file);
  state.addPhoto = blob;
  if (state.addPreviewUrl) URL.revokeObjectURL(state.addPreviewUrl);
  state.addPreviewUrl = URL.createObjectURL(blob);
  const preview = $("#add-preview");
  preview.src = state.addPreviewUrl;
  preview.hidden = false;
  preview.onerror = () => (preview.hidden = true); // Vorschau nicht möglich (z. B. HEIC), Upload klappt trotzdem
  $("#photo-pick").classList.add("has-photo");
  $("#photo-hint").innerHTML = '<span class="photo-icon" aria-hidden="true">📷</span>Anderes Foto';
}

async function onAddSubmit(event) {
  event.preventDefault();
  const description = $("#add-desc").value.trim();
  if (!state.addPhoto && !description) {
    toast("Bitte ein Foto aufnehmen oder eine Beschreibung eingeben.", true);
    return;
  }
  const eatenAt = $("#add-time").value || nowLocal();
  const type = ($('input[name="meal_type"]:checked') || {}).value || guessMealType(eatenAt);

  const form = new FormData();
  if (state.addPhoto) form.append("photo", state.addPhoto, "foto.jpg");
  form.append("description", description);
  form.append("eaten_at", eatenAt);
  form.append("meal_type", type);

  const dialog = $("#dlg-add");
  setBusy(dialog, $("#add-busy"), true);
  try {
    const meal = await api("/api/meals", { method: "POST", form });
    setBusy(dialog, $("#add-busy"), false);
    dialog.close();
    state.day = meal.eaten_at.slice(0, 10);
    showView("day");
    await loadDay();
    openMealDialog(meal);
    if (meal.status === "ok") toast(`${fmt(meal.kcal)} kcal gespeichert`);
  } catch (err) {
    setBusy(dialog, $("#add-busy"), false);
    toast(err.message, true);
  }
}

/* ================================================================ Details */

function openMealDialog(meal) {
  state.currentMeal = meal;
  renderMealDetail(meal);
  const dialog = $("#dlg-meal");
  setBusy(dialog, $("#meal-busy"), false);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

function renderMealDetail(meal) {
  const day = parseDay(meal.eaten_at.slice(0, 10)).toLocaleDateString("de-DE", {
    weekday: "short",
    day: "numeric",
    month: "long",
  });
  const ok = meal.status === "ok";
  const edited = ok && meal.kcal_ai != null && meal.kcal !== meal.kcal_ai;

  let body = "";
  if (!ok) {
    body += `
      <div class="note error">
        <p><b>Die Schätzung hat nicht geklappt.</b><br>${esc(meal.error || "Unbekannter Fehler.")}</p>
        <button type="button" class="btn primary small" data-action="retry">Erneut schätzen</button>
      </div>`;
  } else {
    if (meal.is_food === false) {
      body += `<div class="note warn"><p>Auf dem Foto wurde kein Essen erkannt. Ergänze unten eine Beschreibung und schätze neu – oder trage die Kalorien selbst ein.</p></div>`;
    }
    const range =
      meal.kcal_min != null && meal.kcal_max && meal.kcal_max > 0
        ? `<span class="detail-range">KI-Schätzung ${fmt(meal.kcal_ai)} kcal, realistisch ${fmt(meal.kcal_min)}–${fmt(meal.kcal_max)} kcal</span>`
        : "";
    body += `
      <div class="detail-kcal">
        <strong>${fmt(meal.kcal)}</strong><span class="unit">kcal</span>
        ${meal.confidence ? `<span class="badge conf-${esc(meal.confidence)}">Sicherheit: ${esc(meal.confidence)}</span>` : ""}
        ${edited ? '<span class="badge edited">von dir korrigiert</span>' : ""}
        ${range}
      </div>
      <div class="macro-grid">
        <div class="macro-box"><b>${fmt(meal.protein_g)} g</b><span><i class="dot-protein"></i>Eiweiß</span></div>
        <div class="macro-box"><b>${fmt(meal.carbs_g)} g</b><span><i class="dot-carbs"></i>Kohlenhydr.</span></div>
        <div class="macro-box"><b>${fmt(meal.fat_g)} g</b><span><i class="dot-fat"></i>Fett</span></div>
      </div>`;
    if (meal.items.length) {
      body += `
        <table class="items"><tbody>
          ${meal.items
            .map(
              (item) => `
            <tr>
              <td>${esc(item.name)}<span class="portion">${esc(item.portion)}</span></td>
              <td>${fmt(item.kcal)} kcal</td>
            </tr>`,
            )
            .join("")}
        </tbody></table>`;
    }
    if (meal.notes) body += `<div class="note"><p>💡 ${esc(meal.notes)}</p></div>`;
    if (meal.model_label) body += `<p class="model-line">Geschätzt mit ${esc(meal.model_label)}</p>`;
  }

  if (meal.description) {
    body += `<p class="user-desc"><b>Deine Beschreibung:</b> ${esc(meal.description)}</p>`;
  }

  const typeOptions = Object.entries(MEAL_TYPES)
    .map(([value, label]) => `<option value="${value}" ${value === meal.meal_type ? "selected" : ""}>${label}</option>`)
    .join("");

  $("#meal-detail").innerHTML = `
    ${meal.image_url ? `<img class="detail-img" src="${esc(meal.image_url)}" alt="">` : ""}
    <h2 tabindex="-1" autofocus>${esc(mealTitle(meal))}</h2>
    <div class="detail-meta">${esc(day)} · ${esc(meal.eaten_at.slice(11, 16))} Uhr · ${esc(MEAL_TYPES[meal.meal_type] || "")}</div>
    ${body}

    <h3 class="section-title">Korrigieren</h3>
    <form id="form-edit" class="edit-grid">
      <label class="field full"><span>Gericht</span>
        <input type="text" name="dish_name" maxlength="120" value="${esc(meal.dish_name || "")}">
      </label>
      <label class="field"><span>Kalorien (kcal)</span>
        <input type="number" name="kcal" min="0" max="20000" inputmode="numeric" value="${meal.kcal ?? ""}">
      </label>
      <label class="field"><span>Mahlzeit</span>
        <select name="meal_type">${typeOptions}</select>
      </label>
      <label class="field full"><span>Zeitpunkt</span>
        <input type="datetime-local" name="eaten_at" value="${esc(meal.eaten_at)}" required>
      </label>
      <div class="full stack"><button type="submit" class="btn secondary">Änderungen speichern</button></div>
    </form>

    <h3 class="section-title">Neu schätzen lassen</h3>
    <form id="form-reanalyze">
      <label class="field"><span>Beschreibung / Hinweis für die KI</span>
        <textarea name="description" rows="2" maxlength="1000"
          placeholder="z. B. „Das ist Tofu, kein Hähnchen“ oder „nur die Hälfte gegessen“">${esc(meal.description)}</textarea>
      </label>
      <div class="stack"><button type="submit" class="btn secondary">🔄 Mit KI neu schätzen</button></div>
    </form>

    <div class="detail-actions">
      <button type="button" class="btn danger-outline" data-action="delete">Löschen</button>
      <button type="button" class="btn primary" data-close>Fertig</button>
    </div>`;
}

async function onMealDetailSubmit(event) {
  const meal = state.currentMeal;
  if (!meal) return;
  event.preventDefault();
  const form = event.target;

  if (form.id === "form-edit") {
    const payload = {
      dish_name: form.dish_name.value,
      meal_type: form.meal_type.value,
      eaten_at: form.eaten_at.value,
    };
    if (form.kcal.value !== "") payload.kcal = Number(form.kcal.value);
    try {
      const updated = await api(`/api/meals/${meal.id}`, { method: "PATCH", json: payload });
      openMealDialog(updated);
      toast("Gespeichert");
      loadDay();
    } catch (err) {
      toast(err.message, true);
    }
  }

  if (form.id === "form-reanalyze") {
    await reanalyze(meal, form.description.value);
  }
}

async function reanalyze(meal, description) {
  const dialog = $("#dlg-meal");
  setBusy(dialog, $("#meal-busy"), true);
  try {
    const payload = description === undefined ? {} : { description };
    const updated = await api(`/api/meals/${meal.id}/analyze`, { method: "POST", json: payload });
    setBusy(dialog, $("#meal-busy"), false);
    openMealDialog(updated);
    if (updated.status === "ok") toast(`Neu geschätzt: ${fmt(updated.kcal)} kcal`);
    loadDay();
  } catch (err) {
    setBusy(dialog, $("#meal-busy"), false);
    toast(err.message, true);
  }
}

async function onMealDetailClick(event) {
  const meal = state.currentMeal;
  const action = event.target.closest("[data-action]")?.dataset.action;
  if (!meal || !action) return;
  if (action === "retry") {
    await reanalyze(meal);
  } else if (action === "delete") {
    if (!confirm("Diese Mahlzeit wirklich löschen?")) return;
    try {
      await api(`/api/meals/${meal.id}`, { method: "DELETE" });
      $("#dlg-meal").close();
      toast("Gelöscht");
      loadDay();
    } catch (err) {
      toast(err.message, true);
    }
  }
}

/* ================================================================ Verlauf */

async function loadHistory() {
  try {
    const data = await api(`/api/stats?days=30&end=${todayStr()}`);
    renderChart(data);
    renderHistoryStats(data);
    renderHistoryList(data);
  } catch (err) {
    toast(err.message, true);
  }
}

function renderChart({ goal, days }) {
  const width = 300;
  const height = 130;
  const top = 8;
  const bottom = 18;
  const plotHeight = height - top - bottom;
  const maxValue = Math.max(goal * 1.25, ...days.map((d) => d.kcal));
  const slot = width / days.length;
  const barWidth = Math.max(2, slot - 2.5);
  const y = (value) => top + plotHeight - (value / maxValue) * plotHeight;

  const bars = days
    .map((d, i) => {
      const x = i * slot + (slot - barWidth) / 2;
      const value = d.meals ? Math.max(d.kcal, maxValue * 0.015) : maxValue * 0.015;
      const cls = !d.meals ? "empty" : d.kcal > goal ? "over" : "";
      return `
        <rect class="bar ${cls}" x="${x.toFixed(1)}" y="${y(value).toFixed(1)}" width="${barWidth.toFixed(1)}"
          height="${(top + plotHeight - y(value)).toFixed(1)}" rx="2"></rect>
        <rect class="hit" data-day="${d.date}" x="${(i * slot).toFixed(1)}" y="0" width="${slot.toFixed(1)}" height="${height}">
          <title>${shortDay(d.date)}: ${d.meals ? fmt(d.kcal) + " kcal" : "keine Einträge"}</title>
        </rect>`;
    })
    .join("");

  const labelIdx = [0, Math.floor(days.length / 2), days.length - 1];
  const labels = labelIdx
    .map((i) => {
      const anchor = i === 0 ? "start" : i === days.length - 1 ? "end" : "middle";
      const x = i === 0 ? 0 : i === days.length - 1 ? width : i * slot + slot / 2;
      const text = parseDay(days[i].date).toLocaleDateString("de-DE", { day: "numeric", month: "numeric" });
      return `<text x="${x}" y="${height - 4}" text-anchor="${anchor}">${text}</text>`;
    })
    .join("");

  const goalY = y(goal).toFixed(1);
  $("#chart").innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Kalorien der letzten 30 Tage">
      ${bars}
      <line class="goal-line" x1="0" x2="${width}" y1="${goalY}" y2="${goalY}"></line>
      <text x="${width}" y="${Number(goalY) - 3}" text-anchor="end">Ziel ${fmt(goal)}</text>
      ${labels}
    </svg>`;
}

function renderHistoryStats({ goal, days }) {
  const average = (list) => {
    const logged = list.filter((d) => d.meals > 0);
    return logged.length ? logged.reduce((sum, d) => sum + d.kcal, 0) / logged.length : null;
  };
  const avg7 = average(days.slice(-7));
  const avg30 = average(days);
  const logged = days.filter((d) => d.meals > 0);
  const onTarget = logged.filter((d) => d.kcal <= goal).length;
  $("#history-stats").innerHTML = `
    <div class="stat"><b>${avg7 == null ? "–" : fmt(avg7)}</b><span>Ø 7 Tage</span></div>
    <div class="stat"><b>${avg30 == null ? "–" : fmt(avg30)}</b><span>Ø 30 Tage</span></div>
    <div class="stat"><b>${onTarget}/${logged.length}</b><span>Tage im Ziel</span></div>`;
}

function renderHistoryList({ goal, days }) {
  const logged = days.filter((d) => d.meals > 0).reverse();
  $("#history-list").innerHTML = logged.length
    ? logged
        .map((d) => {
          const pct = Math.min(100, (d.kcal / goal) * 100);
          return `
            <li>
              <button class="history-item" type="button" data-day="${d.date}">
                <span>${esc(dayLabel(d.date))} <span class="muted small">· ${d.meals} ${d.meals === 1 ? "Eintrag" : "Einträge"}</span></span>
                <span class="hkcal">${fmt(d.kcal)} kcal</span>
                <span class="hbar"><i class="${d.kcal > goal ? "over" : ""}" style="width:${pct.toFixed(1)}%"></i></span>
              </button>
            </li>`;
        })
        .join("")
    : `<li class="empty"><p class="muted">In den letzten 30 Tagen gibt es noch keine Einträge.</p></li>`;
}

/* ================================================================ Einstellungen */

function openSettings() {
  $("#settings-user").textContent = `Angemeldet als ${state.me.username}`;
  $("#set-name").value = state.me.display_name;
  $("#set-goal").value = state.me.daily_goal;
  $("#form-password").reset();
  $("#dlg-settings").showModal();
  loadAISettings().catch((err) => toast(err.message, true));
}

function renderAISettings(settings) {
  state.ai = settings;
  const options = (list) => list.map((o) => `<option value="${esc(o.id)}">${esc(o.label)}</option>`).join("");
  $("#ai-model").innerHTML = options(settings.models);
  $("#ai-model").value = settings.model;
  $("#ai-effort").innerHTML = options(settings.efforts);
  $("#ai-effort").value = settings.effort;
  updateModelHint();
}

function updateModelHint() {
  const model = state.ai && state.ai.models.find((m) => m.id === $("#ai-model").value);
  $("#ai-model-hint").textContent = model ? model.hint : "";
}

async function loadAISettings() {
  renderAISettings(await api("/api/ai-settings"));
}

async function onAISubmit(event) {
  event.preventDefault();
  try {
    const saved = await api("/api/ai-settings", {
      method: "PUT",
      json: { model: $("#ai-model").value, effort: $("#ai-effort").value },
    });
    renderAISettings(saved);
    const label = saved.models.find((m) => m.id === saved.model)?.label || saved.model;
    toast(`KI: ${label} gespeichert`);
  } catch (err) {
    toast(err.message, true);
  }
}

async function onSettingsSubmit(event) {
  event.preventDefault();
  try {
    state.me = await api("/api/me", {
      method: "PUT",
      json: { display_name: $("#set-name").value.trim(), daily_goal: Number($("#set-goal").value) },
    });
    renderMe();
    toast("Gespeichert");
    $("#dlg-settings").close();
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
}

async function onPasswordSubmit(event) {
  event.preventDefault();
  const current = $("#pw-current").value;
  const next = $("#pw-new").value;
  if (next.length < 8) {
    toast("Das neue Passwort braucht mindestens 8 Zeichen.", true);
    return;
  }
  try {
    await api("/api/me/password", { method: "POST", json: { current, new: next } });
    $("#form-password").reset();
    toast("Passwort geändert");
  } catch (err) {
    toast(err.message, true);
  }
}

async function logout() {
  await api("/api/logout", { method: "POST" }).catch(() => {});
  location.href = "/login";
}

function renderMe() {
  $("#user-initial").textContent = (state.me.display_name || "?").trim().charAt(0).toUpperCase();
}

/* ================================================================ Navigation */

function showView(view) {
  state.view = view;
  $("#view-day").hidden = view !== "day";
  $("#view-history").hidden = view !== "history";
  $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === view)));
}

function refresh() {
  if (state.view === "day") loadDay();
  else loadHistory();
}

function goToDay(day) {
  state.day = day;
  showView("day");
  loadDay();
  window.scrollTo({ top: 0 });
}

/* ================================================================ Start */

function bindEvents() {
  $("#prev-day").addEventListener("click", () => goToDay(shiftDay(state.day, -1)));
  $("#next-day").addEventListener("click", () => goToDay(shiftDay(state.day, 1)));
  $("#day-label").addEventListener("click", () => goToDay(todayStr()));

  $$(".tabs button").forEach((b) =>
    b.addEventListener("click", () => {
      showView(b.dataset.view);
      refresh();
    }),
  );

  $("#meal-list").addEventListener("click", (event) => {
    const button = event.target.closest(".meal");
    if (!button) return;
    const meal = state.meals.get(Number(button.dataset.id));
    if (meal) openMealDialog(meal);
  });

  $("#history-list").addEventListener("click", (event) => {
    const item = event.target.closest("[data-day]");
    if (item) goToDay(item.dataset.day);
  });
  $("#chart").addEventListener("click", (event) => {
    const hit = event.target.closest("[data-day]");
    if (hit) goToDay(hit.dataset.day);
  });

  $("#fab").addEventListener("click", openAddDialog);
  $("#add-photo").addEventListener("change", onPhotoChosen);
  $("#form-add").addEventListener("submit", onAddSubmit);

  $("#meal-detail").addEventListener("submit", onMealDetailSubmit);
  $("#meal-detail").addEventListener("click", onMealDetailClick);

  $("#btn-settings").addEventListener("click", openSettings);
  $("#form-settings").addEventListener("submit", onSettingsSubmit);
  $("#form-password").addEventListener("submit", onPasswordSubmit);
  $("#form-ai").addEventListener("submit", onAISubmit);
  $("#ai-model").addEventListener("change", updateModelHint);
  $("#btn-logout").addEventListener("click", logout);

  // Schließen-Knöpfe, Klick neben den Dialog, und kein Schließen während die KI arbeitet
  $$("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (dialog.dataset.busy) return;
      if (event.target.closest("[data-close]")) {
        dialog.close();
      } else if (event.target === dialog) {
        const r = dialog.getBoundingClientRect();
        const outside =
          event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
        if (outside) dialog.close();
      }
    });
    dialog.addEventListener("cancel", (event) => {
      if (dialog.dataset.busy) event.preventDefault();
    });
  });

  // Nach dem Zurückkehren in die App (z. B. am nächsten Morgen) aktualisieren
  let lastToday = todayStr();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    const today = todayStr();
    if (today !== lastToday && state.day === lastToday) state.day = today;
    lastToday = today;
    refresh();
  });
}

async function init() {
  bindEvents();
  try {
    state.me = await api("/api/me");
  } catch {
    return; // api() leitet bei 401 schon zur Anmeldung weiter
  }
  renderMe();
  loadDay();
}

init();
