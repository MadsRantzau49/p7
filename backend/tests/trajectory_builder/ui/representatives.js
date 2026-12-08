// A test set is a fixed list of clusters, each with its subtrajectories in a fixed order and the
// clustering's representative. Answers are one reviewer's picks for those clusters. The test set
// and the answers travel together in one JSON file, so another person can review the same
// clusters without the database, and two files can be compared.

const STORAGE_KEY = "representative-check-session";
const FILE_VERSION = 1;

const COLORS = {
  subtrajectory: "#868e96",
  hover: "#212529",
  pick: "#1971c2",
  second: "#2f9e44",
  representative: "#e8590c",
  same: "#9c36b5",
  areaA: "#2f9e44",
  areaB: "#c92a2a",
};

const map = L.map("map").setView([41.15, -8.61], 13);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution:
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(map);

// A canvas with a generous tolerance makes thin, overlapping lines easier to click.
const renderer = L.canvas({ tolerance: 6 });
const clusterLayer = L.layerGroup().addTo(map);
const contextLayer = L.layerGroup().addTo(map);
const areaLayer = L.layerGroup().addTo(map); // The areas being drawn for a new search.

const $ = (selector) => document.querySelector(selector);
const el = {
  tabs: document.querySelectorAll(".tabs button"),
  place: $("#place"),
  areaA: $("#area-a-button"),
  areaB: $("#area-b-button"),
  areaText: $("#area-text"),
  searchLabel: $("#search-label"),
  source: $("#source"),
  epsilon: $("#epsilon"),
  startTime: $("#start-time"),
  endTime: $("#end-time"),
  minSize: $("#min-size"),
  maxSize: $("#max-size"),
  cap: $("#cap"),
  addSearch: $("#add-search-button"),
  buildStatus: $("#build-status"),
  searchList: $("#search-list"),
  setText: $("#set-text"),
  newSet: $("#new-set-button"),
  downloadSet: $("#download-set-button"),
  annotator: $("#annotator"),
  threshold: $("#threshold"),
  openSet: $("#open-set"),
  previous: $("#previous-button"),
  next: $("#next-button"),
  nextOpen: $("#next-open-button"),
  clusterText: $("#cluster-text"),
  clusterView: $("#cluster-view"),
  pickText: $("#pick-text"),
  memberList: $("#member-list"),
  reveal: $("#reveal-button"),
  verdict: $("#verdict"),
  reasonBox: $("#reason-box"),
  reason: $("#reason"),
  summaryTable: $("#summary-table"),
  downloadSession: $("#download-session-button"),
  exportCsv: $("#export-csv-button"),
  compareFirst: $("#compare-first"),
  compareSecond: $("#compare-second"),
  compareStatus: $("#compare-status"),
  compareResults: $("#compare-results"),
  agreementTable: $("#agreement-table"),
  disagreementsOnly: $("#disagreements-only"),
  pairTable: $("#pair-table"),
  exportCompare: $("#export-compare-button"),
  legend: $("#legend"),
};

let tab = "build";
let drawing = null; // "A" or "B" while drawing that area.
const areas = { A: null, B: null };
const areaRectangles = { A: null, B: null };
let firstCorner = null;
let preview = null;

let session = loadStoredSession() ?? newSession();
let position = 0; // Which test set item the review shows.
let hovered = null;
let lines = new Map(); // Member index -> its line, for the cluster on the map.
let comparison = null; // { first, second, pairs, selected }

// ---------------------------------------------------------------- setup

loadSources();
el.annotator.value = session.annotator;
el.threshold.value = session.threshold_m;
renderSearchList();
renderLegend();

el.tabs.forEach((button) => button.addEventListener("click", () => showTab(button.dataset.tab)));
el.place.addEventListener("change", () => {
  const [lat, lon, zoom] = el.place.value.split(",").map(Number);
  map.setView([lat, lon], zoom);
});
el.areaA.addEventListener("click", () => setDrawing(drawing === "A" ? null : "A"));
el.areaB.addEventListener("click", () => setDrawing(drawing === "B" ? null : "B"));
el.addSearch.addEventListener("click", addSearch);
el.newSet.addEventListener("click", startNewSet);
el.downloadSet.addEventListener("click", () => downloadSession("test_set"));
el.annotator.addEventListener("input", () => {
  session.annotator = el.annotator.value.trim();
  store();
  renderReview();
});
el.threshold.addEventListener("input", () => {
  session.threshold_m = Math.max(0, Number(el.threshold.value) || 0);
  store();
  renderReview();
});
el.openSet.addEventListener("change", openSetFile);
el.previous.addEventListener("click", () => showItem(position - 1));
el.next.addEventListener("click", () => showItem(position + 1));
el.nextOpen.addEventListener("click", () => {
  const open = session.items.findIndex((item, i) => i > position && !answerOf(item).revealed);
  const first = session.items.findIndex((item) => !answerOf(item).revealed);
  if (open !== -1 || first !== -1) showItem(open !== -1 ? open : first);
});
el.reveal.addEventListener("click", reveal);
el.reason.addEventListener("input", () => {
  const item = session.items[position];
  if (item) {
    answerOf(item).reason = el.reason.value;
    store();
  }
});
el.downloadSession.addEventListener("click", () => downloadSession(`answers_${session.annotator}`));
el.exportCsv.addEventListener("click", exportReviewCsv);
el.compareFirst.addEventListener("change", loadComparison);
el.compareSecond.addEventListener("change", loadComparison);
el.disagreementsOnly.addEventListener("change", renderComparison);
el.exportCompare.addEventListener("click", exportComparisonCsv);

