"use strict";

const $ = (id) => document.getElementById(id);
const COLORS = { member: "#2f5bd3", representative: "#c2187a", area: "#20312b", drawing: "#e07b00" };

const map = L.map("map").setView([41.155, -8.62], 13);
// Esri accepts tile requests without a Referer; OpenStreetMap and CARTO block them, and the
// participant page is opened as a local file, which sends none.
// A light grey base keeps the coloured routes readable; street names go on top of everything.
const ESRI_GREY = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_";
L.tileLayer(`${ESRI_GREY}Base/MapServer/tile/{z}/{y}/{x}`, {
  maxZoom: 19,
  maxNativeZoom: 16,
  attribution: "Tiles &copy; Esri",
}).addTo(map);
map.createPane("labels").style.zIndex = 650;
map.getPane("labels").style.pointerEvents = "none";
L.tileLayer(`${ESRI_GREY}Reference/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 19, maxNativeZoom: 16, pane: "labels" }).addTo(map);
const areaLayer = L.layerGroup().addTo(map);
const previewLayer = L.layerGroup().addTo(map);

const areas = { A: null, B: null }; // [min longitude, min latitude, max longitude, max latitude]
const searches = [];
let searchNumber = 0;
let previewed = null; // task id on the map

// ---------- Areas ----------

let drawing = null; // { name, start, rectangle }

function startDrawing(name) {
  // A cluster preview hides the drawn areas, so close it to show the areas being edited.
  if (previewed) {
    clearPreview();
    renderSearches();
  }
  drawing = { name, start: null, rectangle: null };
  map.dragging.disable();
  map.getContainer().style.cursor = "crosshair";
  $("draw-a").classList.toggle("active", name === "A");
  $("draw-b").classList.toggle("active", name === "B");
}

function stopDrawing() {
  drawing = null;
  map.dragging.enable();
  map.getContainer().style.cursor = "";
  $("draw-a").classList.remove("active");
  $("draw-b").classList.remove("active");
}

$("draw-a").addEventListener("click", () => startDrawing("A"));
$("draw-b").addEventListener("click", () => startDrawing("B"));

map.on("mousedown", (event) => {
  if (!drawing) return;
  drawing.start = event.latlng;
  drawing.rectangle = L.rectangle([event.latlng, event.latlng], { color: COLORS.drawing, weight: 2 }).addTo(map);
});
map.on("mousemove", (event) => {
  if (drawing?.start) drawing.rectangle.setBounds([drawing.start, event.latlng]);
});
map.on("mouseup", (event) => {
  if (!drawing?.start) return;
  const bounds = L.latLngBounds(drawing.start, event.latlng);
  drawing.rectangle.remove();
  if (bounds.getNorth() !== bounds.getSouth() && bounds.getEast() !== bounds.getWest()) {
    areas[drawing.name] = [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()].map(
      (value) => Number(value.toFixed(6)),
    );
  }
  stopDrawing();
  drawAreas(areas.A, areas.B, areaLayer);
  updateSearchButton();
});

function drawAreas(a, b, layer) {
  layer.clearLayers();
  for (const [name, area] of [["A", a], ["B", b]]) {
    if (!area) continue;
    L.rectangle(
      [[area[1], area[0]], [area[3], area[2]]],
      { color: COLORS.area, weight: 2, dashArray: "6 4", fillOpacity: 0.06, interactive: false },
    ).addTo(layer);
    L.tooltip({ permanent: true, direction: "center", className: "area-label" })
      .setLatLng([(area[1] + area[3]) / 2, (area[0] + area[2]) / 2])
      .setContent(name)
      .addTo(layer);
  }
}

function overlaps(a, b) {
  return a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1];
}

function updateSearchButton() {
  const ready = areas.A && areas.B && !overlaps(areas.A, areas.B);
  $("search").disabled = !ready;
  $("area-text").textContent = !areas.A || !areas.B
    ? "Press a button, then drag a rectangle on the map."
    : overlaps(areas.A, areas.B)
      ? "A and B must not overlap."
      : "Both areas are set. Redraw either one at any time.";
}

// ---------- Search ----------

function numbers(text) {
  return text.split(/[\s,;]+/).filter(Boolean).map(Number);
}

function setStatus(id, text, isError = false) {
  $(id).textContent = text;
  $(id).classList.toggle("error", isError);
}

async function postJson(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

$("source").addEventListener("change", () => {
  const fixture = $("source").value === "fixture";
  $("fixture").hidden = !fixture;
  $("database-fields").hidden = fixture;
});

fetch("/api/fixtures")
  .then((response) => response.json())
  .then(({ fixtures }) => {
    $("fixture").innerHTML = fixtures.map((name) => `<option>${name}</option>`).join("");
    if (fixtures.includes("bench_porto.csv")) $("fixture").value = "bench_porto.csv";
  })
  .catch(() => {});

$("search").addEventListener("click", async () => {
  const epsilons = numbers($("epsilons").value);
  if (!epsilons.length || epsilons.some((value) => !(value > 0))) {
    setStatus("search-status", "Enter one or more positive epsilons, e.g. 100, 250, 500.", true);
    return;
  }
  searchNumber += 1;
  const request = {
    id: `s${searchNumber}`,
    label: $("label").value.trim() || `Search ${searchNumber}`,
    source: $("source").value,
    fixture: $("fixture").value,
    area_a: areas.A,
    area_b: areas.B,
    start_date: $("start-date").value || null,
    end_date: $("end-date").value || null,
    start_time: $("start-time").value || null,
    end_time: $("end-time").value || null,
    epsilons,
    min_size: Number($("min-size").value),
    max_shown: Number($("max-shown").value),
    max_clusters: Number($("max-clusters").value),
    candidates: Number($("candidates").value),
    separation_m: Number($("separation").value),
  };
  $("search").disabled = true;
  setStatus("search-status", "Searching and clustering…");
  const started = performance.now();
  try {
    const search = await postJson("/api/search", request);
    searches.push(search);
    const seconds = ((performance.now() - started) / 1000).toFixed(1);
    setStatus(
      "search-status",
      `${search.subtrajectory_count} trips, ${search.tasks.length} tasks (${seconds} s)` +
        (search.skipped_tasks.length ? `; ${search.skipped_tasks.length} clusters skipped (too few distinct routes).` : "."),
      search.tasks.length === 0,
    );
    $("label").value = "";
    renderSearches();
    if (search.tasks.length) preview(search.tasks[0].id);
  } catch (error) {
    searchNumber -= 1;
    setStatus("search-status", error.message, true);
  } finally {
    updateSearchButton();
  }
});

// A task with `excluded: true` stays in the list (and in saved files) but is left out of the study.
const included = (task) => !task.excluded;

// Keys that identify the same cluster within one search: its exact trips when they are all stored
// (clusters above "Trips shown" store a sample), and its representative trip.
function clusterKeys(task) {
  const keys = [`representative:${task.representative}`];
  if (task.cluster_size === task.members.length) keys.push(`members:${[...task.members].sort((a, b) => a - b).join(",")}`);
  return keys;
}

// For each task, the task at a larger epsilon in the same search that repeats its cluster or its
// representative route, if any.
function repeatsIn(search) {
  const repeats = new Map();
  for (const task of search.tasks) {
    const keys = clusterKeys(task);
    const larger = search.tasks
      .filter((other) => other.epsilon_m > task.epsilon_m && clusterKeys(other).some((key) => keys.includes(key)))
      .sort((a, b) => b.epsilon_m - a.epsilon_m)[0];
    if (larger) {
      const same = clusterKeys(larger).some((key) => key.startsWith("members:") && keys.includes(key));
      repeats.set(task.id, { task: larger, same });
    }
  }
  return repeats;
}

function excludeRepeats() {
  let excluded = 0;
  for (const search of searches) {
    // Largest epsilon first, so each repeated cluster is kept at its largest epsilon.
    const seen = new Set();
    for (const task of [...search.tasks].sort((a, b) => b.epsilon_m - a.epsilon_m)) {
      if (!included(task)) continue;
      const keys = clusterKeys(task);
      if (keys.some((key) => seen.has(key))) {
        task.excluded = true;
        excluded += 1;
      }
      // A left-out task still passes on its keys, so a chain of repeats (same trips at one pair of
      // epsilons, same representative at the next) is kept only once, at its largest epsilon.
      keys.forEach((key) => seen.add(key));
    }
  }
  return excluded;
}

$("exclude-repeats").addEventListener("click", () => {
  const count = excludeRepeats();
  setStatus("searches-status", count
    ? `Left out ${plural(count, "repeated task", "repeated tasks")}; each cluster is kept at its largest ε.`
    : "No included task repeats another cluster or representative route.");
  renderSearches();
});

function renderSearches() {
  const total = searches.reduce((sum, search) => sum + search.tasks.length, 0);
  const chosen = searches.reduce((sum, search) => sum + search.tasks.filter(included).length, 0);
  $("task-total").textContent = searches.length ? `(${chosen} of ${total} tasks included)` : "";
  $("no-searches").hidden = searches.length > 0;
  $("export").disabled = chosen === 0;
  $("save-searches").disabled = searches.length === 0;
  $("exclude-repeats").disabled = chosen === 0;
  renderEpsilonLimits();
  $("searches").innerHTML = "";
  for (const search of searches) {
    const item = document.createElement("li");
    const epsilons = search.query && [...new Set(search.tasks.map((task) => task.epsilon_m))];
    item.innerHTML = `
      <div class="search-head">
        <strong></strong>
        <span>
          <button type="button" class="link" data-all="${search.id}">Include all</button>
          <button type="button" class="link" data-none="${search.id}">Exclude all</button>
          <button type="button" class="link" data-remove="${search.id}">Remove</button>
        </span>
      </div>
      <div class="muted">${plural(search.subtrajectory_count, "trip", "trips")} · ${search.query.source === "fixture" ? search.query.fixture : "database"}</div>`;
    item.querySelector("strong").textContent = search.label;
    const repeats = repeatsIn(search);
    for (const epsilon of epsilons) {
      const tasks = search.tasks.filter((task) => task.epsilon_m === epsilon);
      const row = document.createElement("div");
      row.className = "epsilon-row";
      const sizes = tasks[0].all_cluster_sizes;
      row.innerHTML = `<div>ε ${epsilon} m: ${tasks[0].cluster_count} clusters
        <span class="muted">(largest ${sizes.slice(0, 6).join(", ")}${sizes.length > 6 ? ", …" : ""})</span></div>`;
      const chips = document.createElement("div");
      chips.className = "task-chips";
      for (const task of tasks) {
        const wrap = document.createElement("span");
        wrap.className = "task-chip";
        wrap.classList.toggle("excluded", !included(task));
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = included(task);
        box.title = "Include this task in the study";
        box.dataset.include = task.id;
        const chip = document.createElement("button");
        chip.type = "button";
        chip.textContent = `${task.cluster_size} trips · ${task.candidates.length} routes`;
        chip.title = `${task.id}: click to preview`;
        chip.dataset.task = task.id;
        chip.classList.toggle("active", task.id === previewed);
        wrap.append(box, chip);
        const repeat = repeats.get(task.id);
        if (repeat) {
          const mark = document.createElement("span");
          mark.className = "repeat";
          mark.textContent = "↻";
          mark.title = repeat.same
            ? `The same cluster is a task at ε ${repeat.task.epsilon_m} m (${repeat.task.id})`
            : `The same representative route is the algorithm's choice at ε ${repeat.task.epsilon_m} m (${repeat.task.id})`;
          wrap.append(mark);
        }
        chips.append(wrap);
      }
      row.append(chips);
      item.append(row);
    }
    if (search.skipped_tasks.length) {
      const skipped = document.createElement("div");
      skipped.className = "muted epsilon-row";
      skipped.textContent = `Skipped (no second route far enough apart): ${search.skipped_tasks
        .map((task) => `ε ${task.epsilon_m} m, ${task.cluster_size} trips`)
        .join("; ")}.`;
      item.append(skipped);
    }
    if (!search.tasks.length && !search.skipped_tasks.length) {
      const none = document.createElement("div");
      none.className = "muted epsilon-row";
      none.textContent = "No cluster has the minimum number of trips; it adds no tasks.";
      item.append(none);
    }
    $("searches").append(item);
  }
}

