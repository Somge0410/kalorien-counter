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
const decimalFormat = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const fmt1 = (n) => decimalFormat.format(n);
const sign = (n) => (n > 0 ? "+" : n < 0 ? "−" : "±");
const signed = (n) => sign(Math.round(n)) + fmt(Math.abs(n));
const signedKg = (n) => sign(Math.round(n * 10)) + fmt1(Math.abs(n)) + " kg";
const dollarFormat = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const centFormat = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 1 });
/* KI-Kosten: Anthropic rechnet in US-Dollar ab */
const usd = (n) => `${dollarFormat.format(n ?? 0)} $`;
const cents = (n) => `${centFormat.format(Math.max(0.1, n * 100))} Cent`;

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
/** Montag der Woche, in der der Tag liegt */
const weekStartStr = (s) => shiftDay(s, -((parseDay(s).getDay() + 6) % 7));

function dayLabel(day) {
  const today = todayStr();
  if (day === today) return "Heute";
  if (day === shiftDay(today, -1)) return "Gestern";
  if (day === shiftDay(today, 1)) return "Morgen";
  const options = { weekday: "long", day: "numeric", month: "long" };
  if (day.slice(0, 4) !== today.slice(0, 4)) options.year = "numeric";
  return parseDay(day).toLocaleDateString("de-DE", options);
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
/* Offene Dialoge liegen in der obersten Ebene des Browsers und würden eine normale Meldung verdecken.
   Als „Popover“ (bzw. notfalls im obersten offenen Dialog) liegt sie darüber. */
const canPopover = typeof HTMLElement !== "undefined" && "showPopover" in HTMLElement.prototype;

function toast(message, isError = false, action = null) {
  const el = $("#toast");
  el.textContent = message;
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "toast-action";
    button.textContent = action.label;
    button.addEventListener("click", () => {
      hideToast();
      action.run();
    });
    el.append(" ", button);
  }
  el.classList.toggle("error", isError);
  el.classList.toggle("has-action", Boolean(action));
  if (canPopover) {
    if (el.matches(":popover-open")) el.hidePopover();
    el.hidden = false;
    el.showPopover(); // neu öffnen, damit sie über einem gerade geöffneten Dialog liegt
  } else {
    const dialogs = $$("dialog[open]");
    (dialogs.length ? dialogs[dialogs.length - 1] : document.body).appendChild(el);
    el.hidden = false;
  }
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, isError ? 5000 : action ? 6000 : 2500);
}

/* „Rückgängig“ nach einem Schnell-Eintrag: die gerade angelegte Mahlzeit wieder löschen */
function undoAction(meal) {
  return {
    label: "Rückgängig",
    run: async () => {
      try {
        await api(`/api/meals/${meal.id}`, { method: "DELETE" });
        toast("Rückgängig gemacht");
        loadDay();
      } catch (err) {
        toast(err.message, true);
      }
    },
  };
}

function hideToast() {
  const el = $("#toast");
  if (canPopover && el.matches(":popover-open")) el.hidePopover();
  el.hidden = true;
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
    const error = new Error(message || `Fehler ${res.status}`);
    error.status = res.status;
    throw error;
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
  addTouched: false,
  quickRequest: 0,
  currentMeal: null,
  dayData: null,
  week: null,
  weekRequest: 0,
  month: null, // „JJJJ-MM“ im Verlauf
  monthRequest: 0,
  barcodeFor: "meal", // „meal“ = direkt eintragen, „ingredient“ = als Zutat für ein Gericht
  recipes: [],
  recipeRequest: 0,
  recipe: null, // Gericht im Eintragen-Dialog
  recipeAmounts: [],
  recipeWhen: null,
  redit: null, // Gericht im Bearbeiten-Dialog
};

/* ================================================================ Tagesansicht */

async function loadDay() {
  const requestId = ++state.dayRequest;
  $("#day-label").textContent = dayLabel(state.day);
  $("#day-input").value = state.day;
  $("#to-today").hidden = state.day === todayStr();
  try {
    const data = await api(`/api/days/${state.day}`);
    if (requestId !== state.dayRequest) return; // inzwischen anderer Tag gewählt
    renderDay(data);
  } catch (err) {
    toast(err.message, true);
  }
}