map.on("click", ({ latlng }) => handleMapClick(latlng));
map.on("mousemove", ({ latlng }) => {
  if (firstCorner === null) return;
  const bounds = L.latLngBounds(firstCorner, latlng);
  if (preview) preview.setBounds(bounds);
  else preview = L.rectangle(bounds, { color: COLORS[`area${drawing}`], weight: 2, dashArray: "4" }).addTo(map);
});

function showTab(name) {
  tab = name;
  setDrawing(null);
  el.tabs.forEach((button) => button.classList.toggle("active", button.dataset.tab === name));
  for (const panel of ["build", "review", "compare"]) $(`#${panel}-tab`).hidden = panel !== name;
  clusterLayer.clearLayers();
  contextLayer.clearLayers();
  if (name === "build") areaLayer.addTo(map);
  else areaLayer.remove();
  if (name === "review") showItem(position);
  if (name === "compare") renderComparison();
  renderLegend();
}

// ---------------------------------------------------------------- session storage

function newSession() {
  return {
    version: FILE_VERSION,
    set_id: randomId(),
    created: new Date().toISOString(),
    annotator: "",
    threshold_m: 10,
    searches: [],
    items: [],
    answers: {},
  };
}

function loadStoredSession() {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return stored?.version === FILE_VERSION ? stored : null;
  } catch {
    return null;
  }
}

function store() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  } catch (error) {
    setStatus(el.buildStatus, `Could not keep the test set in the browser: ${error.message}`, true);
  }
}

function startNewSet() {
  const answered = Object.values(session.answers).filter((answer) => answer.revealed).length;
  if (
    (session.items.length || answered) &&
    !confirm(
      `Start a new test set? The current one (${session.items.length} clusters, ${answered} ` +
        "answers) is removed from this browser. Download it first if you need it.",
    )
  ) {
    return;
  }
  session = newSession();
  session.annotator = el.annotator.value.trim();
  session.threshold_m = Number(el.threshold.value) || 10;
  position = 0;
  store();
  renderSearchList();
  setStatus(el.buildStatus, "");
}

async function openSetFile() {
  const file = el.openSet.files[0];
  el.openSet.value = "";
  if (!file) return;
  try {
    const opened = parseSession(await file.text());
    const answered = Object.values(opened.answers).filter((answer) => answer.revealed).length;
    let keepAnswers = false;
    if (answered) {
      keepAnswers = confirm(
        `This file has ${answered} answers by ${opened.annotator || "an unnamed reviewer"}.\n\n` +
          `OK: continue those answers.\nCancel: review the same ${opened.items.length} clusters ` +
          "from scratch as a new reviewer.",
      );
    }
    const unsaved = Object.values(session.answers).some((answer) => answer.revealed);
    if (unsaved && !confirm("Replace the test set and answers in this browser with the file?")) return;
    session = keepAnswers ? opened : { ...opened, annotator: "", answers: {} };
    position = 0;
    el.annotator.value = session.annotator;
    el.threshold.value = session.threshold_m;
    store();
    renderSearchList();
    showTab("review");
  } catch (error) {
    alert(`Could not open the file: ${error.message}`);
  }
}

function parseSession(text) {
  const parsed = JSON.parse(text);
  if (parsed?.version !== FILE_VERSION || !Array.isArray(parsed.items) || !parsed.set_id) {
    throw new Error("This is not a representative check file");
  }
  parsed.answers ??= {};
  return parsed;
}

function downloadSession(name) {
  const payload = { ...session, saved: new Date().toISOString() };
  download(
    `${slug(name)}_${session.set_id}.json`,
    JSON.stringify(payload),
    "application/json",
  );
}