function findTask(taskId) {
  const search = searches.find((item) => taskId.startsWith(`${item.id}-`));
  return search?.tasks.find((item) => item.id === taskId);
}

$("searches").addEventListener("click", (event) => {
  const { remove, task, include, all, none } = event.target.dataset;
  if (include) {
    findTask(include).excluded = !event.target.checked;
    renderSearches();
  } else if (all || none) {
    for (const item of searches.find((search) => search.id === (all || none)).tasks) item.excluded = Boolean(none);
    renderSearches();
  } else if (remove) {
    searches.splice(searches.findIndex((search) => search.id === remove), 1);
    if (previewed?.startsWith(`${remove}-`)) clearPreview();
    renderSearches();
  } else if (task) {
    preview(task);
  }
});

function clearPreview() {
  previewed = null;
  previewLayer.clearLayers();
  $("preview-note").hidden = true;
  areaLayer.addTo(map);
}

const ROLE_COLORS = { algorithm: "#c2187a", central: "#009E73", other: "#0072B2" };
const ROLE_NAMES = { algorithm: "algorithm's representative", central: "most central trip", other: "next most central distinct route" };

function preview(taskId) {
  const search = searches.find((item) => taskId.startsWith(`${item.id}-`));
  const task = search.tasks.find((item) => item.id === taskId);
  previewed = taskId;
  areaLayer.remove();
  previewLayer.clearLayers();
  drawAreas(search.query.area_a, search.query.area_b, previewLayer);
  const bounds = L.latLngBounds([]);
  for (const member of task.members) {
    const points = search.subtrajectories[member].points;
    L.polyline(points, { color: "#6a3d9a", weight: 2, opacity: 0.3, interactive: false }).addTo(previewLayer);
    bounds.extend(points);
  }
  for (const candidate of [...task.candidates].reverse()) {
    L.polyline(search.subtrajectories[candidate.member].points, {
      color: ROLE_COLORS[candidate.role],
      weight: candidate.role === "algorithm" ? 6 : 4,
      opacity: 0.95,
    }).addTo(previewLayer);
  }
  map.fitBounds(bounds, { padding: [30, 30] });

  const rows = task.candidates
    .map((candidate) => `<li><span style="color:${ROLE_COLORS[candidate.role]};font-weight:700">■</span>
      ${ROLE_NAMES[candidate.role]}${candidate.role === "algorithm" ? "" : `: ${candidate.frechet_to_representative_m} m Fréchet, ${candidate.average_gap_to_representative_m} m average gap`}
      <span class="muted">(centrality ${Math.round(100 * candidate.centrality_rank)}%)</span></li>`)
    .join("");
  const centralNote = task.central === task.representative
    ? "The representative is also the most central trip."
    : task.candidates.some((candidate) => candidate.role === "central")
      ? ""
      : "The most central trip lies within the minimum gap of the representative, so it is not a separate candidate.";
  $("preview-note").innerHTML = `<b>${search.label}</b>, ε ${task.epsilon_m} m, ${task.cluster_size} trips
    ${task.cluster_size > task.members.length ? `(${task.members.length} shown)` : ""}.
    <ul style="margin:6px 0;padding-left:18px">${rows}</ul>
    <span class="muted">Centrality 0% = most central trip shown. ${centralNote}</span>
    <br><button type="button" class="link" id="close-preview">Close preview</button>`;
  $("preview-note").hidden = false;
  $("close-preview").addEventListener("click", () => {
    clearPreview();
    renderSearches();
  });
  renderSearches();
}