function renderDay(data) {
  state.dayData = data;
  renderSummary(data);
  renderActivity(data);
  renderMeals(data.meals);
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
  const proteinGoal = data.protein_goal;
  const protein = Math.round(data.protein_g || 0);
  // Ballaststoffe und Zucker gibt es erst seit dem Update: ältere Mahlzeiten haben keine Werte
  const counted = data.meals.filter((m) => m.kcal != null).length;
  const withFiber = counted - (data.fiber_missing || 0);
  const fiberRows = withFiber > 0 ? { prefix: data.fiber_missing ? "≥ " : "" } : null;
  const proteinBar = proteinGoal
    ? `<div class="protein-goal">
        <div class="pg-bar"><i style="width:${Math.min(100, (protein / proteinGoal) * 100)}%"></i></div>
        <span>${protein >= proteinGoal ? "Eiweißziel erreicht ✓" : `Noch ${fmt(proteinGoal - protein)} g Eiweiß`}</span>
      </div>`
    : "";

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
        <div class="macro"><i class="dot-protein"></i><span>Eiweiß</span><b>${fmt(data.protein_g)}${
           proteinGoal ? ` / ${fmt(proteinGoal)}` : ""
         } g</b></div>
        <div class="macro"><i class="dot-carbs"></i><span>Kohlenhydrate</span><b>${fmt(data.carbs_g)} g</b></div>
        ${fiberRows ? `<div class="macro sub"><i></i><span>davon Zucker</span><b>${fiberRows.prefix}${fmt(data.sugar_g)} g</b></div>` : ""}
        <div class="macro"><i class="dot-fat"></i><span>Fett</span><b>${fmt(data.fat_g)} g</b></div>
        ${fiberRows ? `<div class="macro"><i class="dot-fiber"></i><span>Ballaststoffe</span><b>${fiberRows.prefix}${fmt(data.fiber_g)} g</b></div>` : ""}
      </div>
      ${proteinBar}
    </div>`;
}

/* Ungewöhnlich viele Schritte / aktive Energie vom Kurzbefehl – meist zählen iPhone und Watch doppelt */
function unusualHint(found) {
  if (!found || !found.length) return "";
  const names = { steps: "Schritte", active_kcal: "kcal aktive Energie" };
  const parts = found.map((f) => `${fmt(f.value)} ${names[f.field]} (sonst etwa ${fmt(f.typical)})`).join(", ");
  return `
    <details class="unusual">
      <summary>⚠️ Ungewöhnlich hoch: ${esc(parts)}</summary>
      <p>Stimmt das? Oft zählt der Kurzbefehl iPhone <i>und</i> Apple Watch zusammen – dann ist es etwa doppelt
        so viel. Abhilfe: Im Kurzbefehl bei „Health-Beispiele suchen“ einen Filter <b>Quelle ist …</b> mit der
        Apple Watch hinzufügen. Den richtigen Wert kannst du hier mit „Bearbeiten“ eintragen.</p>
    </details>`;
}

function renderActivity(data) {
  const el = $("#activity");
  const e = data.energy;
  const warning = unusualHint(data.health_unusual);
  if (e.status === "zukunft") {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  const hasHealth = e.active_measured || e.steps || e.weight_kg || e.body_fat_pct || e.lean_mass_kg;
  const editButton = `<button type="button" class="btn secondary small" data-action="edit-health">
    ${hasHealth ? "Bearbeiten" : "Aktivität eintragen"}</button>`;
  const facts = [
    e.steps ? `👣 ${fmt(e.steps)} Schritte` : "",
    e.weight_kg ? `⚖️ ${fmt1(e.weight_kg)} kg` : "",
    e.body_fat_pct ? `${fmt1(e.body_fat_pct)} % Fett` : "",
  ].filter(Boolean);
  const factLine = facts.length ? facts.join(" · ") : '<span class="muted">Keine Health-Daten</span>';

  if (e.expenditure == null) {
    el.innerHTML = `
      <div class="act-foot">
        <span>${factLine}</span>
        ${editButton}
      </div>
      <p class="hint">Trag unter Einstellungen deine Körperdaten ein (Größe, Geburtsjahr, Gewicht) –
        dann schätzt die App deinen Verbrauch und die Kalorienbilanz.</p>${warning}`;
    return;
  }
  const isToday = e.status === "heute";
  const balance = e.balance;
  el.innerHTML = `
    <div class="act-head">
      <div class="act-num">
        <span class="act-label">Verbrauch${isToday ? " bisher" : ""}</span>
        <strong>${fmt(e.expenditure)} <small>kcal</small></strong>
      </div>
      ${
        balance == null
          ? ""
          : `<div class="act-num act-balance ${balance > 0 ? "plus" : "minus"}">
              <span class="act-label">Bilanz${isToday ? " bisher" : ""}</span>
              <strong>${signed(balance)} <small>kcal</small></strong>
            </div>`
      }
    </div>
    <div class="act-parts">Grundumsatz ${fmt(e.resting_kcal)}${
      isToday && e.resting_day_kcal !== e.resting_kcal ? ` von ${fmt(e.resting_day_kcal)}` : ""
    } · Aktivität ${fmt(e.active_kcal)}${
      e.active_measured ? "" : " (geschätzt)"
    } · Verdauung ${fmt(e.digestion_kcal)}</div>
    <div class="act-foot">
      <span>${factLine}</span>
      ${editButton}
    </div>${warning}`;
}

function openHealthDialog() {
  const e = state.dayData && state.dayData.energy;
  if (!e) return;
  $("#health-day").textContent = dayLabel(state.dayData.date);
  $("#health-active").value = e.active_measured ? e.active_kcal : "";
  $("#health-steps").value = e.steps ?? "";
  $("#health-weight").value = e.weight_kg ?? "";
  $("#health-fat").value = e.body_fat_pct ?? "";
  $("#health-lean").value = e.lean_mass_kg ?? "";
  $("#health-source").textContent =
    e.health_source === "kurzbefehl"
      ? "Diese Werte kamen vom Health-Kurzbefehl. Schickt er später neue, werden sie überschrieben."
      : "";
  $("#dlg-health").showModal();
}

async function onHealthSubmit(event) {
  event.preventDefault();
  const read = (id, integer) => {
    const value = $(id).value.trim().replace(",", ".");
    if (value === "") return null;
    return integer ? Math.round(Number(value)) : Math.round(Number(value) * 10) / 10;
  };
  try {
    const data = await api(`/api/health/${state.dayData.date}`, {
      method: "PUT",
      json: {
        active_kcal: read("#health-active", true),
        steps: read("#health-steps", true),
        weight_kg: read("#health-weight", false),
        body_fat_pct: read("#health-fat", false),
        lean_mass_kg: read("#health-lean", false),
      },
    });
    $("#dlg-health").close();
    if (data.date === state.day) renderDay(data);
    toast("Gespeichert");
  } catch (err) {
    toast(err.message, true);
  }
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
      const planned = meal.eaten_at > nowLocal() ? ' · <span class="planned">geplant</span>' : "";
      const meta = failed
        ? `<div class="meal-meta error">Schätzung fehlgeschlagen – antippen</div>`
        : `<div class="meal-meta">${esc(meal.eaten_at.slice(11, 16))} · ${esc(MEAL_TYPES[meal.meal_type] || "")}${planned}</div>`;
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
  const type = guessMealType(time);
  $$('input[name="meal_type"]').forEach((r) => (r.checked = r.value === type));
  state.addTouched = false;
  updateShare();
  setBusy($("#dlg-add"), $("#add-busy"), false);
  $("#dlg-add").showModal();
  loadQuick();
  loadRecipes();
}

/* „Gemeinsam gegessen“: die anderen Benutzer für die Auswahl */
async function loadHousehold() {
  try {
    state.household = await api("/api/household");
  } catch {
    state.household = [];
  }
  const people = state.household || [];
  $("#add-share").hidden = people.length === 0;
  $("#add-share-user").innerHTML = shareOptions();
  $("#product-share-user").innerHTML = shareOptions();
}

const shareOptions = () =>
  '<option value="">Nein, nur für mich</option>' +
  (state.household || []).map((p) => `<option value="${p.id}">Ja, mit ${esc(p.name)}</option>`).join("");
const householdPerson = (id) => (state.household || []).find((p) => String(p.id) === String(id));

function updateShare() {
  const id = $("#add-share-user").value;
  const person = (state.household || []).find((p) => String(p.id) === id);
  $("#add-share-portion").hidden = !person;
  if (person) {
    $("#add-share-name").textContent = person.name;
    $$("#add-share .share-name").forEach((el) => (el.textContent = person.name));
  }
}

/* „Nochmal essen“: häufige Gerichte mit einem Tipp eintragen, ohne neue KI-Schätzung */
async function loadQuick() {
  const requestId = ++state.quickRequest;
  let items = [];
  try {
    items = await api("/api/meals/frequent");
  } catch {
    items = [];
  }
  if (requestId !== state.quickRequest) return;
  state.quickCount = items.length;
  $("#quick-search").value = "";
  $("#quick-search").hidden = !items.length;
  renderQuickList(items, false);
  if (!items.length && state.pickTab === "recent" && state.recipes && state.recipes.length) showPick("fav");
}

/* Alle bisherigen Gerichte durchsuchen – Treffer wie bei „Kürzlich“: antippen, lange drücken */
function onQuickSearch() {
  clearTimeout(state.quickSearchTimer);
  const query = $("#quick-search").value.trim();
  if (query.length < 2) {
    if (state.quickSearching) {
      state.quickSearching = false;
      loadQuick();
    }
    return;
  }
  state.quickSearchTimer = setTimeout(async () => {
    const requestId = ++state.quickRequest;
    let items = [];
    try {
      items = await api(`/api/meals/search?q=${encodeURIComponent(query)}`);
    } catch (err) {
      toast(err.message, true);
      return;
    }
    if (requestId !== state.quickRequest) return;
    state.quickSearching = true;
    renderQuickList(items, true);
  }, 250);
}

function renderQuickList(items, searching) {
  state.quickItems = new Map(items.map((item) => [item.id, item]));
  hideQuickPortion();
  $("#add-quick-hint").textContent = searching
    ? items.length
      ? "Antippen trägt das Gericht sofort noch einmal ein – ohne KI. Lange drücken: andere Portion. " +
        "Die Zahl sagt, wie oft du es bisher hattest."
      : "Nichts gefunden. Es zählen alle bisherigen Mahlzeiten mit Namen."
    : items.length
      ? "Antippen trägt das Gericht sofort noch einmal ein – ohne KI. Lange drücken: andere Portion. " +
        "Die Zahl sagt, wie oft du es in 90 Tagen hattest."
      : "Hier erscheint, was du zuletzt gegessen hast – zum schnellen Nochmal-Eintragen.";
  $("#add-quick-list").innerHTML = items
    .map((item) => {
      const thumb = item.thumb_url
        ? `<img src="${esc(item.thumb_url)}" alt="" loading="lazy">`
        : `<span aria-hidden="true">${MEAL_ICONS[item.meal_type] || "🍽️"}</span>`;
      const times = item.times > 1 ? ` · ${item.times}×` : "";
      return `
        <button type="button" class="quick-item" data-id="${item.id}">
          <span class="quick-thumb">${thumb}</span>
          <span class="quick-name">${esc(item.dish_name)}</span>
          <span class="quick-kcal">${fmt(item.kcal)} kcal${times}</span>
        </button>`;
    })
    .join("");
}

async function onQuickClick(event) {
  const button = event.target.closest(".quick-item");
  const item = button && state.quickItems && state.quickItems.get(Number(button.dataset.id));
  if (!item) return;
  if (state.quickLongPressed) {
    state.quickLongPressed = false; // das Loslassen nach langem Drücken ist kein Antippen
    return;
  }
  await repeatQuick(item, 1);
}

const REPEAT_FACTORS = [
  [0.5, "½"],
  [0.75, "¾"],
  [1, "wie sonst"],
  [1.25, "1¼"],
  [1.5, "1½"],
  [2, "2×"],
];

/* Lange drücken (oder Rechtsklick) auf ein Gericht unter „Kürzlich gegessen“ öffnet die Portionswahl */
function bindQuickLongPress() {
  const list = $("#add-quick-list");
  let timer = null;
  let start = null;
  const cancel = () => {
    clearTimeout(timer);
    timer = null;
  };
  list.addEventListener("pointerdown", (event) => {
    const button = event.target.closest(".quick-item");
    if (!button || button.disabled || event.button > 0) return;
    state.quickLongPressed = false;
    start = { x: event.clientX, y: event.clientY };
    cancel();
    timer = setTimeout(() => {
      timer = null;
      state.quickLongPressed = true;
      if (navigator.vibrate) navigator.vibrate(15);
      showQuickPortion(Number(button.dataset.id));
    }, 450);
  });
  list.addEventListener("pointermove", (event) => {
    if (timer && start && Math.hypot(event.clientX - start.x, event.clientY - start.y) > 10) cancel();
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach((type) => list.addEventListener(type, cancel));
  list.addEventListener("scroll", cancel, { passive: true });
  list.addEventListener("contextmenu", (event) => {
    const button = event.target.closest(".quick-item");
    if (!button) return;
    event.preventDefault();
    cancel();
    if (!state.quickLongPressed) showQuickPortion(Number(button.dataset.id));
  });
}

function showQuickPortion(id) {
  const item = state.quickItems && state.quickItems.get(id);
  if (!item) return;
  state.quickPortionItem = item;
  $$(".quick-item").forEach((b) => b.classList.toggle("selected", Number(b.dataset.id) === id));
  $("#qp-name").textContent = item.dish_name;
  $("#qp-factors").innerHTML = REPEAT_FACTORS.map(
    ([value, label]) => `<label><input type="radio" name="qp_factor" value="${value}" ${value === 1 ? "checked" : ""}>
      <span>${label}<small>${fmt(item.kcal * value)} kcal</small></span></label>`,
  ).join("");
  const panel = $("#quick-portion");
  panel.hidden = false;
  panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function hideQuickPortion() {
  state.quickPortionItem = null;
  $("#quick-portion").hidden = true;
  $$(".quick-item.selected").forEach((b) => b.classList.remove("selected"));
}

async function onQuickPortionOk() {
  const item = state.quickPortionItem;
  if (!item) return;
  const factor = Number(($('input[name="qp_factor"]:checked') || {}).value || 1);
  await repeatQuick(item, factor);
}

async function repeatQuick(item, factor) {
  const time = $("#add-time").value || nowLocal();
  const day = time.slice(0, 10);
  let payload;
  if (!state.addTouched && day !== todayStr()) {
    // Anderer Tag und nichts angepasst: zur gewohnten Uhrzeit und als dieselbe Mahlzeit
    payload = { eaten_at: `${day}T${item.eaten_at.slice(11, 16)}`, meal_type: item.meal_type };
  } else {
    payload = { eaten_at: time, meal_type: ($('input[name="meal_type"]:checked') || {}).value };
  }
  payload.factor = factor;
  const busy = [...$$(".quick-item"), $("#qp-ok")];
  busy.forEach((b) => (b.disabled = true));
  try {
    const meal = await api(`/api/meals/${item.id}/repeat`, { method: "POST", json: payload });
    hideQuickPortion();
    $("#dlg-add").close();
    goToDay(meal.eaten_at.slice(0, 10));
    toast(`${mealTitle(meal)} eingetragen (${fmt(meal.kcal)} kcal)`, false, undoAction(meal));
  } catch (err) {
    toast(err.message, true);
  } finally {
    busy.forEach((b) => (b.disabled = false));
  }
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
  const shareWith = $("#add-share-user").value;
  if (shareWith) {
    form.append("share_with", shareWith);
    form.append("share_factor", ($('input[name="share_factor"]:checked') || {}).value || "1");
  }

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
    const shared = meal.shared
      ? meal.shared.kcal != null
        ? ` · bei ${meal.shared.name}: ${fmt(meal.shared.kcal)} kcal`
        : ` · auch bei ${meal.shared.name} eingetragen`
      : "";
    if (meal.status === "ok") toast(`${fmt(meal.kcal)} kcal gespeichert${shared}`);
    else if (shared) toast(`Auch bei ${meal.shared.name} eingetragen – dort bitte neu schätzen lassen`, true);
  } catch (err) {
    setBusy(dialog, $("#add-busy"), false);
    toast(err.message, true);
  }
}

/* ================================================================ Verpackung (Barcode) */

function openBarcodeDialog(mode) {
  state.barcodeFor = mode === "ingredient" ? "ingredient" : "meal";
  $("#barcode-submit").textContent = state.barcodeFor === "ingredient" ? "Als Zutat übernehmen" : "Eintragen";
  state.product = null;
  state.labelCode = null;
  $("#form-barcode").reset();
  $("#label-offer").hidden = true;
  $("#barcode-find").hidden = false;
  $("#barcode-product").hidden = true;
  $("#barcode-submit").disabled = true;
  showBarcodeError("");
  setBusy($("#dlg-barcode"), $("#barcode-busy"), false);
  $("#dlg-barcode").showModal();
}

function showBarcodeError(message) {
  const el = $("#barcode-error");
  el.textContent = message || "";
  el.hidden = !message;
}

async function onBarcodePhoto(event) {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (!file) return;
  const blob = await shrinkImage(file, 2000, 0.92);
  const form = new FormData();
  form.append("photo", blob, "barcode.jpg");
  await findProduct(() => api("/api/products/scan", { method: "POST", form }));
}

async function onBarcodeSearch() {
  const code = $("#barcode-code").value.replace(/\D/g, "");
  if (![8, 12, 13, 14].includes(code.length)) {
    showBarcodeError("Bitte die 8 oder 13 Ziffern unter dem Strichcode eingeben.");
    return;
  }
  await findProduct(async () => {
    try {
      return { code, product: await api(`/api/products/${code}`) };
    } catch (err) {
      if (err.status === 404) return { code, product: null, error: err.message, missing: true };
      throw err;
    }
  });
}

async function findProduct(request) {
  const dialog = $("#dlg-barcode");
  showBarcodeError("");
  $("#label-offer").hidden = true;
  $("#barcode-busy-text").textContent = "Suche die Packung …";
  setBusy(dialog, $("#barcode-busy"), true);
  try {
    const result = await request();
    $("#barcode-code").value = result.code;
    if (result.product) showProduct(result.product);
    else showBarcodeError(`Nummer ${result.code}: ${result.error}`);
    state.labelCode = result.missing ? result.code : null;
    $("#label-offer").hidden = !result.missing;
  } catch (err) {
    showBarcodeError(err.message);
  } finally {
    setBusy(dialog, $("#barcode-busy"), false);
  }
}

/* Unbekannter Barcode: Nährwerttabelle abfotografieren, die KI liest sie ab */
async function onLabelPhoto(event) {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  const code = state.labelCode;
  if (!file || !code) return;
  const dialog = $("#dlg-barcode");
  showBarcodeError("");
  $("#barcode-busy-text").textContent = "Die KI liest die Nährwerttabelle …";
  setBusy(dialog, $("#barcode-busy"), true);
  try {
    const blob = await shrinkImage(file, 2000, 0.9);
    const form = new FormData();
    form.append("photo", blob, "naehrwerte.jpg");
    form.append("name", $("#label-name").value.trim());
    const result = await api(`/api/products/${code}/label`, { method: "POST", form });
    $("#label-offer").hidden = true;
    state.labelCode = null;
    showProduct(result.product);
    toast("Produkt gespeichert – beim nächsten Scan ist es sofort da");
  } catch (err) {
    showBarcodeError(err.message);
  } finally {
    setBusy(dialog, $("#barcode-busy"), false);
  }
}

function addFormChoice() {
  const time = $("#add-time").value || nowLocal();
  const type = ($('input[name="meal_type"]:checked') || {}).value || guessMealType(time);
  return { time, type };
}

function whenText({ time, type }) {
  const day = time.slice(0, 10);
  const when =
    day === todayStr()
      ? "heute"
      : "am " + parseDay(day).toLocaleDateString("de-DE", { day: "numeric", month: "numeric" });
  return `Wird als ${MEAL_TYPES[type]} eingetragen, ${when} um ${time.slice(11, 16)} Uhr.`;
}

function showProduct(p) {
  state.product = p;
  $("#barcode-find").hidden = true;
  $("#barcode-product").hidden = false;
  $("#product-name").textContent = p.name;
  const source = p.source === "foto" ? "eigene Werte von der Nährwerttabelle" : null;
  $("#product-meta").textContent = [p.brand, p.quantity, `${fmt(p.kcal_100)} kcal pro 100 ${p.unit}`, source]
    .filter(Boolean)
    .join(" · ");
  $("#product-unit").textContent = p.unit;
  const presets = [];
  if (p.serving) presets.push([p.serving, `1 Portion (${fmt(p.serving)} ${p.unit})`]);
  if (p.serving !== 100) presets.push([100, `100 ${p.unit}`]);
  if (p.package && p.package !== 100 && p.package !== p.serving) {
    presets.push([p.package, `Ganze Packung (${fmt(p.package)} ${p.unit})`]);
  }
  $("#product-presets").innerHTML = presets
    .map(([amount, label]) => `<button type="button" data-amount="${amount}">${esc(label)}</button>`)
    .join("");
  $("#product-amount").value = p.serving || 100;
  $("#product-when").textContent =
    state.barcodeFor === "ingredient" ? "Wird mit dieser Menge als Zutat übernommen." : whenText(addFormChoice());
  // „Gemeinsam gegessen“: übernimmt die Auswahl aus „Mahlzeit erfassen“, eigene Menge für die andere Person
  $("#product-share").hidden = state.barcodeFor === "ingredient" || !(state.household || []).length;
  $("#product-share-user").value = $("#add-share-user").value || "";
  $("#product-share-unit").textContent = p.unit;
  $("#product-share-amount").value = $("#product-amount").value;
  state.shareAmountTouched = false;
  updateProductSum();
}

function productShareAmount() {
  const amount = Number(String($("#product-share-amount").value).replace(",", ".").trim());
  return amount > 0 && amount <= 5000 ? amount : null;
}

function productAmount() {
  const amount = Number(String($("#product-amount").value).replace(",", ".").trim());
  return amount > 0 && amount <= 5000 ? amount : null;
}

function updateProductSum() {
  const p = state.product;
  const amount = productAmount();
  if (!state.shareAmountTouched && amount) $("#product-share-amount").value = $("#product-amount").value;
  const person = !$("#product-share").hidden && householdPerson($("#product-share-user").value);
  const shareAmount = productShareAmount();
  $("#product-share-row").hidden = !person;
  if (person) {
    $("#product-share-name").textContent = person.name;
    $("#product-share-sum").textContent =
      p && shareAmount
        ? `= ${fmt((p.kcal_100 * shareAmount) / 100)} kcal für ${person.name}`
        : "Bitte eine Menge zwischen 1 und 5000 angeben.";
  }
  $("#barcode-submit").disabled = !(p && amount && (!person || shareAmount));
  $$("#product-presets button").forEach((b) => b.classList.toggle("active", Number(b.dataset.amount) === amount));
  if (!p || !amount) {
    $("#product-sum").textContent = "";
    return;
  }
  const f = amount / 100;
  const parts = [`= ${fmt(p.kcal_100 * f)} kcal`];
  if (p.protein_100 != null) parts.push(`Eiweiß ${fmt1(p.protein_100 * f)} g`);
  if (p.carbs_100 != null) parts.push(`Kohlenhydrate ${fmt1(p.carbs_100 * f)} g`);
  if (p.fat_100 != null) parts.push(`Fett ${fmt1(p.fat_100 * f)} g`);
  $("#product-sum").textContent = parts.join(" · ");
}

function onPresetClick(event) {
  const button = event.target.closest("[data-amount]");
  if (!button) return;
  $("#product-amount").value = button.dataset.amount;
  updateProductSum();
}

function onBarcodeAgain() {
  state.product = null;
  $("#barcode-product").hidden = true;
  $("#barcode-find").hidden = false;
  $("#barcode-code").value = "";
  $("#barcode-submit").disabled = true;
  showBarcodeError("");
}

async function onBarcodeSubmit(event) {
  event.preventDefault();
  const p = state.product;
  const amount = productAmount();
  if (!p || !amount) return;
  if (state.barcodeFor === "ingredient") {
    addBarcodeIngredient(p, amount);
    $("#dlg-barcode").close();
    return;
  }
  const { time, type } = addFormChoice();
  const dialog = $("#dlg-barcode");
  const payload = { code: p.code, amount, eaten_at: time, meal_type: type };
  const person = !$("#product-share").hidden && householdPerson($("#product-share-user").value);
  if (person) {
    payload.share_with = person.id;
    payload.share_amount = productShareAmount();
  }
  setBusy(dialog, $("#barcode-busy"), true);
  try {
    const meal = await api("/api/meals/product", { method: "POST", json: payload });
    setBusy(dialog, $("#barcode-busy"), false);
    dialog.close();
    $("#dlg-add").close();
    goToDay(meal.eaten_at.slice(0, 10));
    const shared = meal.shared ? ` · bei ${meal.shared.name}: ${fmt(meal.shared.kcal)} kcal` : "";
    toast(`${mealTitle(meal)}: ${fmt(meal.kcal)} kcal eingetragen${shared}`);
  } catch (err) {
    setBusy(dialog, $("#barcode-busy"), false);
    toast(err.message, true);
  }
}

/* ================================================================ Meine Gerichte */

const SOURCE_LABELS = { ki: "KI-Wert", barcode: "von der Packung", eigene: "eigene Angabe" };
const MACRO_KEYS = ["protein", "carbs", "fat", "fiber", "sugar"];

/* „62,5“ → 62.5; leer → null; Unsinn → NaN */
function parseNum(value) {
  const text = String(value ?? "").replace(",", ".").trim();
  if (text === "") return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : NaN;
}
const numText = (n) => (n == null || !Number.isFinite(n) ? "" : String(Math.round(n * 10) / 10).replace(".", ","));
const ingredientKcal = (ing, amount = ing.amount) => ((ing.kcal_100 || 0) * (amount || 0)) / 100;

/* Summe wie auf dem Server: Kalorien pro Zutat gerundet, Nährwerte nur von Zutaten, die welche haben */
function recipeSums(ingredients, amounts) {
  const sums = { kcal: 0, protein: null, carbs: null, fat: null, fiber: null, sugar: null };
  ingredients.forEach((ing, i) => {
    const amount = amounts ? amounts[i] : ing.amount;
    if (!(amount > 0)) return;
    sums.kcal += Math.round(ingredientKcal(ing, amount));
    for (const m of MACRO_KEYS) {
      const value = ing[`${m}_100`];
      if (value != null && Number.isFinite(value)) sums[m] = (sums[m] || 0) + (value * amount) / 100;
    }
  });
  return sums;
}

function sumText(sums) {
  const parts = [`= ${fmt(sums.kcal)} kcal`];
  if (sums.protein != null) parts.push(`Eiweiß ${fmt1(sums.protein)} g`);
  if (sums.carbs != null) parts.push(`Kohlenhydrate ${fmt1(sums.carbs)} g`);
  if (sums.fat != null) parts.push(`Fett ${fmt1(sums.fat)} g`);
  return parts.join(" · ");
}

async function loadRecipes() {
  const requestId = ++state.recipeRequest;
  let list;
  try {
    list = await api("/api/recipes");
  } catch {
    list = state.recipes || [];
  }
  if (requestId !== state.recipeRequest) return;
  state.recipes = list;
  $("#add-recipe-list").innerHTML =
    list
      .map(
        (r) => `
      <button type="button" class="quick-item" data-recipe="${r.id}">
        <span class="quick-thumb"><span aria-hidden="true">🍲</span></span>
        <span class="quick-name">${esc(r.name)}</span>
        <span class="quick-kcal">${fmt(r.kcal)} kcal</span>
      </button>`,
      )
      .join("") +
    `
      <button type="button" class="quick-item quick-new" data-recipe="new">
        <span class="quick-thumb"><span aria-hidden="true">＋</span></span>
        <span class="quick-name">Neues Gericht</span>
        <span class="quick-kcal">aus Zutaten</span>
      </button>`;
}

/* Reiter in „Mahlzeit erfassen“: Kürzlich gegessen | Favoriten (die Wahl wird gemerkt) */
function showPick(tab) {
  state.pickTab = tab === "fav" ? "fav" : "recent";
  try {
    localStorage.setItem("kalorien.pick", state.pickTab);
  } catch {
    /* privater Modus */
  }
  $$("#add-pick [data-pick]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.pick === state.pickTab)));
  $("#pick-recent").hidden = state.pickTab !== "recent";
  $("#pick-fav").hidden = state.pickTab !== "fav";
}

function onRecipeChipClick(event) {
  const button = event.target.closest("[data-recipe]");
  if (!button) return;
  if (button.dataset.recipe === "new") {
    openRecipeEditor(null, { then: "entry" });
    return;
  }
  const recipe = state.recipes.find((r) => String(r.id) === button.dataset.recipe);
  if (recipe) openRecipeEntry(recipe);
}

/* ---- Eintragen: Mengen anpassen */

function openRecipeEntry(recipe) {
  state.recipe = recipe;
  state.recipeAmounts = recipe.ingredients.map((ing) => ing.amount);
  // Zeitpunkt und Mahlzeit wie im „Mahlzeit erfassen“-Dialog, sonst jetzt
  if ($("#dlg-add").open) {
    state.recipeWhen = addFormChoice();
  } else {
    const time = nowLocal();
    state.recipeWhen = { time, type: guessMealType(time) };
  }
  $("#recipe-title").textContent = recipe.name;
  $("#recipe-usual").textContent =
    `Gewohnt: ${fmt(recipe.kcal)} kcal. Mit − und + anpassen oder eintippen, 0 = diesmal weggelassen.`;
  $("#recipe-remember").checked = false;
  $("#recipe-when").textContent = whenText(state.recipeWhen);
  renderRecipeAmounts();
  const dialog = $("#dlg-recipe");
  setBusy(dialog, $("#recipe-busy"), false);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

/* Schrittweite der +/−-Knöpfe nach der gewohnten Menge */
const stepFor = (ing) => (ing.amount >= 100 ? 10 : ing.amount >= 10 ? 5 : 1);

function renderRecipeAmounts() {
  const recipe = state.recipe;
  $("#recipe-amounts").innerHTML = recipe.ingredients
    .map(
      (ing, i) => `
      <li class="amount-row" data-i="${i}">
        <div class="ar-name">${esc(ing.name)}<small>${fmt(ing.kcal_100)} kcal/100 ${ing.unit}</small></div>
        <div class="stepper">
          <button type="button" data-step="-1" aria-label="${esc(ing.name)}: weniger">−</button>
          <input type="text" inputmode="decimal" autocomplete="off" value="${numText(state.recipeAmounts[i])}"
            aria-label="Menge ${esc(ing.name)} in ${ing.unit}">
          <span class="unit">${ing.unit}</span>
          <button type="button" data-step="1" aria-label="${esc(ing.name)}: mehr">+</button>
        </div>
        <div class="ar-kcal"></div>
      </li>`,
    )
    .join("");
  updateRecipeSum();
}

function updateRecipeSum() {
  const recipe = state.recipe;
  const amounts = state.recipeAmounts;
  let changed = false;
  let valid = true;
  $$("#recipe-amounts .amount-row").forEach((row) => {
    const i = Number(row.dataset.i);
    const ing = recipe.ingredients[i];
    const amount = amounts[i];
    const ok = Number.isFinite(amount) && amount >= 0 && amount <= 5000;
    const isChanged = ok && Math.abs(amount - ing.amount) > 1e-9;
    valid = valid && ok;
    changed = changed || isChanged;
    row.classList.toggle("invalid", !ok);
    row.classList.toggle("changed", isChanged);
    row.classList.toggle("off", ok && amount === 0);
    $(".ar-kcal", row).textContent = !ok ? "?" : amount === 0 ? "weggelassen" : `${fmt(ingredientKcal(ing, amount))} kcal`;
  });
  const sums = recipeSums(
    recipe.ingredients,
    amounts.map((a) => (Number.isFinite(a) ? a : 0)),
  );
  $("#recipe-sum").textContent = sumText(sums);
  // nur unsichtbar, nicht weg: sonst rutscht der Dialog beim ersten Tippen nach oben
  $("#recipe-remember-row").classList.toggle("invisible", !changed);
  $("#recipe-remember").disabled = !changed;
  $("#recipe-reset").hidden = !changed;
  $("#recipe-submit").disabled = !valid || !amounts.some((a) => a > 0);
}

function onRecipeAmountInput(event) {
  const row = event.target.closest(".amount-row");
  if (!row || event.target.tagName !== "INPUT") return;
  const value = parseNum(event.target.value);
  state.recipeAmounts[Number(row.dataset.i)] = value == null ? 0 : value;
  updateRecipeSum();
}

function onRecipeStep(event) {
  const button = event.target.closest("[data-step]");
  if (!button) return;
  const row = button.closest(".amount-row");
  const i = Number(row.dataset.i);
  const ing = state.recipe.ingredients[i];
  const step = stepFor(ing);
  const current = Number.isFinite(state.recipeAmounts[i]) ? state.recipeAmounts[i] : ing.amount;
  // aufs Raster: 62 + 5 → 65, 62 − 5 → 60
  const next =
    Number(button.dataset.step) > 0
      ? Math.floor(current / step + 1e-9) * step + step
      : Math.ceil(current / step - 1e-9) * step - step;
  state.recipeAmounts[i] = Math.min(5000, Math.max(0, Math.round(next * 10) / 10));
  $("input", row).value = numText(state.recipeAmounts[i]);
  updateRecipeSum();
}

function onRecipeReset() {
  state.recipeAmounts = state.recipe.ingredients.map((ing) => ing.amount);
  $("#recipe-remember").checked = false;
  renderRecipeAmounts();
}

async function onRecipeSubmit(event) {
  event.preventDefault();
  const recipe = state.recipe;
  if (!recipe || $("#recipe-submit").disabled) return;
  const { time, type } = state.recipeWhen;
  const remember = $("#recipe-remember").checked && !$("#recipe-remember").disabled;
  const dialog = $("#dlg-recipe");
  setBusy(dialog, $("#recipe-busy"), true);
  try {
    const meal = await api(`/api/recipes/${recipe.id}/eat`, {
      method: "POST",
      json: { amounts: state.recipeAmounts, eaten_at: time, meal_type: type, remember },
    });
    setBusy(dialog, $("#recipe-busy"), false);
    dialog.close();
    $("#dlg-add").close();
    $("#dlg-meal").close();
    goToDay(meal.eaten_at.slice(0, 10));
    toast(`${mealTitle(meal)}: ${fmt(meal.kcal)} kcal eingetragen${remember ? " · Mengen gemerkt" : ""}`);
  } catch (err) {
    setBusy(dialog, $("#recipe-busy"), false);
    toast(err.message, true);
    loadRecipes();
  }
}

/* ---- Anlegen und bearbeiten */

function openRecipeEditor(recipe, { then = "entry", name = "", lines = "", ingredients = null, fromMeal = null } = {}) {
  state.redit = {
    id: recipe ? recipe.id : null,
    then, // „entry“: danach gleich eintragen; „toast“: nur speichern
    open: -1, // Zutat, deren Werte gerade aufgeklappt sind
    ingredients: recipe ? recipe.ingredients.map((ing) => ({ ...ing })) : ingredients || [],
    fromMeal, // aus dieser Mahlzeit gespeichert
  };
  $("#redit-title").textContent = recipe ? "Gericht bearbeiten" : "Neues Gericht";
  $("#redit-name").value = recipe ? recipe.name : name;
  $("#redit-lines").value = lines;
  $("#redit-delete").hidden = !recipe;
  renderReditList();
  const dialog = $("#dlg-recipe-edit");
  setBusy(dialog, $("#redit-busy"), false);
  state.reditSaving = false;
  $("#redit-save").disabled = false;
  dialog.showModal();
  dialog.scrollTop = 0;
  if (lines) lookupLines(); // aus einer Mahlzeit: die Zutaten gleich nachschlagen lassen
}

function ingredientProblem(ing) {
  if (!ing.name || !ing.name.trim()) return "Name fehlt";
  if (ing.kcal_100 == null || !Number.isFinite(ing.kcal_100) || ing.kcal_100 < 0 || ing.kcal_100 > 950) {
    return "kcal pro 100 g fehlen";
  }
  if (!Number.isFinite(ing.amount) || ing.amount < 0 || ing.amount > 5000) return "Menge prüfen";
  for (const m of MACRO_KEYS) {
    const value = ing[`${m}_100`];
    if (value != null && !(Number.isFinite(value) && value >= 0 && value <= 100)) return "Nährwerte prüfen (0–100 g)";
  }
  return null;
}

function ingredientMeta(ing) {
  const problem = ingredientProblem(ing);
  const parts = [ing.amount > 0 ? `${numText(ing.amount)} ${ing.unit}` : "diesmal 0"];
  if (problem) {
    parts.push(problem);
  } else {
    if (ing.amount > 0) parts.push(`${fmt(ingredientKcal(ing))} kcal`);
    parts.push(`${fmt(ing.kcal_100)} kcal/100 ${ing.unit}`, SOURCE_LABELS[ing.source]);
    if (ing.note) parts.push(ing.note);
  }
  return parts.filter(Boolean).join(" · ");
}

function renderReditList() {
  const { ingredients, open } = state.redit;
  $("#redit-empty").hidden = ingredients.length > 0;
  $("#redit-list").innerHTML = ingredients
    .map((ing, i) => {
      const macro = (key, label) =>
        `<label>${label}<input data-f="${key}" inputmode="decimal" autocomplete="off" value="${numText(ing[key])}"></label>`;
      const edit =
        i === open
          ? `
        <div class="ing-edit">
          <label class="wide">Name<input data-f="name" maxlength="80" autocomplete="off" value="${esc(ing.name)}"></label>
          <label>Menge<input data-f="amount" inputmode="decimal" autocomplete="off" value="${numText(ing.amount)}"></label>
          <label>Einheit<select data-f="unit">
            <option value="g" ${ing.unit === "g" ? "selected" : ""}>g</option>
            <option value="ml" ${ing.unit === "ml" ? "selected" : ""}>ml</option>
          </select></label>
          ${macro("kcal_100", "kcal")}
          ${macro("protein_100", "Eiweiß g")}
          ${macro("carbs_100", "Kohlenhydr. g")}
          ${macro("fat_100", "Fett g")}
          ${macro("fiber_100", "Ballastst. g")}
          ${macro("sugar_100", "Zucker g")}
          <p class="hint">kcal und Nährwerte pro 100 g bzw. 100 ml – z. B. von der Packung.</p>
        </div>`
          : "";
      return `
      <li class="ing" data-i="${i}">
        <button type="button" class="ing-main" data-act="toggle" aria-expanded="${i === open}">
          <span class="ing-name">${esc(ing.name || "Neue Zutat")}</span>
          <span class="ing-meta ${ingredientProblem(ing) ? "warn-text" : ""}">${esc(ingredientMeta(ing))}</span>
        </button>
        <button type="button" class="ing-remove" data-act="remove" aria-label="${esc(ing.name || "Zutat")} entfernen">✕</button>
        ${edit}
      </li>`;
    })
    .join("");
  updateReditSum();
}

function updateReditSum() {
  const usable = state.redit.ingredients.filter((ing) => !ingredientProblem(ing));
  $("#redit-sum").textContent = usable.length ? `${sumText(recipeSums(usable))} (gewohnte Mengen)` : "";
}

function onReditListClick(event) {
  const button = event.target.closest("[data-act]");
  const li = event.target.closest(".ing");
  if (!button || !li) return;
  const i = Number(li.dataset.i);
  const r = state.redit;
  if (button.dataset.act === "remove") {
    r.ingredients.splice(i, 1);
    if (r.open === i) r.open = -1;
    else if (r.open > i) r.open -= 1;
  } else {
    r.open = r.open === i ? -1 : i;
  }
  renderReditList();
}

function onReditInput(event) {
  const field = event.target.dataset.f;
  const li = event.target.closest(".ing");
  if (!field || !li) return;
  const ing = state.redit.ingredients[Number(li.dataset.i)];
  if (field === "name") {
    ing.name = event.target.value;
  } else if (field === "unit") {
    ing.unit = event.target.value;
  } else {
    const value = parseNum(event.target.value);
    if (field === "amount") {
      ing.amount = value == null ? 0 : value;
      ing.note = null; // z. B. „1 Banane ≈ 120 g“ passt dann nicht mehr
    } else {
      ing[field] = value;
      ing.source = "eigene";
    }
  }
  $(".ing-name", li).textContent = ing.name || "Neue Zutat";
  const meta = $(".ing-meta", li);
  meta.textContent = ingredientMeta(ing);
  meta.classList.toggle("warn-text", !!ingredientProblem(ing));
  updateReditSum();
}

async function onReditLookup() {
  if (!$("#redit-lines").value.trim()) {
    toast("Erst Zutaten eintippen, z. B. „60 g Haferflocken“.", true);
    $("#redit-lines").focus();
    return;
  }
  await lookupLines();
}

/* Eingetippte Zutaten von der KI nachschlagen lassen und übernehmen. true, wenn es geklappt hat. */
async function lookupLines() {
  const text = $("#redit-lines").value.trim();
  if (!text) return true;
  const dialog = $("#dlg-recipe-edit");
  setBusy(dialog, $("#redit-busy"), true);
  try {
    const result = await api("/api/recipes/lookup", { method: "POST", json: { text } });
    state.redit.ingredients.push(...result.ingredients);
    state.redit.open = -1;
    $("#redit-lines").value = "";
    renderReditList();
    const n = result.ingredients.length;
    const cost = result.cost_usd ? ` für ca. ${cents(result.cost_usd)}` : "";
    toast(`${n} ${n === 1 ? "Zutat" : "Zutaten"} ergänzt${cost} – Mengen kurz prüfen`);
    return true;
  } catch (err) {
    toast(err.message, true);
    return false;
  } finally {
    setBusy(dialog, $("#redit-busy"), false);
  }
}

function onReditManual() {
  const r = state.redit;
  r.ingredients.push({
    name: "",
    amount: 100,
    unit: "g",
    kcal_100: null,
    protein_100: null,
    carbs_100: null,
    fat_100: null,
    fiber_100: null,
    sugar_100: null,
    source: "eigene",
    code: null,
    note: null,
  });
  r.open = r.ingredients.length - 1;
  renderReditList();
  $(`#redit-list .ing[data-i="${r.open}"] input[data-f="name"]`).focus();
}

