/* Interface de supervision.
 *
 * Principe : la page ne calcule rien d'important. Toutes les 5 secondes elle demande
 * des données à l'API (fetch), puis redessine. La détection d'anomalies reste côté
 * serveur : ici on ne fait qu'afficher et permettre l'acquittement.
 *
 * Sécurité : tout texte venant de l'API est inséré avec textContent (jamais innerHTML),
 * pour qu'une donnée malveillante ne puisse pas injecter de code dans la page.
 */
"use strict";

const REFRESH_MS = 5000;
const OPERATOR = "operateur-web";

const state = {
  device: null,        // device_id sélectionné
  hours: 1,            // période des graphiques
  tab: "open",         // onglet alertes : open | all
  timer: null,
  charts: {},
};

// ---------- utilitaires ----------
const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
}

async function api(path, options) {
  const r = await fetch(path, options);
  if (!r.ok) throw new Error(`${path} → HTTP ${r.status}`);
  return r.json();
}

const fmtTime = (iso) => new Date(iso).toLocaleTimeString("fr-FR");
const fmtDateTime = (iso) =>
  new Date(iso).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });

function ago(iso) {
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return `il y a ${s} s`;
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`;
  if (s < 86400) return `il y a ${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return `il y a ${Math.floor(s / 86400)} j`;
}

const TYPE_LABEL = {
  threshold: "Seuil dépassé",
  sensor_fault: "Capteur défaillant",
  intrusion: "Intrusion",
  unknown_badge: "Badge inconnu",
  ml_drift: "Comportement anormal (IA)",
  device_offline: "Équipement hors ligne",
};
const SENSOR_LABEL = {
  temperature_c: "température", humidity_pct: "humidité de l'air",
  soil_raw: "humidité du sol", motion: "mouvement", rfid: "lecteur de badge",
};
const STATUS_LABEL = { ok: "OK", timeout: "pas de réponse", out_of_range: "valeur aberrante", error: "erreur" };

// ---------- en-tête : état du service ----------
function setPill(id, ok) {
  const p = $(id);
  p.classList.toggle("ok", ok === true);
  p.classList.toggle("bad", ok === false);
}

function renderHealth(h) {
  setPill("pill-api", h ? true : false);
  setPill("pill-mqtt", h ? !!h.mqtt_connected : false);
  setPill("pill-db", h ? !!h.database : false);
  const b = $("banner");
  if (!h) {
    b.textContent = "L'API ne répond pas. Vérifie que le conteneur « api » tourne : docker compose ps";
    b.hidden = false;
  } else if (!h.mqtt_connected) {
    b.textContent = "Le backend n'est pas connecté au broker MQTT : aucune nouvelle donnée n'est enregistrée.";
    b.hidden = false;
  } else {
    b.hidden = true;
  }
}

// ---------- équipements ----------
function renderDevices(devices) {
  const box = $("devices");
  box.replaceChildren();
  if (!devices.length) {
    box.append(el("div", "empty", "Aucun équipement enregistré."));
    return;
  }
  if (!state.device || !devices.some((d) => d.device_id === state.device)) state.device = devices[0].device_id;
  for (const d of devices) {
    const b = el("button", "dev" + (d.device_id === state.device ? " sel" : ""));
    b.type = "button";
    const row = el("div", "row");
    row.append(el("span", "name", d.label || d.device_id), el("span", "tag " + (d.status === "online" ? "ok" : "bad"), d.status === "online" ? "en ligne" : "hors ligne"));
    b.append(row, el("div", "meta", d.device_id));
    b.append(el("div", "meta", d.last_seen_at ? `Dernier signe de vie : ${ago(d.last_seen_at)}` : "Jamais vu"));
    b.addEventListener("click", () => { state.device = d.device_id; refresh(); });
    box.append(b);
  }
}

// ---------- dernière mesure ----------
function tile(label, value, unit, status) {
  const t = el("div", "tile");
  t.append(el("div", "lbl", label));
  const v = el("div", "val");
  v.append(document.createTextNode(value));
  if (unit) v.append(el("small", null, " " + unit));
  t.append(v);
  const ok = status === undefined || status === "ok";
  t.append(el("span", "tag " + (ok ? "ok" : "bad"), ok ? "capteur OK" : (STATUS_LABEL[status] || status)));
  return t;
}

function renderLatest(row) {
  const box = $("tiles");
  box.replaceChildren();
  if (!row) {
    $("now-age").textContent = "";
    box.append(el("div", "empty", "Aucune mesure reçue pour l'instant. Vérifie que la carte est allumée et connectée."));
    return;
  }
  $("now-age").textContent = `— reçue ${ago(row.recorded_at)} (trame n° ${row.seq})`;
  const s = row.sensors, st = row.sensor_status || {};
  const num = (v, d = 0) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));
  box.append(
    tile("Température", num(s.temperature_c, 1), "°C", st.dht11),
    tile("Humidité de l'air", num(s.humidity_pct, 0), "%", st.dht11),
    tile("Humidité du sol", num(s.soil_raw), "brut", st.soil),
    tile("Mouvement", s.motion === null || s.motion === undefined ? "—" : (s.motion ? "Oui" : "Non"), "", st.pir),
  );
  const info = el("div", "tile");
  info.append(el("div", "lbl", "Carte"));
  info.append(el("div", "d small", `Wi-Fi ${num(row.rssi_dbm)} dBm`));
  info.append(el("div", "d small", `Mémoire libre ${row.free_heap != null ? Math.round(row.free_heap / 1024) + " Ko" : "—"}`));
  info.append(el("div", "d small", `Démarrée depuis ${row.uptime_s != null ? formatUptime(row.uptime_s) : "—"}`));
  box.append(info);
}