// ---------- Saving and combining searches ----------

const SEARCHES_FORMAT = "representative-study-searches/1";

$("save-searches").addEventListener("click", () => {
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:]/g, "").replace("T", "-");
  const saved = { format: SEARCHES_FORMAT, saved: new Date().toISOString(), searches };
  download(`searches-${stamp}.json`, JSON.stringify(saved), "application/json");
  setStatus("searches-status", `Saved ${plural(searches.length, "search", "searches")}.`);
});

const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;

function searchesFromText(text, filename) {
  const trimmed = text.trim();
  const data = trimmed.startsWith("{") ? JSON.parse(trimmed) : studyFromText(text);
  if (![SEARCHES_FORMAT, "representative-study/2"].includes(data.format)) {
    throw new Error(`${filename} is not a saved search list or a study from this version.`);
  }
  return data.searches;
}

// The same search loaded twice would repeat its tasks, so it is recognised by what it searched.
const searchKey = (search) => JSON.stringify([search.query, search.settings, search.tasks.map((task) => task.id.replace(/^[^-]+-/, ""))]);

function addLoadedSearch(search) {
  // Search ids only need to be unique within one study, so loaded searches get fresh ones.
  searchNumber += 1;
  const id = `s${searchNumber}`;
  const renamed = (taskId) => taskId.replace(/^[^-]+-/, `${id}-`);
  searches.push({
    ...search,
    id,
    tasks: search.tasks.map((task) => ({ ...task, id: renamed(task.id), search: id })),
    skipped_tasks: (search.skipped_tasks || []).map((task) => ({ ...task, id: renamed(task.id) })),
  });
}