function addBarcodeIngredient(p, amount) {
  const brand = p.brand && !p.name.toLowerCase().includes(p.brand.toLowerCase()) ? ` (${p.brand})` : "";
  const macro = (value) => (value != null && value >= 0 && value <= 100 ? Math.round(value * 10) / 10 : null);
  state.redit.ingredients.push({
    name: (p.name + brand).slice(0, 80),
    amount,
    unit: p.unit,
    kcal_100: p.kcal_100,
    protein_100: macro(p.protein_100),
    carbs_100: macro(p.carbs_100),
    fat_100: macro(p.fat_100),
    fiber_100: macro(p.fiber_100),
    sugar_100: macro(p.sugar_100),
    source: "barcode",
    code: p.code,
    note: null,
  });
  state.redit.open = -1;
  renderReditList();
  toast(`${p.name} als Zutat übernommen`);
}

async function onReditSave(event) {
  event.preventDefault();
  const r = state.redit;
  if (state.reditSaving) return; // doppeltes Tippen legt sonst zwei gleiche Favoriten an
  const name = $("#redit-name").value.trim();
  if (!name) {
    toast("Bitte dem Gericht einen Namen geben.", true);
    $("#redit-name").focus();
    return;
  }
  // Noch eingetippte Zutaten? Dann jetzt nachschlagen – und zum Prüfen offen lassen, falls etwas fehlt
  state.reditSaving = true;
  $("#redit-save").disabled = true;
  try {
    if (!(await lookupLines())) return;
    await saveRecipe(r, name);
  } finally {
    state.reditSaving = false;
    $("#redit-save").disabled = false;
  }
}

async function saveRecipe(r, name) {
  if (!r.ingredients.length) {
    toast("Bitte mindestens eine Zutat hinzufügen.", true);
    return;
  }
  const bad = r.ingredients.findIndex((ing) => ingredientProblem(ing));
  if (bad >= 0) {
    r.open = bad;
    renderReditList();
    toast(`${r.ingredients[bad].name || "Zutat"}: ${ingredientProblem(r.ingredients[bad])}.`, true);
    return;
  }
  if (!r.ingredients.some((ing) => ing.amount > 0)) {
    toast("Bitte bei mindestens einer Zutat eine Menge angeben.", true);
    return;
  }
  try {
    const saved = await api(r.id ? `/api/recipes/${r.id}` : "/api/recipes", {
      method: r.id ? "PUT" : "POST",
      json: { name, ingredients: r.ingredients, from_meal_id: r.id ? null : r.fromMeal },
    });
    $("#dlg-recipe-edit").close();
    loadRecipes();
    const meal = state.currentMeal;
    if (!r.id && r.fromMeal && meal && meal.id === r.fromMeal && $("#dlg-meal").open) {
      meal.recipe_id = saved.id; // der Knopf wird zu „Mengen anpassen & nochmal eintragen“
      renderMealDetail(meal);
      loadDay();
    }
    if (r.then === "entry") openRecipeEntry(saved);
    else toast(`„${saved.name}“ als Favorit gespeichert – unter „＋ Mahlzeit“ → Favoriten`);
  } catch (err) {
    toast(err.message, true);
  }
}