function formatUptime(s) {
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return `${Math.floor(s / 86400)} j ${Math.floor((s % 86400) / 3600)} h`;
}

// ---------- graphiques ----------
function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function fmtTick(ms) {
  const d = new Date(ms);
  const hm = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return state.hours >= 24 ? d.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" }) + " " + hm : hm;
}

/* Pas des graduations de l'axe du temps : une valeur "ronde" (5 min, 1 h...) pour que
 * les repères tombent sur des heures lisibles (22:00, 22:30) et pas sur 22:17. */
function tickStep() {
  const steps = [1, 5, 10, 15, 30, 60, 120, 360, 720, 1440, 2880].map((m) => m * 60000);
  const span = state.hours * 3600000;
  return steps.find((st) => span / st <= 7) || steps[steps.length - 1];
}

function makeChart(id, datasets, scales, type = "line") {
  return new Chart($(id), {
    type,
    data: { datasets },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
      interaction: { mode: "nearest", axis: "x", intersect: false },
      plugins: {
        legend: { display: datasets.length > 1, labels: { color: css("--muted"), boxWidth: 12 } },
        tooltip: { callbacks: { title: (items) => fmtDateTime(items[0].parsed.x) } },
      },
      scales: Object.assign({
        x: { type: "linear", ticks: { color: css("--muted"), callback: fmtTick }, grid: { color: css("--grid") } },
      }, scales),
    },
  });
}

function ensureCharts() {
  if (state.charts.th) return;
  const axis = (pos, color, title, grid) => ({
    position: pos, title: { display: true, text: title, color }, ticks: { color }, grid: { color: css("--grid"), drawOnChartArea: grid },
  });
  state.charts.th = makeChart("c-th", [
    { label: "Température (°C)", data: [], borderColor: css("--c1"), backgroundColor: css("--c1"), yAxisID: "y", pointRadius: 0, borderWidth: 2 },
    { label: "Humidité de l'air (%)", data: [], borderColor: css("--c2"), backgroundColor: css("--c2"), yAxisID: "y1", pointRadius: 0, borderWidth: 2 },
  ], { y: axis("left", css("--c1"), "°C", true), y1: axis("right", css("--c2"), "%", false) });
  state.charts.soil = makeChart("c-soil", [
    { label: "Sol (brut)", data: [], borderColor: css("--c3"), backgroundColor: css("--c3"), pointRadius: 0, borderWidth: 2 },
  ], { y: axis("left", css("--muted"), "ADC", true) });
  state.charts.motion = makeChart("c-motion", [
    { label: "Mouvement", data: [], borderColor: css("--c4"), backgroundColor: css("--c4"), borderWidth: 0 },
  ], { y: { min: 0, max: 1, ticks: { stepSize: 1, color: css("--muted"), callback: (v) => (v ? "oui" : "non") }, grid: { color: css("--grid") } } }, "bar");
}

/* Transforme les tranches de l'API en points {x, y}. Si deux tranches successives sont
 * séparées de plus de 3 largeurs de tranche, on insère un trou (y = null) : une coupure
 * (carte hors ligne) apparaît alors comme un vide, pas comme une ligne qui la masque. */
function toPoints(series, key) {
  const out = [];
  let prev = null;
  const gap = series.bucket_s * 1000 * 3;
  for (const p of series.points) {
    const x = new Date(p.t).getTime();
    if (prev !== null && x - prev > gap) out.push({ x: prev + series.bucket_s * 1000, y: null });
    out.push({ x, y: p[key] });
    prev = x;
  }
  return out;
}

function renderSeries(series) {
  ensureCharts();
  const c = state.charts;
  const now = Date.now();
  const xmin = now - state.hours * 3600 * 1000;
  c.th.data.datasets[0].data = toPoints(series, "temperature_c");
  c.th.data.datasets[1].data = toPoints(series, "humidity_pct");
  c.soil.data.datasets[0].data = toPoints(series, "soil_raw");
  c.motion.data.datasets[0].data = series.points.map((p) => ({ x: new Date(p.t).getTime(), y: p.motion ? 1 : 0 }));
  for (const ch of Object.values(c)) {
    ch.options.scales.x.min = xmin;
    ch.options.scales.x.max = now;
    ch.options.scales.x.ticks.stepSize = tickStep();
    ch.update();
  }
  const n = series.points.reduce((a, p) => a + Number(p.n), 0);
  $("series-info").textContent = n
    ? `${n} mesures sur la période, regroupées par tranches de ${formatBucket(series.bucket_s)} (moyenne de chaque tranche).`
    : "Aucune mesure sur cette période.";
}