$("load-searches").addEventListener("change", async () => {
  const files = [...$("load-searches").files];
  $("load-searches").value = "";
  const known = new Set(searches.map(searchKey));
  let added = 0;
  let duplicates = 0;
  try {
    for (const file of files) {
      for (const search of searchesFromText(await file.text(), file.name)) {
        if (known.has(searchKey(search))) {
          duplicates += 1;
          continue;
        }
        known.add(searchKey(search));
        addLoadedSearch(search);
        added += 1;
      }
    }
    setStatus(
      "searches-status",
      `Added ${plural(added, "search", "searches")}` +
        (duplicates ? `; skipped ${plural(duplicates, "search", "searches")} already in the list` : "") +
        ".",
    );
  } catch (error) {
    setStatus("searches-status", error.message, true);
  }
  renderSearches();
});

// ---------- Export ----------

// Chosen limits per epsilon survive re-rendering; a blank field means "all of them".
const epsilonLimits = new Map();

function availablePerEpsilon() {
  const counts = new Map();
  for (const search of searches) {
    for (const task of search.tasks.filter(included)) counts.set(task.epsilon_m, (counts.get(task.epsilon_m) || 0) + 1);
  }
  return new Map([...counts].sort(([first], [second]) => first - second));
}

function chosenLimits() {
  const limits = {};
  for (const [epsilon, available] of availablePerEpsilon()) {
    const value = epsilonLimits.get(epsilon);
    if (value !== undefined && value < available) limits[epsilon] = value;
  }
  return limits;
}