// ---------------------------------------------------------------- build

async function loadSources() {
  try {
    const body = await request("GET", "/representative-sources");
    for (const source of body.sources) {
      const option = document.createElement("option");
      option.value = source;
      option.textContent =
        source === "database"
          ? "Database (needs the SSH tunnel)"
          : `Offline fixture: ${source.slice(8)} (for testing the page only)`;
      el.source.append(option);
    }
  } catch (error) {
    setStatus(el.buildStatus, error.message, true);
  }
}

function setDrawing(next) {
  drawing = next;
  firstCorner = null;
  if (preview) preview.remove();
  preview = null;
  map.getContainer().classList.toggle("drawing", drawing !== null);
  el.areaA.classList.toggle("active", drawing === "A");
  el.areaB.classList.toggle("active", drawing === "B");
}

function handleMapClick(latlng) {
  if (drawing === null) return;
  if (firstCorner === null) {
    firstCorner = latlng;
    return;
  }
  setArea(drawing, L.latLngBounds(firstCorner, latlng));
  setDrawing(null);
}

function setArea(name, bounds) {
  areas[name] = bounds;
  if (areaRectangles[name]) areaRectangles[name].remove();
  areaRectangles[name] = L.rectangle(bounds, {
    color: COLORS[`area${name}`],
    weight: 2,
    fillOpacity: 0.08,
    interactive: false,
  })
    .bindTooltip(name, { permanent: true, direction: "center", className: "area-label" })
    .addTo(areaLayer);
  el.areaText.textContent = ["A", "B"]
    .map((key) => (areas[key] ? `${key}: ${describeArea(areas[key])}` : `${key}: not drawn`))
    .join(" · ");
  el.addSearch.disabled = !(areas.A && areas.B);
}

function describeArea(bounds) {
  const width = map.distance(bounds.getSouthWest(), bounds.getSouthEast());
  const height = map.distance(bounds.getSouthWest(), bounds.getNorthWest());
  return `${Math.round(width)} × ${Math.round(height)} m`;
}

function box(bounds) {
  return [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()];
}

async function addSearch() {
  const label = el.searchLabel.value.trim() || `Search ${session.searches.length + 1}`;
  if (session.searches.some((search) => search.label === label)) {
    setStatus(el.buildStatus, `There is already a search called "${label}". Give it another name.`, true);
    return;
  }
  const minSize = Math.max(2, Number(el.minSize.value) || 2);
  const maxSize = Math.max(minSize, Number(el.maxSize.value) || minSize);
  const cap = Math.max(1, Number(el.cap.value) || 1);
  const query = {
    source: el.source.value,
    a: box(areas.A),
    b: box(areas.B),
    epsilon: Number(el.epsilon.value),
    start_time: el.startTime.value || null,
    end_time: el.endTime.value || null,
  };

  el.addSearch.disabled = true;
  setStatus(el.buildStatus, "Finding and clustering subtrajectories…");
  try {
    const body = await request("POST", "/representative-routes", query);
    const members = body.routes.map(() => []);
    body.subtrajectories.forEach((path, index) => members[path.cluster].push(index));
    const eligible = body.routes
      .map((route, rank) => ({ route, rank, members: members[rank] }))
      .filter(({ members: list }) => list.length >= minSize && list.length <= maxSize);
    // A random sample, so no kind of cluster is favoured when a search has more than the cap.
    const sampled = shuffled(eligible).slice(0, cap).sort((x, y) => x.rank - y.rank);

    const search = {
      id: randomId(),
      label,
      ...query,
      epsilon: body.epsilon,
      min_size: minSize,
      max_size: maxSize,
      cap,
      subtrajectories: body.subtrajectories.length,
      clusters: body.routes.length,
      eligible: eligible.length,
      sampled: sampled.length,
    };
    session.searches.push(search);
    for (const { route, rank, members: list } of sampled) {
      // A random order, so the representative's place in the list does not give it away.
      const order = shuffled(list);
      session.items.push({
        id: `${search.id}-${rank + 1}`,
        search: search.id,
        cluster_rank: rank + 1,
        size: order.length,
        trajectories: route.count,
        centre: body.centre,
        members: order.map((index) => ({
          trajectory_id: body.subtrajectories[index].trajectory_id,
          points: body.subtrajectories[index].points,
        })),
        representative: order.indexOf(route.representative),
      });
    }
    store();
    renderSearchList();
    el.searchLabel.value = "";
    setStatus(
      el.buildStatus,
      `"${label}": ${body.subtrajectories.length} subtrajectories in ${body.routes.length} clusters. ` +
        `${eligible.length} have ${minSize}–${maxSize} subtrajectories; ${sampled.length} were added.`,
    );
  } catch (error) {
    setStatus(el.buildStatus, error.message, true);
  } finally {
    el.addSearch.disabled = !(areas.A && areas.B);
  }
}