function formatBucket(s) {
  return s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
}

// ---------- alertes ----------
function renderAlerts(list, openCount) {
  $("n-open").textContent = openCount;
  const box = $("alerts");
  box.replaceChildren();
  const shown = state.tab === "open" ? list.filter((a) => !a.acknowledged) : list;
  if (!shown.length) {
    box.append(el("div", "empty", state.tab === "open" ? "Aucune alerte à traiter." : "Aucune alerte enregistrée."));
    return;
  }
  for (const a of shown) {
    const it = el("div", `item ${a.severity}` + (a.acknowledged ? " done" : ""));
    const left = el("div", "grow");
    left.append(el("div", "t", TYPE_LABEL[a.anomaly_type] || a.anomaly_type));
    const parts = [`${fmtDateTime(a.detected_at)} · ${a.device_id}`];
    if (a.description) parts.push(a.description);
    if (Array.isArray(a.root_sensors) && a.root_sensors.length)
      parts.push("Capteurs concernés : " + a.root_sensors.map((s) => SENSOR_LABEL[s] || s).join(", "));
    if (a.acknowledged) parts.push(`Acquittée ${fmtDateTime(a.acknowledged_at)} par ${a.acknowledged_by}`);
    left.append(el("div", "d", parts.join(" — ")));
    it.append(left, el("span", "tag " + a.severity, a.severity === "critical" ? "critique" : "avertissement"));
    // Le problème a disparu tout seul (valeur redevenue normale), mais l'alerte reste à acquitter.
    if (a.resolved_at && !a.acknowledged) it.append(el("span", "tag ok", "terminée"));
    if (!a.acknowledged) {
      const b = el("button", "btn", "Acquitter");
      b.type = "button";
      b.addEventListener("click", () => acknowledge(a.id, b));
      it.append(b);
    }
    box.append(it);
  }
}

async function acknowledge(id, button) {
  button.disabled = true;
  try {
    await api(`/api/anomalies/${id}/acknowledge`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ acknowledged_by: OPERATOR }),
    });
  } catch (e) {
    console.warn(e); // 404 : déjà acquittée ailleurs, la liste se mettra à jour
  }
  refresh();
}

// ---------- événements ----------
const EVENT_LABEL = { rfid_scan: "Badge présenté", device_online: "Équipement connecté", device_offline: "Équipement déconnecté", boot: "Démarrage" };

function renderEvents(list) {
  const box = $("events");
  box.replaceChildren();
  if (!list.length) { box.append(el("div", "empty", "Aucun événement.")); return; }
  for (const e of list.slice(0, 20)) {
    const it = el("div", "item");
    const left = el("div", "grow");
    left.append(el("div", "t", EVENT_LABEL[e.event_type] || e.event_type));
    left.append(el("div", "d", `${fmtDateTime(e.device_ts || e.recorded_at)} · ${e.device_id}` + (e.badge_uid ? ` · badge ${e.badge_uid}` : "")));
    it.append(left);
    if (e.event_type === "rfid_scan") it.append(el("span", "tag " + (e.authorized ? "ok" : "warning"), e.authorized ? "autorisé" : "inconnu"));
    box.append(it);
  }
}

// ---------- boucle de rafraîchissement ----------
let busy = false;
async function refresh() {
  if (busy) return;
  busy = true;
  try {
    let health = null;
    try { health = await api("/health"); } catch (_) { /* API injoignable */ }
    renderHealth(health);
    if (!health) return;

    const devices = await api("/api/devices");
    renderDevices(devices);
    const dev = state.device;
    const q = dev ? `device_id=${encodeURIComponent(dev)}` : "";
    const [latest, series, anomalies, events] = await Promise.all([
      dev ? api(`/api/telemetry?${q}&limit=1`) : [],
      dev ? api(`/api/telemetry/series?${q}&hours=${state.hours}`) : { bucket_s: 5, points: [] },
      api("/api/anomalies?limit=100"),
      api(`/api/events?${q}&limit=20`),
    ]);
    renderLatest(latest[0]);
    renderSeries(series);
    renderAlerts(anomalies, anomalies.filter((a) => !a.acknowledged).length);
    renderEvents(events);
    $("updated").textContent = "Mis à jour à " + new Date().toLocaleTimeString("fr-FR");
  } catch (e) {
    console.error(e);
    renderHealth(null);
  } finally {
    busy = false;
  }
}

function start() {
  clearInterval(state.timer);
  state.timer = setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
}

$("ranges").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  state.hours = parseFloat(b.dataset.h);
  for (const x of $("ranges").children) x.classList.toggle("on", x === b);
  refresh();
});
$("alert-tabs").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  state.tab = b.dataset.tab;
  for (const x of $("alert-tabs").children) x.classList.toggle("on", x === b);
  refresh();
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

refresh();
start();