function updateEpsilonTotal() {
  let total = 0;
  for (const [epsilon, available] of availablePerEpsilon()) {
    total += Math.min(available, epsilonLimits.get(epsilon) ?? available);
  }
  $("epsilon-limit-total").textContent =
    `The study gets ${plural(total, "task", "tasks")}. Each ε takes the largest clusters, in turn from each search.`;
  $("export").disabled = total === 0;
}

function renderEpsilonLimits() {
  const available = availablePerEpsilon();
  $("epsilon-limits").hidden = available.size === 0;
  $("epsilon-limit-fields").innerHTML = "";
  for (const [epsilon, count] of available) {
    const field = document.createElement("div");
    const id = `limit-${String(epsilon).replace(/\W/g, "_")}`;
    field.innerHTML = `<label for="${id}">ε ${epsilon} m <span class="muted">(${count} available)</span></label>
      <input id="${id}" type="number" min="0" max="${count}" placeholder="all ${count}" />`;
    const input = field.querySelector("input");
    if (epsilonLimits.has(epsilon)) input.value = epsilonLimits.get(epsilon);
    input.addEventListener("input", () => {
      const value = input.value === "" ? undefined : Math.max(0, Math.floor(Number(input.value)));
      if (value === undefined || Number.isNaN(value)) epsilonLimits.delete(epsilon);
      else epsilonLimits.set(epsilon, value);
      updateEpsilonTotal();
    });
    $("epsilon-limit-fields").append(field);
  }
  if (available.size) updateEpsilonTotal();
}