function removeSearch(search) {
  const items = session.items.filter((item) => item.search === search.id);
  const answered = items.filter((item) => answerOf(item).revealed).length;
  if (!confirm(`Remove "${search.label}" and its ${items.length} clusters${answered ? ` (${answered} answered)` : ""}?`)) {
    return;
  }
  session.searches = session.searches.filter((other) => other !== search);
  session.items = session.items.filter((item) => item.search !== search.id);
  for (const item of items) delete session.answers[item.id];
  position = Math.min(position, Math.max(0, session.items.length - 1));
  store();
  renderSearchList();
}

function renderSearchList() {
  el.searchList.replaceChildren(
    ...session.searches.map((search) => {
      const item = document.createElement("li");
      const text = document.createElement("span");
      text.textContent =
        `${search.label} · ${search.sampled} of ${search.eligible} clusters · ` +
        `ε ${search.epsilon} m${search.start_time || search.end_time ? ` · ${search.start_time ?? ""}–${search.end_time ?? ""}` : ""}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "Remove";
      remove.addEventListener("click", () => removeSearch(search));
      item.append(text, remove);
      return item;
    }),
  );
  const count = session.items.length;
  el.setText.textContent = count
    ? `${count} clusters from ${session.searches.length} searches.`
    : "No searches yet.";
  el.downloadSet.disabled = count === 0;
}

// ---------------------------------------------------------------- review

function answerOf(item) {
  session.answers[item.id] ??= { pick: null, revealed: false, frechet_m: null, average_m: null, reason: "" };
  return session.answers[item.id];
}

function searchOf(item) {
  return session.searches.find((search) => search.id === item.search);
}

function outcome(item, answer, threshold = session.threshold_m) {
  if (!answer?.revealed) return null;
  if (answer.pick === item.representative) return "Exact";
  return answer.average_m <= threshold ? "Equivalent" : "Different";
}

function showItem(index) {
  position = Math.max(0, Math.min(index, session.items.length - 1));
  hovered = null;
  renderReview();
  if (lines.size) map.fitBounds(L.featureGroup([...lines.values()]).getBounds(), { padding: [30, 30] });
}

function renderReview() {
  if (tab !== "review") return;
  const item = session.items[position] ?? null;
  el.previous.disabled = position <= 0;
  el.next.disabled = position >= session.items.length - 1;
  el.nextOpen.disabled = session.items.every((other) => answerOf(other).revealed);
  el.clusterView.hidden = item === null;
  renderSummary();
  if (item === null) {
    el.clusterText.textContent = "The test set is empty. Build one, or open a file.";
    clusterLayer.clearLayers();
    contextLayer.clearLayers();
    lines = new Map();
    return;
  }
  const answer = answerOf(item);
  el.clusterText.textContent =
    `Cluster ${position + 1} of ${session.items.length} · ${searchOf(item)?.label ?? ""} · ` +
    `${item.size} subtrajectories${answer.revealed ? " · reviewed" : ""}`;
  drawItem(item, searchOf(item), {
    pick: answer.pick,
    representative: answer.revealed ? item.representative : null,
    clickable: !answer.revealed,
  });
  renderMembers(item, answer);

  const named = session.annotator.length > 0;
  el.pickText.textContent = answer.revealed
    ? "Your pick is locked for this cluster."
    : named
      ? "Click the subtrajectory you find most representative, on the map or in the list."
      : "Enter your name above before you start.";
  el.reveal.disabled = answer.pick === null || answer.revealed || !named;
  el.verdict.hidden = !answer.revealed;
  el.reasonBox.hidden = !answer.revealed || answer.pick === item.representative;
  if (el.reason.value !== answer.reason) el.reason.value = answer.reason ?? "";
  if (answer.revealed) renderVerdict(item, answer);
}

function drawItem(item, search, marks) {
  clusterLayer.clearLayers();
  contextLayer.clearLayers();
  lines = new Map();
  if (search) {
    for (const [name, values] of [["A", search.a], ["B", search.b]]) {
      L.rectangle(
        [
          [values[1], values[0]],
          [values[3], values[2]],
        ],
        { color: COLORS[`area${name}`], weight: 1, fillOpacity: 0.05, interactive: false },
      )
        .bindTooltip(name, { permanent: true, direction: "center", className: "area-label" })
        .addTo(contextLayer);
    }
  }
  item.members.forEach((member, index) => {
    const line = L.polyline(member.points, {
      renderer,
      bubblingMouseEvents: false,
      ...lineStyle(index, marks),
    });
    if (marks.clickable) line.on("click", () => pick(index));
    line.on("mouseover", () => setHovered(index, marks));
    line.on("mouseout", () => setHovered(null, marks));
    line.bindTooltip(`${index + 1}. Trajectory ${member.trajectory_id}`, { sticky: true });
    lines.set(index, line.addTo(clusterLayer));
  });
  bringMarkedToFront(marks);
}

function lineStyle(index, marks) {
  const { pick: picked, second, representative } = marks;
  if (index === hovered && marks.clickable) return { color: COLORS.hover, weight: 6, opacity: 1 };
  const isPick = index === picked;
  const isSecond = second !== undefined && index === second;
  const isRepresentative = index === representative;
  if (isRepresentative && (isPick || isSecond)) {
    return { color: COLORS.same, weight: 7, opacity: 0.95 };
  }
  if (isRepresentative) return { color: COLORS.representative, weight: 5, opacity: 0.95 };
  if (isPick && isSecond) return { color: COLORS.same, weight: 7, opacity: 0.95 };
  if (isPick) return { color: COLORS.pick, weight: 5, opacity: 0.95 };
  if (isSecond) return { color: COLORS.second, weight: 5, opacity: 0.95, dashArray: "8 6" };
  if (index === hovered) return { color: COLORS.hover, weight: 4, opacity: 1 };
  return { color: COLORS.subtrajectory, weight: 3, opacity: 0.6 };
}

function bringMarkedToFront(marks) {
  for (const index of [marks.representative, marks.second, marks.pick, hovered]) {
    if (index !== null && index !== undefined) lines.get(index)?.bringToFront();
  }
}

function setHovered(index, marks) {
  hovered = index;
  for (const [member, line] of lines) line.setStyle(lineStyle(member, marks));
  bringMarkedToFront(marks);
  for (const row of el.memberList.children) {
    row.classList.toggle("hovered", Number(row.dataset.member) === index);
  }
}

function pick(index) {
  const item = session.items[position];
  const answer = answerOf(item);
  if (answer.revealed || !session.annotator) return;
  answer.pick = index;
  store();
  renderReview();
}

function renderMembers(item, answer) {
  const marks = {
    pick: answer.pick,
    representative: answer.revealed ? item.representative : null,
    clickable: !answer.revealed,
  };
  el.memberList.replaceChildren(
    ...item.members.map((member, index) => {
      const row = document.createElement("li");
      row.dataset.member = index;
      const button = document.createElement("button");
      button.type = "button";
      button.disabled = answer.revealed;
      const tags = [];
      if (index === answer.pick) tags.push("your pick");
      if (answer.revealed && index === item.representative) tags.push("representative");
      button.textContent =
        `${index + 1}. Trajectory ${member.trajectory_id} · ${member.points.length} points` +
        (tags.length ? ` · ${tags.join(", ")}` : "");
      button.classList.toggle("picked", index === answer.pick);
      button.classList.toggle("representative", answer.revealed && index === item.representative);
      button.addEventListener("click", () => pick(index));
      row.addEventListener("mouseenter", () => setHovered(index, marks));
      row.addEventListener("mouseleave", () => setHovered(null, marks));
      row.append(button);
      return row;
    }),
  );
}

async function reveal() {
  const item = session.items[position];
  const answer = answerOf(item);
  el.reveal.disabled = true;
  try {
    const distance =
      answer.pick === item.representative
        ? { frechet_m: 0, average_m: 0 }
        : await measure(item, answer.pick, item.representative);
    Object.assign(answer, distance, { revealed: true, revealed_at: new Date().toISOString() });
    store();
  } catch (error) {
    alert(error.message);
  }
  renderReview();
}

function measure(item, first, second) {
  return request("POST", "/representative-distance", {
    pick: item.members[first].points,
    representative: item.members[second].points,
    centre: item.centre,
  });
}

function renderVerdict(item, answer) {
  const kind = outcome(item, answer);
  const representative = item.members[item.representative];
  el.verdict.className = `verdict ${kind === "Different" ? "miss" : "match"}`;
  if (kind === "Exact") {
    el.verdict.textContent =
      `Exact: you picked the clustering's representative (trajectory ${representative.trajectory_id}).`;
    return;
  }
  el.verdict.textContent =
    `${kind}: the representative is trajectory ${representative.trajectory_id}; you picked ` +
    `trajectory ${item.members[answer.pick].trajectory_id}. On average they are ` +
    `${metres(answer.average_m)} apart (limit ${session.threshold_m} m), and at most ` +
    `${metres(answer.frechet_m)} (Fréchet, the measure the clustering uses).`;
}

// One results table: all clusters, then by size group.
function renderSummary() {
  const reviewed = session.items.filter((item) => answerOf(item).revealed);
  el.downloadSession.disabled = reviewed.length === 0;
  el.exportCsv.disabled = reviewed.length === 0;
  const groups = [["All", reviewed]];
  for (const [name, low, high] of [
    ["≤ 5", 0, 5],
    ["6–10", 6, 10],
    ["11+", 11, Infinity],
  ]) {
    const members = reviewed.filter((item) => item.size >= low && item.size <= high);
    if (members.length && members.length !== reviewed.length) groups.push([name, members]);
  }
  const stats = groups.map(([name, items]) => [name, statistics(items)]);
  const rows = [
    ["", ...stats.map(([name]) => name)],
    ["Reviewed", ...stats.map(([, s]) => s.n)],
    ["Exact", ...stats.map(([, s]) => share(s.exact, s.n))],
    ["Equivalent", ...stats.map(([, s]) => share(s.equivalent, s.n))],
    ["Different", ...stats.map(([, s]) => share(s.different, s.n))],
    ["Exact by chance", ...stats.map(([, s]) => (s.n ? percent(s.chance) : "–"))],
    ["Median average", ...stats.map(([, s]) => (s.n ? metres(s.medianAverage) : "–"))],
    ["Median Fréchet", ...stats.map(([, s]) => (s.n ? metres(s.medianFrechet) : "–"))],
  ];
  fillTable(el.summaryTable, rows);
  const caption = document.createElement("caption");
  caption.textContent = `${reviewed.length} of ${session.items.length} clusters reviewed`;
  el.summaryTable.prepend(caption);
}

function statistics(items) {
  const answers = items.map((item) => answerOf(item));
  const kinds = items.map((item, i) => outcome(item, answers[i]));
  return {
    n: items.length,
    exact: kinds.filter((kind) => kind === "Exact").length,
    equivalent: kinds.filter((kind) => kind === "Equivalent").length,
    different: kinds.filter((kind) => kind === "Different").length,
    chance: items.reduce((sum, item) => sum + 1 / item.size, 0) / Math.max(items.length, 1),
    medianAverage: median(answers.map((answer) => answer.average_m)),
    medianFrechet: median(answers.map((answer) => answer.frechet_m)),
  };
}

function exportReviewCsv() {
  const rows = session.items
    .filter((item) => answerOf(item).revealed)
    .map((item) => {
      const answer = answerOf(item);
      const search = searchOf(item) ?? {};
      return {
        reviewer: session.annotator,
        set_id: session.set_id,
        search: search.label,
        source: search.source,
        epsilon_m: search.epsilon,
        area_a: (search.a ?? []).map((value) => value.toFixed(6)).join(" "),
        area_b: (search.b ?? []).map((value) => value.toFixed(6)).join(" "),
        start_time: search.start_time ?? "",
        end_time: search.end_time ?? "",
        cluster_rank: item.cluster_rank,
        cluster_size: item.size,
        picked_trajectory_id: item.members[answer.pick].trajectory_id,
        representative_trajectory_id: item.members[item.representative].trajectory_id,
        outcome: outcome(item, answer),
        threshold_m: session.threshold_m,
        average_m: answer.average_m,
        frechet_m: answer.frechet_m,
        reason: answer.reason ?? "",
      };
    });
  downloadCsv(`review_${slug(session.annotator)}_${session.set_id}.csv`, rows);
}

// ---------------------------------------------------------------- compare

async function loadComparison() {
  comparison = null;
  el.compareResults.hidden = true;
  const files = [el.compareFirst.files[0], el.compareSecond.files[0]];
  if (!files[0] || !files[1]) {
    setStatus(el.compareStatus, "Choose both files.");
    return;
  }
  try {
    const [first, second] = await Promise.all(files.map(async (file) => parseSession(await file.text())));
    if (first.set_id !== second.set_id) {
      throw new Error("The two files are from different test sets, so their clusters cannot be compared.");
    }
    const names = [first.annotator || "First", second.annotator || "Second"];
    if (names[0] === names[1]) names[1] += " (2)";
    const pairs = first.items
      .map((item) => ({ item, a: first.answers[item.id], b: second.answers[item.id] }))
      .filter(({ a, b }) => a?.revealed && b?.revealed);
    if (!pairs.length) throw new Error("No cluster was reviewed in both files.");

    setStatus(el.compareStatus, "Measuring the distance between the two picks…");
    for (const [done, pair] of pairs.entries()) {
      pair.distance =
        pair.a.pick === pair.b.pick
          ? { frechet_m: 0, average_m: 0 }
          : await measure(pair.item, pair.a.pick, pair.b.pick);
      setStatus(el.compareStatus, `Measuring the distance between the two picks… ${done + 1}/${pairs.length}`);
    }
    comparison = { first, second, names, pairs, selected: null };
    setStatus(
      el.compareStatus,
      `${pairs.length} clusters were reviewed by both ${names[0]} and ${names[1]}` +
        (pairs.length < first.items.length ? ` (of ${first.items.length} in the test set).` : "."),
    );
    renderComparison();
  } catch (error) {
    setStatus(el.compareStatus, error.message, true);
  }
}

function pairKinds(pair) {
  const threshold = comparison.first.threshold_m;
  return [outcome(pair.item, pair.a, threshold), outcome(pair.item, pair.b, threshold)];
}

function pairAgrees(pair) {
  return pair.a.pick === pair.b.pick;
}

function renderComparison() {
  if (tab !== "compare") return;
  renderLegend();
  if (comparison === null) {
    clusterLayer.clearLayers();
    contextLayer.clearLayers();
    return;
  }
  el.compareResults.hidden = false;
  const { pairs, names } = comparison;
  const threshold = comparison.first.threshold_m;
  const n = pairs.length;
  const samePick = pairs.filter(pairAgrees).length;
  const closePick = pairs.filter((pair) => pair.distance.average_m <= threshold).length;
  const chance = pairs.reduce((sum, pair) => sum + 1 / pair.item.size, 0) / n;
  const kinds = pairs.map(pairKinds);
  const sameKind = kinds.filter(([x, y]) => x === y).length;
  const exactA = kinds.filter(([x]) => x === "Exact").length;
  const exactB = kinds.filter(([, y]) => y === "Exact").length;
  const bothExact = kinds.filter(([x, y]) => x === "Exact" && y === "Exact").length;

  fillTable(el.agreementTable, [
    ["", "Clusters"],
    ["Reviewed by both", n],
    ["Same pick", share(samePick, n)],
    ["Same pick by chance", percent(chance)],
    [`Picks within ${threshold} m (average)`, share(closePick, n)],
    ["Same outcome (Exact/Equiv./Diff.)", share(sameKind, n)],
    ["Cohen's κ, outcome", formatKappa(kappa(kinds))],
    [`${names[0]} picked the representative`, share(exactA, n)],
    [`${names[1]} picked the representative`, share(exactB, n)],
    ["Both picked the representative", share(bothExact, n)],
    ["Median distance between picks", metres(median(pairs.map((pair) => pair.distance.average_m)))],
  ]);

  const shown = el.disagreementsOnly.checked ? pairs.filter((pair) => !pairAgrees(pair)) : pairs;
  const header = document.createElement("tr");
  for (const text of ["Cluster", "Size", names[0], names[1], "Between picks"]) {
    const cell = document.createElement("th");
    cell.textContent = text;
    header.append(cell);
  }
  const rows = shown.map((pair) => {
    const [kindA, kindB] = pairKinds(pair);
    const row = document.createElement("tr");
    row.classList.toggle("selected", comparison.selected === pair);
    row.classList.toggle("disagree", !pairAgrees(pair));
    const search = comparison.first.searches.find((other) => other.id === pair.item.search);
    for (const text of [
      `${search?.label ?? ""} #${pair.item.cluster_rank}`,
      pair.item.size,
      `${pair.a.pick + 1} · ${kindA}`,
      `${pair.b.pick + 1} · ${kindB}`,
      pairAgrees(pair) ? "same" : metres(pair.distance.average_m),
    ]) {
      const cell = document.createElement("td");
      cell.textContent = text;
      row.append(cell);
    }
    row.title = [pair.a.reason && `${names[0]}: ${pair.a.reason}`, pair.b.reason && `${names[1]}: ${pair.b.reason}`]
      .filter(Boolean)
      .join("\n");
    row.addEventListener("click", () => {
      comparison.selected = pair;
      renderComparison();
      map.fitBounds(L.featureGroup([...lines.values()]).getBounds(), { padding: [30, 30] });
    });
    return row;
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.textContent = "No disagreements.";
    row.append(cell);
    rows.push(row);
  }
  el.pairTable.replaceChildren(header, ...rows);

  const selected = comparison.selected;
  if (selected) {
    const search = comparison.first.searches.find((other) => other.id === selected.item.search);
    drawItem(selected.item, search, {
      pick: selected.a.pick,
      second: selected.b.pick,
      representative: selected.item.representative,
      clickable: false,
    });
  } else {
    clusterLayer.clearLayers();
    contextLayer.clearLayers();
    lines = new Map();
  }
}

function kappa(pairs) {
  const n = pairs.length;
  if (!n) return null;
  const categories = ["Exact", "Equivalent", "Different"];
  const observed = pairs.filter(([x, y]) => x === y).length / n;
  const expected = categories.reduce(
    (sum, kind) =>
      sum + (pairs.filter(([x]) => x === kind).length / n) * (pairs.filter(([, y]) => y === kind).length / n),
    0,
  );
  return expected === 1 ? null : (observed - expected) / (1 - expected);
}

function formatKappa(value) {
  return value === null ? "–" : value.toFixed(2);
}

function exportComparisonCsv() {
  const { pairs, names, first } = comparison;
  const rows = pairs.map((pair) => {
    const [kindA, kindB] = pairKinds(pair);
    const search = first.searches.find((other) => other.id === pair.item.search) ?? {};
    return {
      set_id: first.set_id,
      search: search.label,
      cluster_rank: pair.item.cluster_rank,
      cluster_size: pair.item.size,
      representative_trajectory_id: pair.item.members[pair.item.representative].trajectory_id,
      [`${names[0]}_pick_trajectory_id`]: pair.item.members[pair.a.pick].trajectory_id,
      [`${names[0]}_outcome`]: kindA,
      [`${names[0]}_reason`]: pair.a.reason ?? "",
      [`${names[1]}_pick_trajectory_id`]: pair.item.members[pair.b.pick].trajectory_id,
      [`${names[1]}_outcome`]: kindB,
      [`${names[1]}_reason`]: pair.b.reason ?? "",
      same_pick: pairAgrees(pair),
      picks_average_m: pair.distance.average_m,
      picks_frechet_m: pair.distance.frechet_m,
    };
  });
  downloadCsv(`comparison_${slug(names[0])}_${slug(names[1])}_${first.set_id}.csv`, rows);
}

// ---------------------------------------------------------------- shared helpers

function renderLegend() {
  const entries = [[COLORS.subtrajectory, "Subtrajectories"]];
  if (tab === "compare") {
    const names = comparison?.names ?? ["First reviewer", "Second reviewer"];
    entries.push(
      [COLORS.pick, `${names[0]}'s pick`],
      [COLORS.second, `${names[1]}'s pick (dashed)`],
      [COLORS.representative, "Algorithm's representative"],
      [COLORS.same, "Two of them on the same line"],
    );
  } else if (tab === "review") {
    entries.push(
      [COLORS.pick, "Your pick"],
      [COLORS.representative, "Algorithm's representative"],
      [COLORS.same, "Both (same subtrajectory)"],
    );
  } else {
    entries.splice(0, 1, [COLORS.areaA, "Area A"], [COLORS.areaB, "Area B"]);
  }
  el.legend.replaceChildren(
    ...entries.map(([color, text]) => {
      const entry = document.createElement("span");
      const swatch = document.createElement("i");
      swatch.style.background = color;
      entry.append(swatch, text);
      return entry;
    }),
  );
}

function fillTable(table, rows) {
  table.replaceChildren(
    ...rows.map((cells, rowIndex) => {
      const row = document.createElement("tr");
      cells.forEach((text, cellIndex) => {
        const cell = document.createElement(rowIndex === 0 || cellIndex === 0 ? "th" : "td");
        cell.textContent = text;
        row.append(cell);
      });
      return row;
    }),
  );
}

function downloadCsv(name, rows) {
  if (!rows.length) return;
  const header = Object.keys(rows[0]);
  const table = [header, ...rows.map((row) => header.map((key) => row[key]))];
  download(name, table.map((row) => row.map(csvCell).join(",")).join("\n") + "\n", "text/csv");
}

function download(name, text, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

function csvCell(value) {
  const text = String(value ?? "");
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

async function request(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const answer = await response.json().catch(() => ({ error: `${response.status} ${response.statusText}` }));
  if (!response.ok) throw new Error(answer.error);
  return answer;
}

function shuffled(items) {
  const copy = [...items];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

function randomId() {
  return Math.random().toString(36).slice(2, 10);
}

function slug(text) {
  return (text || "unnamed").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "unnamed";
}

function median(values) {
  const sorted = values.filter((value) => typeof value === "number").sort((a, b) => a - b);
  if (!sorted.length) return 0;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function share(count, total) {
  return total ? `${count} (${percent(count / total)})` : "–";
}

function percent(value) {
  return `${Math.round(100 * value)}%`;
}

function metres(value) {
  return `${value.toFixed(1)} m`;
}

function setStatus(target, message, isError = false) {
  target.textContent = message;
  target.classList.toggle("error", isError);
}