async function onReditDelete() {
  const r = state.redit;
  if (!r.id || !confirm("Dieses Gericht löschen? Schon eingetragene Mahlzeiten bleiben erhalten.")) return;
  try {
    await api(`/api/recipes/${r.id}`, { method: "DELETE" });
    $("#dlg-recipe-edit").close();
    $("#dlg-recipe").close();
    loadRecipes();
    toast("Gericht gelöscht");
  } catch (err) {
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
      meal.model && meal.kcal_min != null && meal.kcal_max && meal.kcal_max > 0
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
      </div>
      ${
        meal.fiber_g != null || meal.sugar_g != null
          ? `<p class="macro-more">${[
              meal.sugar_g != null ? `davon Zucker ${fmt1(meal.sugar_g)} g` : "",
              meal.fiber_g != null ? `Ballaststoffe ${fmt1(meal.fiber_g)} g` : "",
            ]
              .filter(Boolean)
              .join(" · ")}</p>`
          : ""
      }`;
    if (meal.items.length) {
      body += `
        <table class="items"><tbody>
          ${meal.items
            .map(
              (item, index) => `
            <tr class="item-row${item.changed ? " changed" : ""}${item.removed ? " removed" : ""}" data-index="${index}">
              <td><span class="item-name">${esc(item.name)}</span><span class="portion">${esc(item.portion)}${
                item.added
                  ? ` <small>· ergänzt${
                      item.added_by
                        ? ` von ${esc(item.added_by)}`
                        : item.also_at.length
                          ? `, auch bei ${esc(item.also_at.join(", "))}`
                          : ""
                    }</small>`
                  : item.changed && !item.removed
                    ? ` <small>· statt ${esc(item.base_portion)}</small>`
                    : ""
              }</span></td>
              <td>${item.removed ? "–" : `${fmt(item.kcal)} kcal`}</td>
            </tr>`,
            )
            .join("")}
        </tbody></table>
        <div class="item-edit" id="item-edit" hidden></div>
        ${localStorage.getItem("itemEditUsed") ? "" : '<p class="items-hint">Lange auf eine Zutat drücken, um ihre Menge zu ändern.</p>'}`;
    }
    if (meal.is_food !== false) {
      body += `
        <div class="item-add" id="item-add">
          <button type="button" class="link-btn" data-action="item-add">＋ Zutat ergänzen</button>
        </div>`;
    }
    if (meal.notes) body += `<div class="note"><p>💡 ${esc(meal.notes)}</p></div>`;
    if (meal.model_label) {
      const cost = meal.ai_cost_usd ? ` · KI-Kosten ca. ${cents(meal.ai_cost_usd)}` : "";
      body += `<p class="model-line">Geschätzt mit ${esc(meal.model_label)}${cost}</p>`;
    }
    const recipeButton = meal.recipe_id
      ? '<button type="button" class="btn secondary" data-action="recipe-again">🍲 Mengen anpassen &amp; nochmal eintragen</button>'
      : meal.items.length && meal.is_food !== false
        ? '<button type="button" class="btn secondary" data-action="save-recipe">⭐ Als Favorit speichern</button>'
        : "";
    body += `
      <div class="detail-repeat stack">
        <button type="button" class="btn secondary" data-action="repeat">🔁 Heute nochmal essen</button>
        ${recipeButton}
        ${shareBlock(meal)}
      </div>`;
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

/* Mahlzeit aus einer Packung (Barcode): die Nährwerte pro 100 g lassen sich genau zurückrechnen – ohne KI */
function packageIngredient(meal) {
  const code = /Open Food Facts \(Barcode (\d+)\)/.exec(meal.notes || "");
  const item = meal.items.length === 1 ? meal.items[0] : null;
  const amount = item && /^([\d.,]+)\s*(g|ml)$/.exec(String(item.portion || "").trim());
  if (!code || !amount) return null;
  const grams = Number(amount[1].replace(/\./g, "").replace(",", "."));
  if (!(grams > 0)) return null;
  const per100 = (value) => (value == null ? null : Math.min(100, Math.round((value / grams) * 1000) / 10));
  return {
    name: item.name.slice(0, 80),
    amount: grams,
    unit: amount[2],
    kcal_100: Math.round((meal.kcal / grams) * 1000) / 10,
    protein_100: per100(meal.protein_g),
    carbs_100: per100(meal.carbs_g),
    fat_100: per100(meal.fat_g),
    fiber_100: per100(meal.fiber_g),
    sugar_100: per100(meal.sugar_g),
    source: "barcode",
    code: code[1],
    note: null,
  };
}

/* „Gemeinsam gegessen“ nachträglich: die gespeicherte Mahlzeit auch bei jemand anderem eintragen */
const SHARE_FACTORS = [
  ["0.5", "½"],
  ["0.75", "¾"],
  ["1", "gleich viel"],
  ["1.25", "1¼"],
  ["1.5", "1½"],
];

function shareBlock(meal) {
  const people = state.household || [];
  if (!people.length || meal.shared_from) return "";
  const done = meal.shared_to || [];
  const open = people.filter((p) => !done.some((s) => s.user_id === p.id));
  const chips = SHARE_FACTORS.map(
    ([value, label]) =>
      `<label><input type="radio" name="detail_share_factor" value="${value}" ${value === "1" ? "checked" : ""}><span>${label}</span></label>`,
  ).join("");
  return `
    ${done.length ? `<p class="share-done">👥 Auch bei ${esc(done.map((s) => s.name).join(" und "))} eingetragen</p>` : ""}
    ${open
      .map(
        (p) =>
          `<button type="button" class="btn secondary" data-action="share" data-person="${p.id}">👥 Auch bei ${esc(p.name)} eintragen</button>`,
      )
      .join("")}
    <div class="share-portion share-panel" id="detail-share" hidden>
      <span class="share-label">Portion von <b id="detail-share-name"></b> im Vergleich zu deiner</span>
      <div class="chips">${chips}</div>
      <button type="button" class="btn primary" data-action="share-confirm">Eintragen</button>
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

/* ---------------------------------------------- Menge einer Zutat ändern (lange drücken) */
const ITEM_FACTORS = [
  [0.5, "½"],
  [0.75, "¾"],
  [1.25, "1¼"],
  [1.5, "1½"],
  [2, "2×"],
];

const roundAmount = (value, unit) => (unit === "x" ? Math.round(value * 100) / 100 : Math.round(value * 10) / 10);
const amountLabel = (amount, item) =>
  item.unit === "x" ? `${decimal(amount)} × ${item.base_portion}` : `${decimal(amount)} ${item.unit}`;

function bindItemLongPress() {
  const box = $("#meal-detail");
  let timer = null;
  let start = null;
  const cancel = () => {
    clearTimeout(timer);
    timer = null;
  };
  box.addEventListener("pointerdown", (event) => {
    const row = event.target.closest(".item-row");
    if (!row || event.button > 0) return;
    start = { x: event.clientX, y: event.clientY };
    cancel();
    timer = setTimeout(() => {
      timer = null;
      if (navigator.vibrate) navigator.vibrate(15);
      showItemEditor(Number(row.dataset.index));
    }, 450);
  });
  box.addEventListener("pointermove", (event) => {
    if (timer && start && Math.hypot(event.clientX - start.x, event.clientY - start.y) > 10) cancel();
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach((type) => box.addEventListener(type, cancel));
  $("#dlg-meal").addEventListener("scroll", cancel, { passive: true });
  box.addEventListener("contextmenu", (event) => {
    const row = event.target.closest(".item-row");
    if (!row) return;
    event.preventDefault(); // Rechtsklick am PC, langes Drücken auf Android
    cancel();
    showItemEditor(Number(row.dataset.index));
  });
  box.addEventListener("input", (event) => {
    if (event.target.id === "ie-amount") updateItemPreview();
  });
  box.addEventListener("keydown", (event) => {
    if (event.target.id === "ie-amount" && event.key === "Enter") {
      event.preventDefault();
      box.querySelector('[data-ie="ok"]').click();
    }
    if (event.target.id === "item-add-text" && event.key === "Enter") {
      event.preventDefault();
      addMealItem();
    }
  });
}

function showItemEditor(index) {
  const meal = state.currentMeal;
  const item = meal && meal.items[index];
  const panel = $("#item-edit");
  if (!item || !panel) return;
  state.itemEdit = { index, item, mealId: meal.id };
  $$("#meal-detail .item-row").forEach((row) => row.classList.toggle("selected", Number(row.dataset.index) === index));
  const unitless = item.unit === "x";
  const estimated = unitless ? item.base_portion : `${decimal(item.base_amount)} ${item.unit}`;
  panel.innerHTML = `
    <div class="ie-head"><b>${esc(item.name)}</b><span>${item.added ? "ergänzt" : "geschätzt"}: ${esc(estimated)}</span></div>
    <div class="ie-input">
      <input type="number" id="ie-amount" min="0" step="any" inputmode="decimal"
        value="${item.removed ? item.base_amount : item.amount}" aria-label="Menge">
      <span class="ie-unit">${unitless ? `× ${esc(item.base_portion)}` : item.unit}</span>
      <span class="ie-kcal" id="ie-kcal"></span>
    </div>
    <div class="ie-chips">${ITEM_FACTORS.map(
      ([factor, label]) => `<button type="button" data-ie-factor="${factor}">${label}</button>`,
    ).join("")}</div>
    ${
      item.added && item.also_at.length
        ? `<label class="check ie-also"><input type="checkbox" id="ie-also" checked>
            <span>Beim Entfernen auch bei ${esc(item.also_at.join(", "))} entfernen</span></label>`
        : ""
    }
    <div class="ie-actions">
      ${
        item.added
          ? '<button type="button" class="btn ghost small" data-ie="delete">Entfernen</button>'
          : item.removed
            ? "<span></span>"
            : '<button type="button" class="btn ghost small" data-ie="remove">Weglassen</button>'
      }
      <span class="ie-right">
        <button type="button" class="btn secondary small" data-ie="cancel">Abbrechen</button>
        <button type="button" class="btn primary small" data-ie="ok">${item.removed ? "Wieder dazu" : "Übernehmen"}</button>
      </span>
    </div>`;
  panel.hidden = false;
  updateItemPreview();
  $$(".items-hint").forEach((hint) => hint.remove());
  panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function hideItemEditor() {
  const panel = $("#item-edit");
  if (panel) panel.hidden = true;
  $$("#meal-detail .item-row.selected").forEach((row) => row.classList.remove("selected"));
  state.itemEdit = null;
}

function updateItemPreview() {
  const edit = state.itemEdit;
  const out = $("#ie-kcal");
  if (!edit || !out) return;
  const amount = Number(String($("#ie-amount").value).replace(",", "."));
  if ($("#ie-amount").value === "" || !(amount >= 0)) {
    out.textContent = "";
    return;
  }
  const kcal = Math.round((edit.item.base_kcal * amount) / edit.item.base_amount);
  const diff = kcal - (edit.item.removed ? 0 : edit.item.kcal);
  out.innerHTML = `≈ ${fmt(kcal)} kcal${diff ? ` <small>(${diff > 0 ? "+" : "−"}${fmt(Math.abs(diff))})</small>` : ""}`;
}

async function saveItemAmount(amount, undo = false) {
  const edit = state.itemEdit;
  const meal = state.currentMeal;
  if (!edit || !meal || meal.id !== edit.mealId) return;
  const { index, item } = edit;
  try {
    const updated = await api(`/api/meals/${meal.id}/items/${index}`, { method: "PATCH", json: { amount } });
    localStorage.setItem("itemEditUsed", "1");
    state.itemEdit = null;
    if ($("#dlg-meal").open && state.currentMeal && state.currentMeal.id === updated.id) {
      state.currentMeal = updated;
      renderMealDetail(updated);
    }
    loadDay();
    if (undo) {
      toast("Rückgängig gemacht");
      return;
    }
    const diff = updated.kcal - meal.kcal;
    const what = amount === 0 ? "weggelassen" : amountLabel(amount, item);
    const previous = item.removed ? 0 : item.amount;
    toast(
      `${item.name}: ${what} · ${diff >= 0 ? "+" : "−"}${fmt(Math.abs(diff))} kcal`,
      false,
      {
        label: "Rückgängig",
        run: () => {
          state.itemEdit = { index, item, mealId: updated.id };
          saveItemAmount(previous, true);
        },
      },
    );
  } catch (err) {
    toast(err.message, true);
  }
}

/* Vergessene Zutat ergänzen: die KI schlägt nur diese eine Zutat nach */
function showItemAdd() {
  hideItemEditor();
  const box = $("#item-add");
  if (!box) return;
  box.innerHTML = `
    <div class="item-add-form">
      <input type="text" id="item-add-text" maxlength="200" autocomplete="off" enterkeyhint="done"
        placeholder="z. B. 1 EL Olivenöl" aria-label="Zutat mit Menge">
      ${(state.currentMeal.linked || [])
        .map(
          (link) => `
        <label class="check item-add-also"><input type="checkbox" data-also="${link.meal_id}" checked>
          <span>Auch bei ${esc(link.name)} ergänzen${
            link.factor !== 1 ? ` <small>· passend zur Portion (${fmt(link.factor * 100)} %)</small>` : ""
          }</span></label>`,
        )
        .join("")}
      <div class="ie-actions">
        <span class="hint">Mit Menge – die KI schlägt nur diese Zutat nach.</span>
        <span class="ie-right">
          <button type="button" class="btn secondary small" data-action="item-add-cancel">Abbrechen</button>
          <button type="button" class="btn primary small" data-action="item-add-ok">Hinzufügen</button>
        </span>
      </div>
    </div>`;
  $("#item-add-text").focus();
  box.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function hideItemAdd() {
  const box = $("#item-add");
  if (box) box.innerHTML = '<button type="button" class="link-btn" data-action="item-add">＋ Zutat ergänzen</button>';
}

async function addMealItem() {
  const meal = state.currentMeal;
  const input = $("#item-add-text");
  const text = input ? input.value.trim() : "";
  if (!meal || !input) return;
  if (!text) return toast("Bitte die Zutat mit Menge eintippen", true);
  const button = $('#item-add [data-action="item-add-ok"]');
  if (button.disabled) return;
  const also = $$("#item-add [data-also]")
    .filter((box) => box.checked)
    .map((box) => Number(box.dataset.also));
  button.disabled = true;
  button.textContent = "Schlage nach …";
  input.disabled = true;
  try {
    const updated = await api(`/api/meals/${meal.id}/items`, { method: "POST", json: { text, also } });
    const added = updated.items.slice(meal.items.length);
    if ($("#dlg-meal").open && state.currentMeal && state.currentMeal.id === updated.id) {
      state.currentMeal = updated;
      renderMealDetail(updated);
    }
    loadDay();
    const names = added.map((item) => `${item.name} (${item.portion})`).join(", ");
    const diff = updated.kcal - meal.kcal;
    const first = meal.items.length;
    const alsoText = updated.also && updated.also.length ? ` · auch bei ${updated.also.map((a) => a.name).join(", ")}` : "";
    toast(`${names || "Zutat"} ergänzt · +${fmt(diff)} kcal${alsoText}`, false, {
      label: "Rückgängig",
      run: async () => {
        try {
          let current = updated;
          for (let i = added.length - 1; i >= 0; i--) {
            current = await api(`/api/meals/${updated.id}/items/${first + i}?also=1`, { method: "DELETE" });
          }
          if ($("#dlg-meal").open && state.currentMeal && state.currentMeal.id === current.id) {
            state.currentMeal = current;
            renderMealDetail(current);
          }
          loadDay();
          toast("Rückgängig gemacht");
        } catch (err) {
          toast(err.message, true);
        }
      },
    });
  } catch (err) {
    toast(err.message, true);
    if ($("#item-add-text")) {
      input.disabled = false;
      button.disabled = false;
      button.textContent = "Hinzufügen";
    }
  }
}

async function deleteAddedItem() {
  const edit = state.itemEdit;
  const meal = state.currentMeal;
  if (!edit || !meal || meal.id !== edit.mealId) return;
  const also = $("#ie-also") && $("#ie-also").checked ? "?also=1" : "";
  try {
    const updated = await api(`/api/meals/${meal.id}/items/${edit.index}${also}`, { method: "DELETE" });
    state.itemEdit = null;
    if ($("#dlg-meal").open && state.currentMeal && state.currentMeal.id === updated.id) {
      state.currentMeal = updated;
      renderMealDetail(updated);
    }
    loadDay();
    const alsoText = updated.also && updated.also.length ? ` · auch bei ${updated.also.join(", ")}` : "";
    toast(`${edit.item.name} entfernt · −${fmt(meal.kcal - updated.kcal)} kcal${alsoText}`);
  } catch (err) {
    toast(err.message, true);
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
  const factor = event.target.closest("[data-ie-factor]");
  if (factor) {
    const item = state.itemEdit && state.itemEdit.item;
    if (item) $("#ie-amount").value = roundAmount(Number(factor.dataset.ieFactor) * item.base_amount, item.unit);
    updateItemPreview();
    return;
  }
  const ie = event.target.closest("[data-ie]")?.dataset.ie;
  if (ie === "cancel") return hideItemEditor();
  if (ie === "remove") return saveItemAmount(0);
  if (ie === "delete") return deleteAddedItem();
  if (ie === "ok") {
    const amount = Number(String($("#ie-amount").value).replace(",", "."));
    if ($("#ie-amount").value === "" || !(amount >= 0)) return toast("Bitte eine Menge eingeben", true);
    return saveItemAmount(amount);
  }
  const action = event.target.closest("[data-action]")?.dataset.action;
  if (!meal || !action) return;
  if (action === "item-add") return showItemAdd();
  if (action === "item-add-cancel") return hideItemAdd();
  if (action === "item-add-ok") return addMealItem();
  if (action === "retry") {
    await reanalyze(meal);
  } else if (action === "save-recipe") {
    const packaged = packageIngredient(meal);
    openRecipeEditor(null, {
      then: "toast",
      fromMeal: meal.id,
      name: meal.dish_name || "",
      ingredients: packaged ? [packaged] : null,
      lines: packaged
        ? ""
        : meal.items
            .filter((item) => !item.removed)
            .map((item) => `${item.portion} ${item.name}`)
            .join("\n"),
    });
  } else if (action === "recipe-again") {
    try {
      state.recipes = await api("/api/recipes");
      const recipe = state.recipes.find((r) => r.id === meal.recipe_id);
      if (!recipe) throw new Error("Dieses Gericht gibt es nicht mehr.");
      openRecipeEntry(recipe);
    } catch (err) {
      toast(err.message, true);
    }
  } else if (action === "share") {
    const button = event.target.closest("[data-person]");
    const person = householdPerson(button.dataset.person);
    if (!person) return;
    state.sharePerson = person;
    $$('#meal-detail [data-action="share"]').forEach((b) => (b.hidden = b === button));
    $("#detail-share-name").textContent = person.name;
    $("#detail-share").hidden = false;
  } else if (action === "share-confirm") {
    const person = state.sharePerson;
    if (!person) return;
    const factor = Number(($('input[name="detail_share_factor"]:checked') || {}).value || 1);
    const button = event.target.closest("button");
    button.disabled = true;
    try {
      const updated = await api(`/api/meals/${meal.id}/share`, {
        method: "POST",
        json: { user_id: person.id, factor },
      });
      openMealDialog(updated);
      toast(`Bei ${updated.shared.name} eingetragen (${fmt(updated.shared.kcal)} kcal)`);
      loadDay();
    } catch (err) {
      button.disabled = false;
      toast(err.message, true);
    }
  } else if (action === "repeat") {
    try {
      const copy = await api(`/api/meals/${meal.id}/repeat`, { method: "POST", json: { eaten_at: nowLocal() } });
      $("#dlg-meal").close();
      goToDay(copy.eaten_at.slice(0, 10));
      toast(`${mealTitle(copy)} eingetragen (${fmt(copy.kcal)} kcal)`, false, undoAction(copy));
    } catch (err) {
      toast(err.message, true);
    }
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

/* Verlauf: zwei Bereiche – Trends (Kalorien, Gewicht, Körper) und Monatsbericht */
function showHist(tab) {
  state.hist = tab === "month" ? "month" : "trends";
  $$(".hist-seg [data-hist]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.hist === state.hist)));
  $("#hist-trends").hidden = state.hist !== "trends";
  $("#hist-month").hidden = state.hist !== "month";
}

async function loadHistory() {
  loadMonth();
  try {
    const data = await api(`/api/stats?days=30&end=${todayStr()}`);
    renderChart(data);
    renderHistoryStats(data);
    renderHistoryEnergy(data.energy);
    renderWeight(await api("/api/weight?days=90"));
    renderBody(await api("/api/body?days=90"));
  } catch (err) {
    toast(err.message, true);
  }
}

/* Verlaufsdiagramm (Gewicht, Körperfett, Magermasse): Linien und Punkte über die Tage.
   Gezeichnet wird erst ab dem ersten Wert, sonst bleibt links viel leere Fläche. */
function trendSvg({ points: all, lines = [], dots = [], label, minSpan = 2, height = 140 }) {
  const series = [...lines, ...dots];
  const first = all.findIndex((p) => series.some((s) => p[s.key] != null));
  const points = all.slice(Math.max(0, first));
  const values = points.flatMap((p) => series.map((s) => p[s.key])).filter((v) => v != null);
  let low = Math.min(...values);
  let high = Math.max(...values);
  const pad = Math.max(0.4, (minSpan - (high - low)) / 2);
  low = Math.floor((low - pad) * 2) / 2;
  high = Math.ceil((high + pad) * 2) / 2;

  const width = 300;
  const left = 30;
  const top = 8;
  const bottom = 18;
  const plotWidth = width - left - 4;
  const plotHeight = height - top - bottom;
  const x = (i) => left + (points.length === 1 ? plotWidth / 2 : (i / (points.length - 1)) * plotWidth);
  const y = (v) => top + plotHeight - ((v - low) / (high - low)) * plotHeight;
  const path = (key) => {
    const coords = points
      .map((p, i) => (p[key] == null ? null : `${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`))
      .filter(Boolean);
    return coords.length > 1 ? `<polyline points="${coords.join(" ")}"></polyline>` : "";
  };
  const dotGroup = ({ key, cls, unit, r = 2.8 }) =>
    `<g class="${cls}">${points
      .map((p, i) =>
        p[key] == null
          ? ""
          : `<circle cx="${x(i).toFixed(1)}" cy="${y(p[key]).toFixed(1)}" r="${r}">
               <title>${shortDay(p.date)}: ${fmt1(p[key])} ${unit}</title></circle>`,
      )
      .join("")}</g>`;
  const grid = [low, (low + high) / 2, high]
    .map(
      (v) => `
      <line class="grid" x1="${left}" x2="${width}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"></line>
      <text x="${left - 4}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end">${fmt1(v)}</text>`,
    )
    .join("");
  const last = points.length - 1;
  const labelIdx = [...new Set([0, Math.floor(last / 2), last])];
  const labels = labelIdx
    .map((i) => {
      const anchor = last === 0 ? "middle" : i === 0 ? "start" : i === last ? "end" : "middle";
      const text = parseDay(points[i].date).toLocaleDateString("de-DE", { day: "numeric", month: "numeric" });
      return `<text x="${x(i).toFixed(1)}" y="${height - 4}" text-anchor="${anchor}">${text}</text>`;
    })
    .join("");
  return `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(label)}">
      ${grid}
      ${lines.map((s) => `<g class="${s.cls}">${path(s.key)}</g>`).join("")}
      ${dots.map(dotGroup).join("")}
      ${labels}
    </svg>`;
}

/* Gewicht: gewogen (Punkte) und laut Kalorienbilanz (gestrichelt) */
/* „Anfang/Mitte/Ende März“ – eine Prognose ist nie auf den Tag genau */
function roughDate(day) {
  const d = parseDay(day);
  const part = d.getDate() <= 10 ? "Anfang" : d.getDate() <= 20 ? "Mitte" : "Ende";
  const month = d.toLocaleDateString("de-DE", { month: "long" });
  return `${part} ${month}${d.getFullYear() !== new Date().getFullYear() ? ` ${d.getFullYear()}` : ""}`;
}

function forecastText(s) {
  if (s.kind === "reach") return { text: roughDate(s.reach_on), cls: "good" };
  if (s.kind === "plateau") return { text: `pendelt sich bei ${fmt1(s.equilibrium_kg)} kg ein`, cls: "" };
  if (s.kind === "far") return { text: "erst in über 3 Jahren", cls: "" };
  if (s.kind === "flat") return { text: "Gewicht bleibt etwa gleich", cls: "" };
  return { text: `eher weg vom Ziel (${signedKg(s.pace_kg_week)}/Woche)`, cls: "bad" };
}

function renderTarget(t) {
  const el = $("#weight-target");
  el.hidden = false;
  if (!t) {
    el.innerHTML = '<button type="button" class="link-btn target-set" data-action="target">🎯 Zielgewicht festlegen</button>';
    return;
  }
  const head = t.reached
    ? `<span>🎯 Ziel <b>${fmt1(t.target_kg)} kg</b> erreicht 🎉</span>`
    : `<span>🎯 Ziel <b>${fmt1(t.target_kg)} kg</b></span>${
        t.remaining_kg != null ? `<span class="muted">noch ${fmt1(t.remaining_kg)} kg</span>` : ""
      }`;
  const bar = t.progress != null || t.reached
    ? `<div class="pg-bar target-bar"><i style="width:${((t.reached ? 1 : t.progress) * 100).toFixed(1)}%"></i></div>`
    : "";
  const row = (label, sub, result) =>
    `<div class="target-row"><span>${label}${sub ? ` <small>${sub}</small>` : ""}</span>${result}</div>`;
  let rows = "";
  if (!t.reached) {
    if (t.missing === "weight") {
      rows = row("Für die Prognose fehlt dein Gewicht", "", "");
    } else if (t.missing === "profile") {
      rows = row("Für die Prognose fehlen Körperdaten", "Einstellungen", "");
    } else {
      const eat = t.scenarios.eating;
      const goal = t.scenarios.goal;
      const show = (s) => {
        const f = forecastText(s);
        return `<b class="${f.cls}">${esc(f.text)}</b>`;
      };
      rows += eat
        ? row("So wie du isst", `Ø ${fmt(eat.intake)} kcal`, show(eat))
        : row("So wie du isst", "", '<span class="muted">noch zu wenige Tage erfasst</span>');
      rows += row("Mit Kalorienziel", `${fmt(goal.intake)} kcal`, show(goal));
    }
  }
  el.innerHTML = `
    <button type="button" class="target-head" data-action="target" aria-label="Zielgewicht ändern">${head}</button>
    ${bar}${rows}`;
}

function renderWeight(data) {
  const chart = $("#weight-chart");
  const hint = $("#weight-hint");
  const empty = !data.measured_count;
  if (empty) $("#weight-target").hidden = true;
  else renderTarget(data.target);
  $("#weight-empty").hidden = !empty;
  $("#weight-explain").hidden = empty;
  $("#weight-stats").hidden = empty;
  if (empty) {
    chart.innerHTML = "";
    $("#weight-empty").textContent =
      "Noch kein Gewicht eingetragen. Trag es in der Tagesansicht ein („Aktivität eintragen“) oder schick es " +
      "per Kurzbefehl aus Apple Health – dann siehst du hier gewogenes und berechnetes Gewicht nebeneinander.";
    return;
  }
  const latest = [...data.points].reverse().find((p) => p.weight != null);
  const c = data.compare;
  const kg = (v) => `${fmt1(v)}<small> kg</small>`;
  const kgChange = (v) => `${sign(Math.round(v * 10))}${kg(Math.abs(v))}`;
  const tiles = [statTile(kg(latest.weight), `gewogen am ${sinceText(latest.date)}`)];
  if (c) {
    tiles.push(statTile(kgChange(c.measured_kg), `gewogen seit ${sinceText(c.since)}`));
    if (c.estimated_kg != null) tiles.push(statTile(kgChange(c.estimated_kg), "laut Kalorienbilanz"));
  }
  $("#weight-stats").classList.toggle("two", tiles.length === 2);
  $("#weight-stats").classList.toggle("one", tiles.length === 1);
  $("#weight-stats").innerHTML = tiles.join("");
  chart.innerHTML = `
    ${trendSvg({
      points: data.points,
      lines: [
        { key: "estimate", cls: "est-line" },
        { key: "weight", cls: "weight-line" },
      ],
      dots: [{ key: "weight", cls: "weight-dots", unit: "kg" }],
      label: `Gewicht der letzten ${data.days} Tage`,
    })}
    <div class="chart-legend">
      <span><i class="lg-weight"></i>gewogen</span>
      ${data.points.some((p) => p.estimate != null) ? '<span><i class="lg-est"></i>laut Kalorienbilanz</span>' : ""}
    </div>`;

  let text = "";
  if (c) {
    text =
      "Die gestrichelte Linie zeigt, wie sich dein Gewicht laut deinen Einträgen und deinem Verbrauch entwickeln " +
      "müsste. Kurzfristig schwankt die Waage um 1–2 kg (Wasser). Laufen beide Linien über Wochen deutlich " +
      "auseinander, wird wohl etwas zu wenig eingetragen oder der Verbrauch ist anders als geschätzt – " +
      "dann das Kalorienziel anpassen.";
  } else {
    text = "Ab dem zweiten Wiegen siehst du hier, wie sich dein Gewicht im Vergleich zur Rechnung entwickelt.";
  }
  if (data.profile_missing) text += " Für die berechnete Linie fehlen noch Körperdaten (Einstellungen).";
  if (data.target) {
    text +=
      " 🎯 Die Prognose zum Zielgewicht rechnet mit deinem Essen der letzten 4 Wochen (nur vollständig erfasste " +
      "Tage) bzw. mit deinem Kalorienziel und mit deinem Verbrauch. Weil der Verbrauch mit dem Gewicht etwas " +
      "sinkt, wird es zum Ende hin langsamer – isst man immer gleich viel, pendelt sich das Gewicht irgendwo ein. " +
      "Zeigt die Waage über Wochen weniger Veränderung als die Rechnung, ist auch die Prognose zu optimistisch. " +
      "Ziel ändern: auf „🎯 Ziel“ tippen.";
  }
  hint.textContent = text;
}

/* Zielgewicht festlegen oder ändern: in den Einstellungen bei den Körperdaten */
function openTargetSetting() {
  openSettings();
  setTimeout(() => {
    const input = $("#body-target");
    input.scrollIntoView({ block: "center", behavior: "smooth" });
    input.focus({ preventScroll: true });
  }, 300);
}

/* Körperfett und Magermasse von der Waage: einzelne Messungen (Punkte) und Ø 7 Tage (Linie) */
function renderBody(data) {
  const card = $("#body-card");
  card.hidden = !data.body_fat_count && !data.lean_count;
  if (card.hidden) return;
  const chart = (key, unit, cls, label) =>
    trendSvg({
      points: data.points,
      lines: [{ key: `${key}_avg`, cls: `avg-line ${cls}` }],
      dots: [{ key, cls: `raw-dots ${cls}`, unit, r: 2.2 }],
      label,
      height: 120,
    });
  $("#fat-block").hidden = !data.body_fat_count;
  $("#fat-chart").innerHTML = data.body_fat_count
    ? chart("body_fat", "%", "c-fat", `Körperfett der letzten ${data.days} Tage`)
    : "";
  $("#lean-block").hidden = !data.lean_count;
  $("#lean-chart").innerHTML = data.lean_count
    ? chart("lean", "kg", "c-lean", `Magermasse der letzten ${data.days} Tage`)
    : "";

  const fat = data.body_fat_change;
  const lean = data.lean_change;
  const lastAvg = (key) => {
    const p = [...data.points].reverse().find((x) => x[`${key}_avg`] != null);
    return p ? p[`${key}_avg`] : null;
  };
  const change = (c, unit, better) => {
    if (!c) return null;
    const rating = Math.abs(c.change) < 0.05 ? "" : (c.change < 0) === (better === "down") ? "good" : "bad";
    const number = `${sign(Math.round(c.change * 10))}${fmt1(Math.abs(c.change))}`;
    return { text: `${number} ${unit} seit ${sinceText(c.since)}`, rating };
  };
  const tiles = [];
  const fatNow = lastAvg("body_fat");
  const leanNow = lastAvg("lean");
  if (fatNow != null) tiles.push(statTile(`${fmt1(fatNow)}<small> %</small>`, "Körperfett (Ø 7 Tage)", change(fat, "Pkt.", "down")));
  if (leanNow != null) tiles.push(statTile(`${fmt1(leanNow)}<small> kg</small>`, "Magermasse (Ø 7 Tage)", change(lean, "kg", "up")));
  $("#body-stats").innerHTML = tiles.join("");
  $("#body-stats").hidden = !tiles.length;

  let text = fat || lean ? "" : "Sobald Messungen über mehr als eine Woche da sind, steht oben die Veränderung. ";
  text +=
    "Die Waage schätzt das per Strommessung – einzelne Werte schwanken je nach Wasserhaushalt oft um " +
    "1–2 Prozentpunkte. Aussagekräftig ist nur der Trend über Wochen, am besten immer zur gleichen Zeit " +
    "wiegen (z. B. morgens nach dem Aufstehen).";
  if (data.lean_derived) text += " Wo die Magermasse fehlt, ist sie aus Gewicht und Körperfett errechnet.";
  $("#body-hint").textContent = text;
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
  const kcal = (v) => (v == null ? "–" : `${fmt(v)}<small> kcal</small>`);
  $("#history-stats").innerHTML = `
    <div class="stat"><b>${kcal(avg7)}</b><span>Ø 7 Tage</span></div>
    <div class="stat"><b>${kcal(avg30)}</b><span>Ø 30 Tage</span></div>
    <div class="stat"><b>${onTarget}<small> / ${logged.length}</small></b><span>Tage im Ziel</span></div>`;
  $("#chart-goal").textContent = `Ziel ${fmt(goal)} kcal`;
}

function renderHistoryEnergy(e) {
  const el = $("#history-energy");
  if (e.est_change_kg != null) {
    el.innerHTML =
      `Energiebilanz <b>Ø ${esc(signed(e.avg_balance))} kcal</b> pro Tag ≈ <b>${esc(signedKg(e.est_change_kg))}</b> in 30 Tagen` +
      `<span class="muted"> · aus ${e.days_counted} vollständig erfassten Tagen</span>`;
  } else if (e.profile_missing) {
    el.textContent = "Mit Körperdaten in den Einstellungen schätzt die App auch, wie sich dein Gewicht entwickelt.";
  } else {
    el.textContent = "";
  }
  el.hidden = !el.textContent;
}

/* Kennzahl-Kachel: Wert, Beschriftung und optional eine Veränderung (grün = günstig, orange = ungünstig) */
function statTile(value, label, change = null) {
  const chg = change ? `<em class="chg ${change.rating || ""}">${esc(change.text)}</em>` : "";
  return `<div class="stat"><b>${value}</b><span>${esc(label)}</span>${chg}</div>`;
}
const sinceText = (day) => parseDay(day).toLocaleDateString("de-DE", { day: "numeric", month: "numeric" });


/* ================================================================ Wochenbericht */

function weekLabel(monday) {
  const sunday = shiftDay(monday, 6);
  const a = parseDay(monday);
  const b = parseDay(sunday);
  const kw = isoWeek(a);
  const from = a.toLocaleDateString("de-DE", { day: "numeric", month: a.getMonth() === b.getMonth() ? undefined : "short" });
  const to = b.toLocaleDateString("de-DE", { day: "numeric", month: "short" });
  return `KW ${kw} · ${from.replace(/\.$/, "")}.–${to}`;
}

function isoWeek(d) {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  t.setUTCDate(t.getUTCDate() + 4 - (t.getUTCDay() || 7));
  const yearStart = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return Math.ceil(((t - yearStart) / 86400000 + 1) / 7);
}

async function loadWeek() {
  if (!state.week) state.week = weekStartStr(todayStr());
  const requestId = ++state.weekRequest;
  const current = weekStartStr(todayStr());
  $("#week-label").textContent = state.week === current ? `Diese Woche · ${weekLabel(state.week).split(" · ")[1]}` : weekLabel(state.week);
  $("#next-week").disabled = state.week >= current;
  try {
    const data = await api(`/api/weeks/${state.week}`);
    if (requestId !== state.weekRequest) return;
    renderWeek(data);
    if (data.report && data.report.status === "ok" && state.me.unread_report === data.week_start) {
      state.me.unread_report = null;
      renderMe();
    }
  } catch (err) {
    toast(err.message, true);
  }
}

function stat(value, label) {
  return `<div class="stat"><b>${value}</b><span>${label}</span></div>`;
}

function renderWeek(data) {
  const s = data.stats;
  const elapsed = s.days_elapsed + (data.is_current ? 1 : 0);
  let hint = "";
  if (s.est_change_kg != null) {
    hint =
      `Geschätzte Gewichtsveränderung aus der Kalorienbilanz (Ø ${signed(s.avg_balance)} kcal am Tag, ` +
      `${s.days_counted} vollständig erfasste Tage; 7.700 kcal ≈ 1 kg).`;
  } else if (s.profile_missing) {
    hint = "Für Verbrauch und Gewichtsschätzung fehlen Körperdaten – siehe Einstellungen.";
  } else if (s.days_elapsed) {
    hint = "Für eine Gewichtsschätzung braucht es mindestens einen vollständig erfassten Tag.";
  }
  if (s.days_incomplete) {
    hint += ` ${s.days_incomplete} ${s.days_incomplete === 1 ? "Tag wirkt" : "Tage wirken"} unvollständig und ${
      s.days_incomplete === 1 ? "zählt" : "zählen"
    } nicht mit.`;
  }
  const b = data.budget;
  let budget = "";
  if (b && !data.is_future) {
    const pct = Math.min(100, (b.used / b.budget) * 100);
    let text;
    if (b.remaining < 0) text = `${fmt(-b.remaining)} kcal über dem Wochenbudget.`;
    else if (!data.is_current) text = `${fmt(b.remaining)} kcal unter dem Wochenbudget ✓`;
    else if (b.days_left === 1) text = `Für heute bleiben ${fmt(b.remaining)} kcal.`;
    else text = `Für heute und die ${b.days_left - 1} weiteren Tage bleiben ${fmt(b.remaining)} kcal – im Schnitt ${fmt(b.remaining / b.days_left)} pro Tag.`;
    const assumed = b.assumed_days
      ? ` ${b.assumed_days === 1 ? "Ein Tag ohne vollständige Einträge zählt" : `${b.assumed_days} Tage ohne vollständige Einträge zählen`} mit dem Tagesziel.`
      : "";
    budget = `
      <div class="wb-week ${b.remaining < 0 ? "over" : ""}">
        <div class="wb-head"><span>Wochenbudget <small>7 × ${fmt(data.goal)} kcal</small></span>
          <span>${fmt(b.used)} / ${fmt(b.budget)} kcal</span></div>
        <div class="wb-bar"><i style="width:${pct.toFixed(1)}%"></i></div>
        <p>${esc(text)}${esc(assumed)}</p>
      </div>`;
  }
  const weighed =
    s.measured_change_kg != null
      ? `<p class="weighed">⚖️ Gewogen: ${fmt1(s.weight_from)} → ${fmt1(s.weight_to)} kg <b>(${signedKg(s.measured_change_kg)})</b></p>`
      : "";

  const dayRows = s.days
    .filter((d) => d.status !== "zukunft")
    .map((d) => {
      const label = parseDay(d.date).toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "numeric" });
      const note =
        d.status === "fehlt"
          ? '<span class="muted">nichts eingetragen</span>'
          : `${fmt(d.intake)} kcal${
              d.balance != null && d.status === "ok" ? ` · <span class="${d.balance > 0 ? "plus" : "minus"}">${signed(d.balance)}</span>` : ""
            }${d.status === "unvollstaendig" ? ' · <span class="muted">unvollständig?</span>' : ""}${
              d.status === "heute" ? ' · <span class="muted">läuft noch</span>' : ""
            }`;
      return `<li><button type="button" class="week-day" data-day="${d.date}"><span>${esc(label)}</span><span>${note}</span></button></li>`;
    })
    .join("");

  $("#week-stats").innerHTML = data.is_future
    ? '<p class="muted">Diese Woche hat noch nicht begonnen.</p>'
    : `
      <div class="stat-row">
        ${stat(s.avg_intake == null ? "–" : fmt(s.avg_intake), "Ø kcal am Tag")}
        ${stat(`${s.days_logged}/${elapsed}`, "Tage erfasst")}
        ${stat(
          s.avg_protein_g == null ? "–" : `${fmt(s.avg_protein_g)} g`,
          data.protein_goal ? `Ø Eiweiß (Ziel ${fmt(data.protein_goal)})` : "Ø Eiweiß",
        )}
      </div>
      <div class="stat-row">
        ${stat(s.avg_expenditure == null ? "–" : fmt(s.avg_expenditure), "Ø Verbrauch")}
        ${stat(s.avg_steps == null ? "–" : fmt(s.avg_steps), "Ø Schritte")}
        ${stat(s.est_change_kg == null ? "–" : signedKg(s.est_change_kg), "Gewicht geschätzt")}
      </div>
      ${
        s.avg_fiber_g == null
          ? ""
          : `<div class="stat-row">
              ${stat(`${fmt(s.avg_fiber_g)} g`, "Ø Ballaststoffe (DGE: ab 30)")}
              ${stat(s.avg_sugar_g == null ? "–" : `${fmt(s.avg_sugar_g)} g`, "Ø Zucker")}
              ${stat(s.avg_carbs_g == null ? "–" : `${fmt(s.avg_carbs_g)} g`, "Ø Kohlenhydrate")}
            </div>`
      }
      ${budget}
      ${weighed}
      ${hint ? `<p class="hint">${esc(hint)}</p>` : ""}
      <ul class="week-days">${dayRows}</ul>`;

  $("#week-report").innerHTML = renderReport(data);
}

/* Bausteine für Wochen- und Monatsbericht */
const reportList = (items) => `<ul class="report-list">${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>`;
const reportPoints = (items) =>
  `<ul class="report-list">${items.map((i) => `<li><b>${esc(i.title)}:</b> ${esc(i.detail)}</li>`).join("")}</ul>`;
const reportSection = (title, body, show = true) => (show ? `<h3 class="report-h">${title}</h3>${body}` : "");

function reportHead(r, extra = "") {
  const c = r.content;
  const band = c.score >= 8 ? "good" : c.score >= 5 ? "mid" : "low";
  const created = new Date(r.created_at.replace(" ", "T") + "Z").toLocaleString("de-DE", {
    weekday: "short",
    day: "numeric",
    month: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
  return `
      <div class="report-head">
        <div class="score score-${band}" aria-label="Note ${c.score} von 10"><b>${c.score}</b><span>/10</span></div>
        <div>
          <h2>${esc(c.headline)}</h2>
          <p class="muted small">Erstellt ${esc(created)}${r.model_label ? ` · ${esc(r.model_label)}` : ""}${extra}</p>
        </div>
      </div>`;
}

function renderReport(data) {
  if (data.is_future) return "";
  const r = data.report;
  const button = (label, primary) =>
    `<button type="button" class="btn ${primary ? "primary" : "secondary"}" data-action="generate-report">${label}</button>`;

  if (!r) {
    if (!data.can_generate) {
      return `<div class="card"><p class="muted">Noch keine Einträge in dieser Woche – ohne Einträge gibt es keinen Bericht.</p></div>`;
    }
    const text = data.is_current
      ? "Der Wochenbericht entsteht automatisch am Montag. Du kannst dir aber schon jetzt einen Zwischenstand erstellen lassen."
      : "Für diese Woche gibt es noch keinen Bericht.";
    return `<div class="card report-empty"><p>${text}</p><div class="stack">${button("📊 Bericht erstellen", true)}</div>
      <p class="hint">Kostet je nach Modell wenige Cent.</p></div>`;
  }
  if (r.status === "pending") {
    return `<div class="card"><p>Der Bericht wird gerade erstellt …</p>
      <div class="stack"><button type="button" class="btn secondary" data-action="reload-week">Aktualisieren</button></div></div>`;
  }
  if (r.status === "error") {
    return `<div class="card"><div class="note error"><p><b>Der Bericht hat nicht geklappt.</b><br>${esc(r.error)}</p></div>
      <div class="stack">${button("Erneut versuchen", true)}</div></div>`;
  }

  const c = r.content;
  const list = reportList;
  const points = reportPoints;
  const section = reportSection;
  return `
    <article class="card report">
      ${reportHead(r)}
      <p>${esc(c.summary)}</p>
      ${section("👍 Gut gemacht", list(c.positives), c.positives.length)}
      ${section("⬇️ Weniger davon", points(c.reduce), c.reduce.length)}
      ${section("⬆️ Mehr davon", points(c.increase), c.increase.length)}
      ${section("⚖️ Gewicht", `<p>${esc(c.weight_comment)}</p>`, c.weight_comment)}
      ${section("🎯 Für nächste Woche", list(c.tips), c.tips.length)}
      <div class="stack">${button("🔄 Neu erstellen", false)}</div>
      <p class="hint">Einschätzung der KI auf Basis geschätzter Werte – kein Ersatz für eine Ernährungsberatung.</p>
    </article>`;
}

async function generateReport() {
  const busy = $("#week-busy");
  busy.hidden = false;
  $("#week-report").hidden = true;
  busy.scrollIntoView({ behavior: "smooth", block: "center" });
  try {
    const data = await api(`/api/weeks/${state.week}/report`, { method: "POST" });
    if (data.week_start === state.week) renderWeek(data);
    if (data.report && data.report.status === "ok") toast("Wochenbericht erstellt");
  } catch (err) {
    toast(err.message, true);
  } finally {
    busy.hidden = true;
    $("#week-report").hidden = false;
  }
}

/* ================================================================ Monatsbericht */

const MONTH_NAMES = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
  "November", "Dezember"];
const monthKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
const currentMonth = () => monthKey(new Date());
function shiftMonth(month, n) {
  const [y, m] = month.split("-").map(Number);
  return monthKey(new Date(y, m - 1 + n, 1));
}
function monthName(month, short = false) {
  const [y, m] = month.split("-").map(Number);
  const name = MONTH_NAMES[m - 1];
  return short ? name.slice(0, 3) : `${name} ${y}`;
}

async function loadMonth() {
  if (!state.month) state.month = shiftMonth(currentMonth(), -1); // der letzte abgeschlossene Monat
  const requestId = ++state.monthRequest;
  const current = currentMonth();
  $("#month-label").textContent = monthName(state.month);
  $("#next-month").disabled = state.month >= current;
  try {
    const data = await api(`/api/months/${state.month}`);
    if (requestId !== state.monthRequest) return;
    renderMonth(data);
    if (data.report && data.report.status === "ok" && state.me.unread_month === data.month) {
      state.me.unread_month = null;
      renderMe();
    }
  } catch (err) {
    toast(err.message, true);
  }
}

function goToMonth(month) {
  state.month = month;
  showHist("month");
  showView("history");
  loadHistory();
  window.scrollTo({ top: 0 });
}

function renderMonth(data) {
  $("#month-compare").innerHTML = renderMonthCompare(data);
  $("#month-report").innerHTML = renderMonthReport(data);
}

function renderMonthCompare(data) {
  if (data.is_future) return '<p class="muted">Dieser Monat hat noch nicht begonnen.</p>';
  const s = data.stats;
  if (!s.days_logged && !data.compare.some((r) => r.value != null && r.key !== "days_logged")) {
    return '<p class="muted">In diesem Monat ist nichts eingetragen.</p>';
  }
  const value = (r, v) => {
    if (v == null) return "–";
    const number = r.digits ? fmt1(v) : fmt(v);
    return r.unit ? `${number} ${r.unit}` : number;
  };
  const change = (r) => {
    if (r.change == null) return "";
    if (r.direction === "same") return "≈";
    const number = r.digits ? fmt1(Math.abs(r.change)) : fmt(Math.abs(r.change));
    return `${r.change > 0 ? "+" : "−"}${number}`;
  };
  const rows = data.compare
    .map(
      (r) => `
      <tr>
        <th scope="row">${esc(r.label)}</th>
        <td>${value(r, r.value)}</td>
        <td class="muted">${value(r, r.previous)}</td>
        <td class="chg ${r.rating || ""}">${change(r)}</td>
      </tr>`,
    )
    .join("");
  return `
    <table class="compare">
      <thead><tr><th></th><th>${monthName(data.month, true)}</th><th>${monthName(shiftMonth(data.month, -1), true)}</th><th></th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <p class="hint">${data.is_current ? "Der Monat läuft noch – Zahlen bis gestern. " : ""}Durchschnitte an vollständig erfassten Tagen. Körperfett
      und Magermasse: Ø 7 Tage am Monatsende. Grün = günstige Veränderung, orange = ungünstige, ≈ = kaum verändert.</p>`;
}

function renderMonthReport(data) {
  if (data.is_future) return "";
  const r = data.report;
  const button = (label, primary) =>
    `<button type="button" class="btn ${primary ? "primary" : "secondary"}" data-action="generate-month">${label}</button>`;
  if (!r) {
    if (!data.can_generate) return "";
    const text = data.is_current
      ? "Der Monatsbericht entsteht automatisch am 1. des nächsten Monats. Du kannst dir aber schon jetzt einen Zwischenstand erstellen lassen."
      : "Für diesen Monat gibt es noch keinen Bericht.";
    return `<div class="card report-empty"><p>${text}</p><div class="stack">${button("🗓️ Monatsbericht erstellen", true)}</div>
      <p class="hint">Vergleicht Essen und Bewegung mit den Vormonaten und erklärt, was das für die Gesundheit bedeutet.
        Kostet je nach Modell einige Cent.</p></div>`;
  }
  if (r.status === "pending") {
    return `<div class="card"><p>Der Monatsbericht wird gerade erstellt …</p>
      <div class="stack"><button type="button" class="btn secondary" data-action="reload-month">Aktualisieren</button></div></div>`;
  }
  if (r.status === "error") {
    return `<div class="card"><div class="note error"><p><b>Der Monatsbericht hat nicht geklappt.</b><br>${esc(r.error)}</p></div>
      <div class="stack">${button("Erneut versuchen", true)}</div></div>`;
  }
  const c = r.content;
  const before = data.previous_score != null ? ` · Vormonat ${data.previous_score}/10` : "";
  return `
    <article class="card report">
      ${reportHead(r, before)}
      <p>${esc(c.summary)}</p>
      ${reportSection("👍 Gute Entwicklungen", reportPoints(c.improvements), c.improvements.length)}
      ${reportSection("⚠️ Ungünstig", reportPoints(c.concerns), c.concerns.length)}
      ${reportSection("⚖️ Körper", `<p>${esc(c.body_comment)}</p>`, c.body_comment)}
      ${reportSection("🔁 Vorsätze vom letzten Monat", `<p>${esc(c.goals_review)}</p>`, c.goals_review)}
      ${reportSection("🎯 Für nächsten Monat", reportList(c.goals), c.goals.length)}
      <div class="stack">${button("🔄 Neu erstellen", false)}</div>
      <p class="hint">Einschätzung der KI auf Basis geschätzter Werte – kein Ersatz für ärztlichen Rat oder eine
        Ernährungsberatung.</p>
    </article>`;
}

async function generateMonthReport() {
  const busy = $("#month-busy");
  busy.hidden = false;
  $("#month-report").hidden = true;
  busy.scrollIntoView({ behavior: "smooth", block: "center" });
  try {
    const data = await api(`/api/months/${state.month}/report`, { method: "POST" });
    if (data.month === state.month) renderMonth(data);
    if (data.report && data.report.status === "ok") toast("Monatsbericht erstellt");
  } catch (err) {
    toast(err.message, true);
  } finally {
    busy.hidden = true;
    $("#month-report").hidden = false;
  }
}

/* ================================================================ Mitteilungen (Web Push) */

const isIOS = () =>
  /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isStandalone = () =>
  window.navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function b64urlToBytes(text) {
  const base64 = (text + "=".repeat((4 - (text.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
}

async function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) return null;
  try {
    return await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  } catch {
    return null;
  }
}

async function currentSubscription() {
  if (!pushSupported()) return null;
  try {
    const registration = await navigator.serviceWorker.getRegistration("/");
    return registration ? await registration.pushManager.getSubscription() : null;
  } catch {
    return null;
  }
}

async function loadPush() {
  try {
    state.push = await api("/api/push");
    state.pushSub = await currentSubscription();
  } catch {
    state.push = null;
  }
  renderPush();
}

function renderPush() {
  const info = state.push;
  const on = $("#push-on");
  const off = $("#push-off");
  const test = $("#push-test");
  on.hidden = off.hidden = test.hidden = true;
  $("#push-details-row").hidden = true;
  if (!info) {
    $("#push-state").textContent = "Status konnte nicht geladen werden.";
    return;
  }
  $("#push-details").checked = info.details;
  const mine = state.pushSub && info.devices.find((d) => d.endpoint === state.pushSub.endpoint);
  const others = info.devices.filter((d) => d !== mine);
  let text;
  if (!info.available) {
    text = "Auf dem Pi fehlt noch ein Paket für Mitteilungen – bitte das Update einspielen.";
  } else if (!pushSupported()) {
    text =
      isIOS() && !isStandalone()
        ? "Auf dem iPhone gehen Mitteilungen nur, wenn die App vom Home-Bildschirm geöffnet wird: in Safari " +
          "Teilen → „Zum Home-Bildschirm“, dann über das neue Symbol öffnen und hier einschalten."
        : "Dieser Browser kann keine Mitteilungen empfangen.";
  } else if (Notification.permission === "denied") {
    text =
      "Mitteilungen sind für diese App ausgeschaltet. Wieder erlauben: iPhone-Einstellungen → Mitteilungen → " +
      "Kalorien (bzw. in den Website-Einstellungen des Browsers).";
  } else if (mine) {
    text = "✓ Auf diesem Gerät eingeschaltet.";
    if (mine.last_error) text += ` Letzter Versuch ging schief (${mine.last_error}) – am besten aus- und wieder einschalten.`;
    off.hidden = false;
  } else {
    text = "Auf diesem Gerät noch aus.";
    on.hidden = false;
  }
  if (others.length) text += ` Eingeschaltet auf: ${others.map((d) => d.device || "Gerät").join(", ")}.`;
  test.hidden = !info.available || info.devices.length === 0;
  $("#push-details-row").hidden = info.devices.length === 0;
  $("#push-state").textContent = text;
}

async function onPushOn() {
  const info = state.push;
  if (!info || !info.public_key) return;
  const button = $("#push-on");
  button.disabled = true;
  try {
    // Die Erlaubnis-Abfrage muss direkt auf den Tipp folgen (iOS)
    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      toast("Mitteilungen wurden nicht erlaubt.", true);
      renderPush();
      return;
    }
    const registration = (await navigator.serviceWorker.getRegistration("/")) || (await registerServiceWorker());
    if (!registration) throw new Error("Der Hintergrunddienst der App ließ sich nicht starten.");
    await navigator.serviceWorker.ready;
    let sub = await registration.pushManager.getSubscription();
    const key = b64urlToBytes(info.public_key);
    const usedKey = sub && sub.options && sub.options.applicationServerKey;
    if (sub && usedKey && new Uint8Array(usedKey).join() !== key.join()) {
      await sub.unsubscribe(); // mit einem alten Schlüssel des Pi angemeldet
      sub = null;
    }
    if (!sub) sub = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    state.push = await api("/api/push/subscribe", { method: "POST", json: sub.toJSON() });
    state.pushSub = sub;
    renderPush();
    toast("Mitteilungen eingeschaltet – probier „Testmitteilung senden“");
  } catch (err) {
    toast(err.message || "Einschalten hat nicht geklappt.", true);
  } finally {
    button.disabled = false;
  }
}

async function onPushOff() {
  try {
    const sub = state.pushSub || (await currentSubscription());
    if (sub) {
      const endpoint = sub.endpoint;
      await sub.unsubscribe().catch(() => {});
      state.push = await api("/api/push/unsubscribe", { method: "POST", json: { endpoint } });
    }
    state.pushSub = null;
    renderPush();
    toast("Mitteilungen auf diesem Gerät ausgeschaltet");
  } catch (err) {
    toast(err.message, true);
  }
}

async function onPushTest() {
  const button = $("#push-test");
  button.disabled = true;
  try {
    const r = await api("/api/push/test", { method: "POST" });
    if (r.sent) toast(`Testmitteilung an ${r.sent} ${r.sent === 1 ? "Gerät" : "Geräte"} geschickt`);
    else toast(r.errors[0] || "Kein Gerät erreicht – bitte auf dem Handy neu einschalten.", true);
    await loadPush();
  } catch (err) {
    toast(err.message, true);
  } finally {
    button.disabled = false;
  }
}

async function onPushDetails() {
  try {
    state.push = await api("/api/push", { method: "PUT", json: { details: $("#push-details").checked } });
    renderPush();
  } catch (err) {
    toast(err.message, true);
  }
}

/* Aus einer Mitteilung geöffnet: /?woche=JJJJ-MM-TT zeigt den Wochenbericht, /?monat=JJJJ-MM den
   Monatsbericht, /?tag=JJJJ-MM-TT&mahlzeit=ID eine Mahlzeit und /?sicherung=1 die Datensicherung */
function openFromUrl(url) {
  const params = new URL(url, location.href).searchParams;
  const week = params.get("woche");
  const month = params.get("monat");
  const day = params.get("tag");
  if (week && /^\d{4}-\d{2}-\d{2}$/.test(week)) goToWeek(week);
  else if (month && /^\d{4}-\d{2}$/.test(month)) goToMonth(month);
  else if (day && /^\d{4}-\d{2}-\d{2}$/.test(day)) openMealFromUrl(day, Number(params.get("mahlzeit")));
  else if (params.has("sicherung")) {
    openSettings();
    setTimeout(() => $("#backup-block").scrollIntoView({ block: "start" }), 300);
  } else if (params.has("gewicht")) {
    showView("history");
    loadHistory();
    setTimeout(() => $("#weight-target").closest(".card").scrollIntoView({ block: "start", behavior: "smooth" }), 400);
  }
}

async function openMealFromUrl(day, mealId) {
  state.day = day;
  showView("day");
  window.scrollTo({ top: 0 });
  await loadDay();
  const meal = mealId && state.dayData && state.dayData.date === day && state.dayData.meals.find((m) => m.id === mealId);
  if (meal) openMealDialog(meal);
}

function goToWeek(monday) {
  state.week = monday;
  showView("week");
  loadWeek();
  window.scrollTo({ top: 0 });
}

/* ================================================================ Einstellungen */

function renderResetBlock() {
  const people = state.household || [];
  const block = $("#reset-block");
  block.hidden = !(state.me.is_owner && people.length);
  if (block.hidden) return;
  $("#reset-user").innerHTML = people.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
  $("#reset-pw").value = "";
}

/* Vorschlag: gut vorlesbar, ohne leicht verwechselbare Zeichen (0/O, 1/l/I) */
function suggestPassword() {
  const chars = "abcdefghijkmnpqrstuvwxyz23456789";
  const random = crypto.getRandomValues(new Uint32Array(12));
  const text = [...random].map((n) => chars[n % chars.length]).join("");
  return `${text.slice(0, 4)}-${text.slice(4, 8)}-${text.slice(8)}`;
}

async function onResetSubmit(event) {
  event.preventDefault();
  const id = $("#reset-user").value;
  const person = householdPerson(id);
  const password = $("#reset-pw").value;
  if (!person || !confirm(`Passwort für ${person.name} wirklich neu setzen? ${person.name} wird dann überall abgemeldet.`)) return;
  try {
    const result = await api(`/api/users/${id}/password`, { method: "POST", json: { new: password } });
    toast(`Neues Passwort für ${result.name} gesetzt`);
    $("#reset-block").open = false;
    $("#reset-pw").value = "";
  } catch (err) {
    toast(err.message, true);
  }
}

function openSettings() {
  loadPush();
  renderResetBlock();
  $("#settings-user").textContent = `Angemeldet als ${state.me.username}`;
  $("#set-name").value = state.me.display_name;
  $("#set-goal").value = state.me.daily_goal;
  $("#set-protein").value = state.me.protein_goal_g ?? "";
  $("#goal-help").open = false;
  $("#goal-suggest").innerHTML = "";
  $("#body-sex").value = state.me.sex || "";
  $("#body-year").value = state.me.birth_year ?? "";
  $("#body-height").value = state.me.height_cm ?? "";
  $("#body-weight").value = state.me.weight_kg ?? "";
  $("#body-target").value = state.me.target_weight_kg ?? "";
  renderTokenState();
  $("#backup-block").hidden = !state.me.is_owner;
  if (state.me.is_owner) loadBackup();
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
  renderAIHints(await api("/api/ai-hints"));
  renderAICosts(await api("/api/ai-costs"));
}

function renderAIHints(data) {
  $("#dish-plate").value = data.dishes.dish_plate_cm || "";
  $("#dish-bowl").value = data.dishes.dish_bowl_ml || "";
  $("#dish-glass").value = data.dishes.dish_glass_ml || "";
  $("#learned-list").innerHTML = data.learned.map((line) => `<li>${esc(line)}</li>`).join("");
  $("#learned-list").hidden = !data.learned.length;
  $("#learned-empty").hidden = !!data.learned.length;
  $("#learned-forget-row").hidden = !data.learned.length;
}

async function onDishesSubmit(event) {
  event.preventDefault();
  const value = (id) => ($(id).value === "" ? null : Math.round(Number($(id).value)));
  try {
    const data = await api("/api/ai-hints/dishes", {
      method: "PUT",
      json: { dish_plate_cm: value("#dish-plate"), dish_bowl_ml: value("#dish-bowl"), dish_glass_ml: value("#dish-glass") },
    });
    renderAIHints(data);
    toast("Geschirr gespeichert");
  } catch (err) {
    toast(err.message, true);
  }
}

async function onForgetLearned() {
  if (!confirm("Alles vergessen, was die KI aus deinen Korrekturen gelernt hat? Deine Einträge bleiben, wie sie sind.")) return;
  try {
    renderAIHints(await api("/api/ai-hints/learned", { method: "DELETE" }));
    toast("Vergessen");
  } catch (err) {
    toast(err.message, true);
  }
}

/* Ungefähre KI-Kosten (Listenpreis) für diesen und den letzten Monat */
function renderAICosts(data) {
  const box = $("#ai-costs");
  const monthName = (key) => parseDay(`${key}-01`).toLocaleDateString("de-DE", { month: "long" });
  const line = (m) => {
    const parts = [];
    if (m.meals) parts.push(`${fmt(m.meals)} ${m.meals === 1 ? "Schätzung" : "Schätzungen"}`);
    if (m.reports) parts.push(`${fmt(m.reports)} ${m.reports === 1 ? "Wochenbericht" : "Wochenberichte"}`);
    if (m.months) parts.push(`${fmt(m.months)} ${m.months === 1 ? "Monatsbericht" : "Monatsberichte"}`);
    if (m.lookups) parts.push(`${fmt(m.lookups)} ${m.lookups === 1 ? "Zutaten-Abfrage" : "Zutaten-Abfragen"}`);
    const mine = m.mine_usd < m.cost_usd ? ` · davon deine ${usd(m.mine_usd)}` : "";
    return `
      <li>
        <span>${esc(monthName(m.month))}</span>
        <strong>${usd(m.cost_usd)}</strong>
        <small>${parts.join(", ") || "keine Anfragen"}${mine}</small>
      </li>`;
  };
  const months = [data.this_month];
  if (data.last_month.meals || data.last_month.reports) months.push(data.last_month);
  const count = data.this_month.meals + data.this_month.reports;
  const average = count ? data.this_month.cost_usd / count : null;
  let note = data.since
    ? `Gezählt seit ${parseDay(data.since.slice(0, 10)).toLocaleDateString("de-DE")}.`
    : "Noch keine KI-Anfragen gezählt – ab jetzt wird mitgeschrieben.";
  if (average) note += ` Im Schnitt ${cents(average)} pro Anfrage.`;
  box.innerHTML = `
    <p class="ai-costs-title">🧾 KI-Kosten (ungefähr)</p>
    <ul>${months.map(line).join("")}</ul>
    <p class="hint">${note} Berechnet mit dem Listenpreis des Modells in US-Dollar; die genaue Abrechnung
      steht unter platform.claude.com.</p>`;
  box.hidden = false;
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
      json: {
        display_name: $("#set-name").value.trim(),
        daily_goal: Number($("#set-goal").value),
        protein_goal_g: $("#set-protein").value === "" ? null : Number($("#set-protein").value),
      },
    });
    renderMe();
    toast("Gespeichert");
    $("#dlg-settings").close();
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
}

/* Ziele ausrechnen: Kalorienziel aus dem Verbrauch, Eiweißziel aus dem Gewicht */
const decimal = (n) => n.toLocaleString("de-DE", { maximumFractionDigits: 2 });

function paceLabel(pace) {
  if (pace === 0) return "Gewicht halten";
  return pace < 0 ? `Abnehmen: ${decimal(Math.abs(pace))} kg/Woche` : `Zunehmen: ${decimal(pace)} kg/Woche`;
}

async function loadGoalSuggestion() {
  const el = $("#goal-suggest");
  el.innerHTML = '<p class="hint">Wird berechnet …</p>';
  try {
    state.goalSuggestion = await api("/api/goal-suggestion");
    renderGoalSuggestion();
  } catch (err) {
    el.innerHTML = `<p class="hint">${esc(err.message)}</p>`;
  }
}

function renderGoalSuggestion() {
  const s = state.goalSuggestion;
  const el = $("#goal-suggest");
  if (!s) return;
  if (s.profile_missing) {
    el.innerHTML = `<p class="hint">Trag weiter unten bei <b>Körperdaten</b> Geschlecht, Geburtsjahr, Größe und
      Gewicht ein – dann rechnet die App aus, wie viel du essen kannst.</p>`;
    return;
  }
  const goal = state.me.daily_goal;
  const proteinGoal = state.me.protein_goal_g;
  const activity =
    s.active_source === "health"
      ? `Aktivität Ø ${fmt(s.active_kcal)} kcal (Health, ${s.active_days} von ${s.days} Tagen)`
      : `Aktivität geschätzt ${fmt(s.active_kcal)} kcal (zu wenig Health-Daten)`;
  const pace = s.current_pace;
  const current =
    Math.abs(pace) < 0.05
      ? `Mit deinem jetzigen Ziel von ${fmt(goal)} kcal hältst du etwa dein Gewicht.`
      : `Mit deinem jetzigen Ziel von ${fmt(goal)} kcal: etwa ${signedKg(pace)} pro Woche.`;
  const row = (label, value, unit, attr, isCurrent, note = "") => `
    <li>
      <span>${label}${note}</span>
      <b>${fmt(value)} ${unit}</b>
      ${
        isCurrent
          ? '<span class="current">aktuell</span>'
          : `<button type="button" class="btn secondary small" ${attr}="${value}">Übernehmen</button>`
      }
    </li>`;
  const limited = s.options.some((o) => o.limited);
  el.innerHTML = `
    <p class="hint">Dein Verbrauch: Grundumsatz ${fmt(s.resting_kcal)} + ${activity} + Verdauung –
      zum Halten etwa <b>${fmt(s.maintenance_kcal)} kcal</b> am Tag. ${esc(current)}</p>
    <ul class="goal-options">
      ${s.options
        .map((o) =>
          row(
            paceLabel(o.pace),
            o.kcal,
            "kcal",
            "data-goal",
            o.kcal === goal,
            o.limited ? '<small class="muted"> · Untergrenze</small>' : "",
          ),
        )
        .join("")}
    </ul>
    ${
      limited
        ? `<p class="hint">Weniger als ${fmt(s.floor_kcal)} kcal am Tag nur mit ärztlicher Begleitung – dafür
            lieber etwas langsamer abnehmen oder mehr bewegen.</p>`
        : ""
    }
    <p class="hint"><b>Eiweiß</b> (bei ${fmt1(s.weight_kg)} kg): Die DGE empfiehlt mindestens 0,8 g pro kg.
      Beim Abnehmen und mit Sport helfen 1,2–1,6 g pro kg, Muskeln zu erhalten.</p>
    <ul class="goal-options">
      ${s.protein
        .map((p) => row(`${decimal(p.per_kg)} g pro kg`, p.g, "g", "data-protein", p.g === proteinGoal))
        .join("")}
    </ul>
    <p class="hint">Das sind Schätzungen nach Formel. Nach 2–3 Wochen mit der Waage vergleichen und
      das Ziel bei Bedarf um 100–200 kcal anpassen.</p>`;
}

async function onGoalSuggestClick(event) {
  const button = event.target.closest("button[data-goal], button[data-protein]");
  if (!button) return;
  const payload = button.dataset.goal
    ? { daily_goal: Number(button.dataset.goal) }
    : { protein_goal_g: Number(button.dataset.protein) };
  button.disabled = true;
  try {
    state.me = await api("/api/me", { method: "PUT", json: payload });
    $("#set-goal").value = state.me.daily_goal;
    $("#set-protein").value = state.me.protein_goal_g ?? "";
    // Neu laden: „Mit deinem jetzigen Ziel …“ hängt am gerade gesetzten Ziel
    state.goalSuggestion = await api("/api/goal-suggestion");
    renderGoalSuggestion();
    toast(
      button.dataset.goal
        ? `Kalorienziel: ${fmt(state.me.daily_goal)} kcal`
        : `Eiweißziel: ${fmt(state.me.protein_goal_g)} g`,
    );
    refresh();
  } catch (err) {
    button.disabled = false;
    toast(err.message, true);
  }
}

async function onBodySubmit(event) {
  event.preventDefault();
  const read = (id) => {
    const value = $(id).value.trim().replace(",", ".");
    return value === "" ? null : Number(value);
  };
  const weight = read("#body-weight");
  const target = read("#body-target");
  const payload = {
    sex: $("#body-sex").value || null,
    birth_year: read("#body-year"),
    height_cm: read("#body-height"),
    target_weight_kg: target == null ? null : Math.round(target * 10) / 10,
  };
  if (weight != null) payload.weight_kg = Math.round(weight * 10) / 10;
  try {
    state.me = await api("/api/me", { method: "PUT", json: payload });
    toast("Körperdaten gespeichert");
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
}

function renderTokenState() {
  const has = state.me.has_health_token;
  $("#token-state").textContent = has
    ? "Ein Schlüssel ist eingerichtet. Ein neuer ersetzt ihn – der Kurzbefehl braucht dann den neuen."
    : "Noch kein Schlüssel eingerichtet.";
  $("#token-new").textContent = has ? "Neuen Schlüssel erstellen" : "Schlüssel erstellen";
  $("#token-box").hidden = true;
}

async function onNewToken() {
  if (state.me.has_health_token && !confirm("Neuen Schlüssel erstellen? Der bisherige funktioniert dann nicht mehr.")) return;
  try {
    const { token } = await api("/api/me/health-token", { method: "POST" });
    state.me.has_health_token = true;
    renderTokenState();
    $("#token-value").textContent = `Bearer ${token}`;
    $("#token-url").textContent = `${location.origin}/api/health/import`;
    $("#token-widget-url").textContent = `${location.origin}/api/widget`;
    $("#token-box").hidden = false;
  } catch (err) {
    toast(err.message, true);
  }
}

async function copyText(el) {
  const text = el.textContent;
  try {
    await navigator.clipboard.writeText(text);
    toast("Kopiert");
  } catch {
    // Ohne HTTPS gibt es keine Zwischenablage – dann wenigstens markieren
    const range = document.createRange();
    range.selectNodeContents(el);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    toast("Markiert – jetzt über „Kopieren“ kopieren");
  }
}

async function loadBackup() {
  $("#backup-state").textContent = "…";
  try {
    renderBackup(await api("/api/backup"));
  } catch (err) {
    $("#backup-state").textContent = err.message;
  }
}

function renderBackup(status) {
  let text;
  if (status.last_at) {
    const label = dayLabel(status.last_at.slice(0, 10));
    const when = ["Heute", "Gestern"].includes(label) ? label.toLowerCase() : `am ${label}`;
    text = `Letzte Sicherung ${when} um ${status.last_at.slice(11, 16)} Uhr · ${status.count} von ${status.keep} Ständen.`;
  } else {
    text = "Noch keine Sicherung vorhanden.";
  }
  text += status.enabled
    ? ` Gesichert wird jede Nacht ab 3 Uhr nach ${status.folder}.`
    : " Die automatische Sicherung ist ausgeschaltet.";
  const el = $("#backup-state");
  el.textContent = text;
  if (status.error) {
    el.innerHTML = `${esc(text)}<br><b class="warn-text">⚠️ ${esc(status.error)}</b>`;
  }
  $("#backup-warn").hidden = status.custom_folder;
}

async function onBackupNow() {
  const button = $("#backup-now");
  button.disabled = true;
  try {
    renderBackup(await api("/api/backup", { method: "POST" }));
    toast("Gesichert");
  } catch (err) {
    toast(err.message, true);
    loadBackup();
  } finally {
    button.disabled = false;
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
  $("#week-dot").hidden = !state.me.unread_report;
  $("#history-dot").hidden = !state.me.unread_month;
  $("#month-dot").hidden = !state.me.unread_month;
}

/* ================================================================ Navigation */

function showView(view) {
  state.view = view;
  $("#view-day").hidden = view !== "day";
  $("#view-week").hidden = view !== "week";
  $("#view-history").hidden = view !== "history";
  $("#fab").hidden = view === "week";
  $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === view)));
}

function refresh() {
  if (state.view === "day") loadDay();
  else if (state.view === "week") loadWeek();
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
  $("#to-today").addEventListener("click", () => goToDay(todayStr()));
  $("#day-input").addEventListener("change", (event) => {
    if (event.target.value) goToDay(event.target.value);
  });
  $("#day-input").addEventListener("click", (event) => {
    try {
      event.target.showPicker(); // Desktop-Browser öffnen den Kalender sonst nur über das kleine Symbol
    } catch {
      /* ältere Browser: Standardverhalten */
    }
  });

  $("#prev-month").addEventListener("click", () => goToMonth(shiftMonth(state.month, -1)));
  $("#next-month").addEventListener("click", () => goToMonth(shiftMonth(state.month, 1)));
  $("#month-label").addEventListener("click", () => goToMonth(shiftMonth(currentMonth(), -1)));
  $("#month-report").addEventListener("click", (event) => {
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action === "generate-month") generateMonthReport();
    if (action === "reload-month") loadMonth();
  });
  $("#prev-week").addEventListener("click", () => goToWeek(shiftDay(state.week, -7)));
  $("#next-week").addEventListener("click", () => goToWeek(shiftDay(state.week, 7)));
  $("#week-label").addEventListener("click", () => goToWeek(weekStartStr(todayStr())));
  $("#week-report").addEventListener("click", (event) => {
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action === "generate-report") generateReport();
    if (action === "reload-week") loadWeek();
  });
  $("#week-stats").addEventListener("click", (event) => {
    const item = event.target.closest("[data-day]");
    if (item) goToDay(item.dataset.day);
  });

  $("#activity").addEventListener("click", (event) => {
    if (event.target.closest('[data-action="edit-health"]')) openHealthDialog();
  });
  $("#form-health").addEventListener("submit", onHealthSubmit);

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

  $("#weight-target").addEventListener("click", (event) => {
    if (event.target.closest('[data-action="target"]')) openTargetSetting();
  });
  $(".hist-seg").addEventListener("click", (event) => {
    const button = event.target.closest("[data-hist]");
    if (button) showHist(button.dataset.hist);
  });
  $("#chart").addEventListener("click", (event) => {
    const hit = event.target.closest("[data-day]");
    if (hit) goToDay(hit.dataset.day);
  });

  $("#fab").addEventListener("click", openAddDialog);
  $("#add-photo").addEventListener("change", onPhotoChosen);
  $("#add-quick-list").addEventListener("click", onQuickClick);
  $("#quick-search").addEventListener("input", onQuickSearch);
  bindQuickLongPress();
  bindItemLongPress();
  $("#qp-ok").addEventListener("click", onQuickPortionOk);
  $("#qp-cancel").addEventListener("click", hideQuickPortion);
  $("#form-reset").addEventListener("submit", onResetSubmit);
  $("#reset-suggest").addEventListener("click", () => ($("#reset-pw").value = suggestPassword()));
  $("#add-time").addEventListener("input", () => (state.addTouched = true));
  $$('input[name="meal_type"]').forEach((r) => r.addEventListener("change", () => (state.addTouched = true)));
  $("#backup-now").addEventListener("click", onBackupNow);
  $("#goal-help").addEventListener("toggle", () => {
    if ($("#goal-help").open) loadGoalSuggestion();
  });
  $("#goal-suggest").addEventListener("click", onGoalSuggestClick);
  $("#form-add").addEventListener("submit", onAddSubmit);
  $("#barcode-open").addEventListener("click", () => openBarcodeDialog("meal"));
  $("#add-recipe-list").addEventListener("click", onRecipeChipClick);
  $("#add-pick .seg").addEventListener("click", (event) => {
    const button = event.target.closest("[data-pick]");
    if (button) showPick(button.dataset.pick);
  });
  let pick = "recent";
  try {
    pick = localStorage.getItem("kalorien.pick") || "recent";
  } catch {
    /* privater Modus */
  }
  showPick(pick);
  $("#recipe-amounts").addEventListener("input", onRecipeAmountInput);
  $("#recipe-amounts").addEventListener("click", onRecipeStep);
  $("#recipe-reset").addEventListener("click", onRecipeReset);
  $("#recipe-edit").addEventListener("click", () => openRecipeEditor(state.recipe, { then: "entry" }));
  $("#form-recipe").addEventListener("submit", onRecipeSubmit);
  $("#redit-list").addEventListener("click", onReditListClick);
  $("#redit-list").addEventListener("input", onReditInput);
  $("#redit-lookup").addEventListener("click", onReditLookup);
  $("#redit-barcode").addEventListener("click", () => openBarcodeDialog("ingredient"));
  $("#redit-manual").addEventListener("click", onReditManual);
  $("#redit-delete").addEventListener("click", onReditDelete);
  $("#form-recipe-edit").addEventListener("submit", onReditSave);
  $("#add-share-user").addEventListener("change", updateShare);
  $("#barcode-photo").addEventListener("change", onBarcodePhoto);
  $("#label-photo").addEventListener("change", onLabelPhoto);
  $("#barcode-search").addEventListener("click", onBarcodeSearch);
  $("#barcode-code").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      onBarcodeSearch();
    }
  });
  $("#product-amount").addEventListener("input", updateProductSum);
  $("#product-share-user").addEventListener("change", updateProductSum);
  $("#product-share-amount").addEventListener("input", () => {
    state.shareAmountTouched = true;
    updateProductSum();
  });
  $("#product-presets").addEventListener("click", onPresetClick);
  $("#barcode-again").addEventListener("click", onBarcodeAgain);
  $("#form-barcode").addEventListener("submit", onBarcodeSubmit);

  $("#meal-detail").addEventListener("submit", onMealDetailSubmit);
  $("#meal-detail").addEventListener("click", onMealDetailClick);

  $("#btn-settings").addEventListener("click", openSettings);
  $("#form-settings").addEventListener("submit", onSettingsSubmit);
  $("#form-password").addEventListener("submit", onPasswordSubmit);
  $("#form-ai").addEventListener("submit", onAISubmit);
  $("#form-body").addEventListener("submit", onBodySubmit);
  $("#token-new").addEventListener("click", onNewToken);
  $("#token-copy").addEventListener("click", () => copyText($("#token-value")));
  $("#token-url-copy").addEventListener("click", () => copyText($("#token-url")));
  $("#token-widget-copy").addEventListener("click", () => copyText($("#token-widget-url")));
  $("#form-dishes").addEventListener("submit", onDishesSubmit);
  $("#learned-forget").addEventListener("click", onForgetLearned);
  $("#ai-model").addEventListener("change", updateModelHint);
  $("#btn-logout").addEventListener("click", logout);
  $("#push-on").addEventListener("click", onPushOn);
  $("#push-off").addEventListener("click", onPushOff);
  $("#push-test").addEventListener("click", onPushTest);
  $("#push-details").addEventListener("change", onPushDetails);
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (event) => {
      if (event.data && event.data.type === "open") openFromUrl(event.data.url);
    });
  }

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
  loadHousehold();
  registerServiceWorker();
  const params = new URLSearchParams(location.search);
  if (["woche", "monat", "tag", "sicherung", "gewicht"].some((p) => params.has(p))) {
    openFromUrl(location.href);
    history.replaceState(null, "", "/");
  } else if (state.me.unread_month) {
    toast("🗓️ Dein Monatsbericht ist da – siehe „Verlauf“ → Monatsbericht");
  } else if (state.me.unread_report) {
    toast("📊 Dein Wochenbericht ist da – siehe „Woche“");
  }
}

init();