$("export").addEventListener("click", async () => {
  $("export").disabled = true;
  setStatus("export-status", "Building the study…");
  try {
    const study = await postJson("/api/study", {
      title: $("title").value.trim(),
      searches: searches
        .map((search) => ({ ...search, tasks: search.tasks.filter(included) }))
        .filter((search) => search.tasks.length),
      reveal_after_each: $("reveal").checked,
      tasks_per_epsilon: chosenLimits(),
    });
    const template = await (await fetch("participant.html")).text();
    // JSON inside a script element: escaping "<" keeps "</script>" in data from ending it.
    const data = JSON.stringify(study).replace(/</g, "\\u003c");
    const html = template.replace("__STUDY_DATA__", () => data);
    download(`${study.id}.html`, html, "text/html");
    const taskCount = study.searches.reduce((sum, search) => sum + search.tasks.length, 0);
    setStatus("export-status", `Downloaded ${study.id}.html: ${taskCount} tasks, ${(html.length / 1024 ** 2).toFixed(1)} MB.`);
  } catch (error) {
    setStatus("export-status", error.message, true);
  } finally {
    updateEpsilonTotal();
  }
});

function download(filename, text, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// ---------- Analysis ----------

function updateAnalyseButton() {
  $("analyse").disabled = !$("study-file").files.length || !$("answer-files").files.length;
}
$("study-file").addEventListener("change", updateAnalyseButton);
$("answer-files").addEventListener("change", updateAnalyseButton);

function studyFromText(text) {
  const trimmed = text.trim();
  if (trimmed.startsWith("{")) return JSON.parse(trimmed);
  const script = new DOMParser().parseFromString(text, "text/html").getElementById("study-data");
  if (!script) throw new Error("That HTML file is not an exported study page.");
  return JSON.parse(script.textContent);
}

let lastAnalysis = null;

$("analyse").addEventListener("click", async () => {
  setStatus("analyse-status", "Analysing…");
  try {
    const study = studyFromText(await $("study-file").files[0].text());
    const answers = await Promise.all([...$("answer-files").files].map(async (file) => JSON.parse(await file.text())));
    lastAnalysis = await postJson("/api/analyse", { study, answers });
    renderResults(lastAnalysis);
    setStatus("analyse-status", `${lastAnalysis.participants.length} participants analysed.`);
  } catch (error) {
    setStatus("analyse-status", error.message, true);
  }
});

const percent = (value) => (value === null || value === undefined ? "–" : `${Math.round(100 * value)}%`);
const pValue = (value) => (value === null || value === undefined ? "–" : value < 0.001 ? "< 0.001" : value.toFixed(3));

function compareCells(comparison) {
  return `<td>${percent(comparison.share)}</td><td>${percent(comparison.chance)}</td><td>${pValue(comparison.p)}</td>`;
}

function renderResults(result) {
  if (result.kind === "acceptance") return renderAcceptance(result);
  const heads = `<tr><th>Group</th><th>Tasks</th><th>Picks</th>
      <th colspan="3" style="text-align:center">Picked the algorithm's route</th>
      <th colspan="3" style="text-align:center">Picked the most central route</th>
      <th colspan="3" style="text-align:center">Two people picked the same</th></tr>
    <tr><th></th><th></th><th></th>${"<th>share</th><th>guessing</th><th>p</th>".repeat(3)}</tr>`;
  const summaryRows = Object.entries(result.summary)
    .map(([group, s]) => `<tr><td>${group}</td><td>${s.answered_tasks}/${s.tasks}</td><td>${s.picks}</td>
      ${compareCells(s.algorithm)}${compareCells(s.central)}${compareCells(s.humans)}</tr>`)
    .join("");
  const taskRows = result.tasks
    .map((row) => `<tr><td>${row.task}</td><td>${row.search}</td><td>${row.epsilon_m}</td><td>${row.cluster_size}</td>
      <td>${row.candidates}</td><td>${row.answers}</td><td>${row.algorithm}</td>
      <td>${row.has_central ? row.central : "–"}</td><td>${row.other}</td>
      <td>${row.pairs ? `${row.same_pairs}/${row.pairs}` : "–"}</td></tr>`)
    .join("");

  $("results").innerHTML = `
    <h2>Results: ${result.participants.length} participants (one route picked per task)</h2>
    <p class="muted small">
      <b>share</b>: how often it happened. <b>guessing</b>: how often it would happen if everyone picked a
      candidate at random (1 in the number of candidates). <b>p</b>: the chance of doing at least this well
      by guessing; below 0.05 means people chose it more than guessing explains. The central route only
      counts tasks where it is a separate candidate. Pairs in one task are not independent, so read their
      p-value loosely.
    </p>
    <h3>Summary</h3>
    <table><thead>${heads}</thead><tbody>${summaryRows}</tbody></table>
    <p><button type="button" id="download-csv">Download every pick as CSV</button></p>
    <h3>Per task</h3>
    <table><thead><tr><th>Task</th><th>Search</th><th>ε (m)</th><th>Trips</th><th>Routes</th><th>Answers</th>
      <th>Algorithm</th><th>Central</th><th>Other</th><th>Same pairs</th></tr></thead><tbody>${taskRows}</tbody></table>`;
  $("results").hidden = false;
  document.querySelector(".workspace").classList.add("with-results");
  map.invalidateSize();
  $("download-csv").addEventListener("click", () => download(`${result.study}-picks.csv`, picksCsv(result), "text/csv"));
}

function picksCsv(result) {
  const columns = ["task", "search", "epsilon_m", "cluster_size", "candidates", "participant", "picked", "role",
    "average_gap_to_representative_m", "frechet_to_representative_m", "centrality_rank", "popularity_rank"];
  const quote = (value) => (/[",\n]/.test(String(value)) ? `"${String(value).replace(/"/g, '""')}"` : String(value));
  const lines = [columns.join(",")];
  for (const row of result.tasks) {
    for (const pick of row.picks) {
      const values = { ...row, ...pick, picked: pick.member };
      lines.push(columns.map((column) => quote(values[column])).join(","));
    }
  }
  return `${lines.join("\n")}\n`;
}

// ---------- Acceptance answers: every acceptable route ticked, optionally one marked best ----------

function acceptCell(rate) {
  return rate.judged ? `<td>${percent(rate.share)}</td><td class="muted">${rate.accepted}/${rate.judged}</td>` : "<td>–</td><td></td>";
}

function renderAcceptance(result) {
  const summaryRows = Object.entries(result.summary)
    .map(([group, s]) => {
      const versus = s.versus_central;
      return `<tr><td>${group}</td><td>${s.answered_tasks}/${s.tasks}</td><td>${s.answers}</td>
        ${acceptCell(s.algorithm)}${acceptCell(s.central)}${acceptCell(s.other)}
        <td>${versus.only_algorithm} : ${versus.only_central}</td><td>${pValue(versus.p)}</td>
        <td>${percent(s.all_accepted)}</td><td>${percent(s.none_accepted)}</td>
        <td>${s.best_given ? `${s.best.algorithm} / ${s.best.central} / ${s.best.other}` : "–"}</td>
        <td>${percent(s.agreement)}</td></tr>`;
    })
    .join("");
  const share = (row, role) => (row.judged[role] ? `${row.accepted[role]}/${row.judged[role]}` : "–");
  const taskRows = result.tasks
    .map((row) => `<tr><td>${row.task}</td><td>${row.search}</td><td>${row.epsilon_m}</td><td>${row.cluster_size}</td>
      <td>${row.candidates}</td><td>${row.answers}</td><td>${share(row, "algorithm")}</td>
      <td>${share(row, "central")}</td><td>${share(row, "other")}</td>
      <td>${row.answers ? `${row.all_accepted} / ${row.none_accepted}` : "–"}</td>
      <td>${row.comparisons ? percent(row.agreements / row.comparisons) : "–"}</td></tr>`)
    .join("");

  $("results").innerHTML = `
    <h2>Results: ${result.participants.length} participants (acceptable routes ticked)</h2>
    <p class="muted small">
      <b>Accepted</b>: the share of judgements where a participant ticked that kind of route as acceptable.
      <b>Only alg. : only central</b>: how often a participant accepted the algorithm's route but not the most
      central one, against the reverse; <b>p</b> below 0.05 means one is clearly accepted more often (tasks where
      both or neither were accepted say nothing about which is better). <b>All</b> / <b>none</b>: how often a
      participant accepted every route, or no route. <b>Best</b>: routes marked best (algorithm / central / other).
      <b>Agreement</b>: how often two participants made the same decision about the same route.
    </p>
    <h3>Summary</h3>
    <table><thead>
      <tr><th>Group</th><th>Tasks</th><th>Answers</th>
        <th colspan="2" style="text-align:center">Algorithm accepted</th>
        <th colspan="2" style="text-align:center">Central accepted</th>
        <th colspan="2" style="text-align:center">Others accepted</th>
        <th>Only alg. : only central</th><th>p</th><th>All</th><th>None</th><th>Best</th><th>Agreement</th></tr>
    </thead><tbody>${summaryRows}</tbody></table>
    <p><button type="button" id="download-csv">Download every judgement as CSV</button></p>
    <h3>Per task</h3>
    <table><thead><tr><th>Task</th><th>Search</th><th>ε (m)</th><th>Trips</th><th>Routes</th><th>Answers</th>
      <th>Algorithm</th><th>Central</th><th>Others</th><th>All / none</th><th>Agreement</th></tr></thead>
      <tbody>${taskRows}</tbody></table>`;
  $("results").hidden = false;
  document.querySelector(".workspace").classList.add("with-results");
  map.invalidateSize();
  $("download-csv").addEventListener("click", () =>
    download(`${result.study}-judgements.csv`, judgementsCsv(result), "text/csv"),
  );
}

function judgementsCsv(result) {
  const columns = ["task", "search", "epsilon_m", "cluster_size", "candidates", "participant", "route", "role",
    "accepted", "best", "average_gap_to_representative_m", "frechet_to_representative_m", "centrality_rank",
    "popularity_rank"];
  const quote = (value) => (/[",\n]/.test(String(value)) ? `"${String(value).replace(/"/g, '""')}"` : String(value));
  const lines = [columns.join(",")];
  for (const row of result.tasks) {
    for (const judgement of row.judgements) {
      const values = {
        ...row, ...judgement, route: judgement.member,
        accepted: judgement.accepted ? 1 : 0, best: judgement.best ? 1 : 0,
      };
      lines.push(columns.map((column) => quote(values[column])).join(","));
    }
  }
  return `${lines.join("\n")}\n`;
}
