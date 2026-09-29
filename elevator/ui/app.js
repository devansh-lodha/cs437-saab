/**
 * Elevator Simulation Dashboard Frontend
 */

let simulationData = null;
let currentEventIndex = 0;
let playbackTimer = null;
let isPlaying = false;
let currentSimTime = 0.0;
let speedFactor = 1.0;

// State tracking for rendering
let buildingState = {
  floors: 10,
  elevators: 2,
  cabins: [], // { floor: 0, dir: "idle", door: "closed", litButtons: Set() }
  hallCalls: new Map(), // "floor_dir" -> bool
};

// DOM references
const dom = {
  scenarioSelect: document.getElementById("scenario-select"),
  btnPlay: document.getElementById("btn-load-play"),
  btnPause: document.getElementById("btn-pause"),
  btnStep: document.getElementById("btn-step"),
  btnReset: document.getElementById("btn-reset"),
  speedSelect: document.getElementById("speed-select"),
  clockVal: document.getElementById("clock-val"),
  simStatus: document.getElementById("sim-status"),
  metricFloors: document.getElementById("metric-floors"),
  metricLifts: document.getElementById("metric-lifts"),
  metricEvents: document.getElementById("metric-events"),
  metricAvgWait: document.getElementById("metric-avg-wait"),
  metricMaxWait: document.getElementById("metric-max-wait"),
  buildingContainer: document.getElementById("building-container"),
  carPanelsContainer: document.getElementById("car-panels-container"),
  logFeed: document.getElementById("log-feed"),
  logCounter: document.getElementById("log-counter"),
};

// Initialize
window.addEventListener("DOMContentLoaded", async () => {
  setupEventListeners();
  await loadScenarioList();
});

function setupEventListeners() {
  dom.scenarioSelect.addEventListener("change", () => loadSelectedScenario());
  dom.btnPlay.addEventListener("click", () => startPlayback());
  dom.btnPause.addEventListener("click", () => pausePlayback());
  dom.btnStep.addEventListener("click", () => stepPlayback());
  dom.btnReset.addEventListener("click", () => resetSimulation());
  dom.speedSelect.addEventListener("change", (e) => {
    speedFactor = parseFloat(e.target.value);
    if (isPlaying) {
      pausePlayback();
      startPlayback();
    }
  });
}

async function loadScenarioList() {
  try {
    const res = await fetch("/api/scenarios");
    const scenarios = await res.json();
    dom.scenarioSelect.innerHTML = "";

    scenarios.forEach((sc) => {
      const opt = document.createElement("option");
      opt.value = sc.filename;
      opt.textContent = `${sc.filename} (${sc.floors} fl, ${sc.elevators} lifts) - ${sc.description}`;
      dom.scenarioSelect.appendChild(opt);
    });

    if (scenarios.length > 0) {
      dom.scenarioSelect.value = scenarios[0].filename;
      await loadSelectedScenario();
    }
  } catch (err) {
    console.error("Failed to load scenario list:", err);
  }
}

async function loadSelectedScenario() {
  const filename = dom.scenarioSelect.value;
  if (!filename) return;

  pausePlayback();
  dom.simStatus.textContent = "Loading...";
  dom.simStatus.className = "status-badge";

  try {
    const res = await fetch(`/api/scenario/${filename}`);
    const scenarioData = await res.json();

    // Run simulation via API
    const simRes = await fetch("/api/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(scenarioData),
    });
    simulationData = await simRes.json();

    if (!simulationData.success) {
      alert("Simulation error: " + simulationData.error);
      return;
    }

    // Update metrics
    dom.metricFloors.textContent = simulationData.floors;
    dom.metricLifts.textContent = simulationData.elevators;
    dom.metricEvents.textContent = simulationData.logs.length;
    dom.metricAvgWait.textContent = simulationData.metrics.avg_wait_time + "s";
    dom.metricMaxWait.textContent = simulationData.metrics.max_wait_time + "s";

    resetSimulation();
  } catch (err) {
    console.error("Error loading scenario:", err);
  }
}

function resetSimulation() {
  pausePlayback();
  currentEventIndex = 0;
  currentSimTime = 0.0;
  dom.clockVal.textContent = "0.0s";
  dom.logFeed.innerHTML = "";
  dom.logCounter.textContent = "0 events";

  dom.simStatus.textContent = "Ready";
  dom.simStatus.className = "status-badge";
  dom.btnPlay.disabled = false;
  dom.btnPause.disabled = true;
  dom.btnStep.disabled = false;

  if (!simulationData) return;

  // Initialize building state
  buildingState.floors = simulationData.floors;
  buildingState.lowest = simulationData.lowest || 0;
  buildingState.elevators = simulationData.elevators;
  buildingState.cabins = [];
  for (let i = 0; i < simulationData.elevators; i++) {
    buildingState.cabins.push({
      floor: 0,
      dir: "idle",
      door: "closed",
      litButtons: new Set(),
    });
  }
  buildingState.hallCalls.clear();

  renderBuilding();
  renderCarPanels();
}

function renderBuilding() {
  const { floors, elevators } = buildingState;
  const lowest = buildingState.lowest || 0;
  const top = lowest + floors - 1;
  dom.buildingContainer.innerHTML = "";

  // Render from top floor down to lowest floor
  for (let f = top; f >= lowest; f--) {
    const row = document.createElement("div");
    row.className = "floor-row";
    row.id = `floor-row-${f}`;

    // Floor label and outside call buttons
    const labelCell = document.createElement("div");
    labelCell.className = "floor-label-cell";

    const labelText = document.createElement("span");
    let labelStr = `${f}`;
    if (f === 0) labelStr += " (Ground)";
    else if (f === top) labelStr += " (Top)";
    else if (f === lowest) labelStr += " (Lowest)";
    labelText.textContent = labelStr;
    labelCell.appendChild(labelText);

    const hallButtons = document.createElement("div");
    hallButtons.className = "hall-buttons";

    if (f < top) {
      const btnUp = document.createElement("div");
      btnUp.className = "btn-hall";
      btnUp.id = `hall-call-${f}-up`;
      btnUp.textContent = "▲";
      hallButtons.appendChild(btnUp);
    }

    if (f > lowest) {
      const btnDown = document.createElement("div");
      btnDown.className = "btn-hall";
      btnDown.id = `hall-call-${f}-down`;
      btnDown.textContent = "▼";
      hallButtons.appendChild(btnDown);
    }

    labelCell.appendChild(hallButtons);
    row.appendChild(labelCell);

    // Shaft cells for each elevator
    for (let e = 0; e < elevators; e++) {
      const shaftCell = document.createElement("div");
      shaftCell.className = "shaft-cell";
      shaftCell.id = `shaft-${e}-floor-${f}`;
      row.appendChild(shaftCell);
    }

    dom.buildingContainer.appendChild(row);
  }

  updateCabinDOM();
}

function renderCarPanels() {
  const { floors, elevators } = buildingState;
  const lowest = buildingState.lowest || 0;
  const top = lowest + floors - 1;
  dom.carPanelsContainer.innerHTML = "";

  for (let e = 0; e < elevators; e++) {
    const card = document.createElement("div");
    card.className = "car-panel-card";
    card.id = `car-panel-${e}`;

    const title = document.createElement("div");
    title.className = "car-panel-title";
    title.innerHTML = `<span>Lift ${e}</span><span id="car-status-${e}">Fl 0 (idle)</span>`;
    card.appendChild(title);

    const grid = document.createElement("div");
    grid.className = "car-buttons-grid";

    for (let f = lowest; f <= top; f++) {
      const btn = document.createElement("div");
      btn.className = "car-btn";
      btn.id = `car-btn-${e}-${f}`;
      btn.textContent = `${f}`;
      grid.appendChild(btn);
    }

    card.appendChild(grid);
    dom.carPanelsContainer.appendChild(card);
  }
}

function updateCabinDOM() {
  const lowest = buildingState.lowest || 0;
  const top = lowest + buildingState.floors - 1;

  // Clear any existing cabins
  document.querySelectorAll(".cabin").forEach((el) => el.remove());

  buildingState.cabins.forEach((cabin, e) => {
    const targetCell = document.getElementById(`shaft-${e}-floor-${cabin.floor}`);
    if (!targetCell) return;

    const cabinEl = document.createElement("div");
    cabinEl.className = `cabin ${cabin.door === "open" ? "door-open" : ""}`;
    cabinEl.id = `cabin-${e}`;

    const dirSymbol = cabin.dir === "up" ? "▲ UP" : cabin.dir === "down" ? "▼ DN" : "● IDLE";
    const dirClass = cabin.dir;

    cabinEl.innerHTML = `
      <div class="cabin-header">
        <span>L${e}</span>
        <span class="cabin-dir ${dirClass}">${dirSymbol}</span>
      </div>
      <div class="cabin-doors-visual">
        <div class="door-leaf left"></div>
        <div class="door-leaf right"></div>
      </div>
    `;

    targetCell.appendChild(cabinEl);

    // Update inside car panel status
    const carStatus = document.getElementById(`car-status-${e}`);
    if (carStatus) {
      carStatus.textContent = `Fl ${cabin.floor} (${cabin.dir}, ${cabin.door})`;
    }
  });

  // Update hall buttons
  for (let f = lowest; f <= top; f++) {
    const upBtn = document.getElementById(`hall-call-${f}-up`);
    if (upBtn) {
      if (buildingState.hallCalls.get(`${f}_up`)) {
        upBtn.classList.add("lit");
      } else {
        upBtn.classList.remove("lit");
      }
    }

    const downBtn = document.getElementById(`hall-call-${f}-down`);
    if (downBtn) {
      if (buildingState.hallCalls.get(`${f}_down`)) {
        downBtn.classList.add("lit");
      } else {
        downBtn.classList.remove("lit");
      }
    }
  }

  // Update car buttons
  buildingState.cabins.forEach((cabin, e) => {
    for (let f = lowest; f <= top; f++) {
      const btn = document.getElementById(`car-btn-${e}-${f}`);
      if (btn) {
        if (cabin.litButtons.has(f)) {
          btn.classList.add("lit");
        } else {
          btn.classList.remove("lit");
        }
      }
    }
  });
}

function applyEvent(ev) {
  currentSimTime = ev.t;
  dom.clockVal.textContent = `${ev.t.toFixed(1)}s`;

  if (ev.event === "arrive") {
    const cabin = buildingState.cabins[ev.elevator];
    cabin.floor = ev.floor;
    cabin.dir = ev.dir;
  } else if (ev.event === "door_open") {
    const cabin = buildingState.cabins[ev.elevator];
    cabin.floor = ev.floor;
    cabin.dir = ev.dir;
    cabin.door = "open";
  } else if (ev.event === "door_close") {
    const cabin = buildingState.cabins[ev.elevator];
    cabin.floor = ev.floor;
    cabin.dir = ev.dir;
    cabin.door = "closed";
  } else if (ev.event === "light_on") {
    if (ev.button === "call") {
      buildingState.hallCalls.set(`${ev.floor}_${ev.dir}`, true);
    } else if (ev.button === "press") {
      buildingState.cabins[ev.elevator].litButtons.add(ev.floor);
    }
  } else if (ev.event === "light_off") {
    if (ev.button === "call") {
      buildingState.hallCalls.set(`${ev.floor}_${ev.dir}`, false);
    } else if (ev.button === "press") {
      buildingState.cabins[ev.elevator].litButtons.delete(ev.floor);
    }
  }

  updateCabinDOM();
  appendLogRow(ev);
}

function appendLogRow(ev) {
  const row = document.createElement("div");
  row.className = `log-row ${ev.event}`;

  const timeSpan = document.createElement("span");
  timeSpan.className = "log-time";
  timeSpan.textContent = `t=${ev.t}s`;

  const tagSpan = document.createElement("span");
  tagSpan.className = "log-event-tag";
  tagSpan.textContent = ev.event;

  const descSpan = document.createElement("span");
  descSpan.className = "log-desc";

  if (ev.event === "arrive" || ev.event === "door_open" || ev.event === "door_close") {
    descSpan.textContent = `Lift ${ev.elevator} @ Fl ${ev.floor} (leaving ${ev.dir})`;
  } else if (ev.event === "light_on" || ev.event === "light_off") {
    if (ev.button === "call") {
      descSpan.textContent = `Call button Fl ${ev.floor} ${ev.dir}`;
    } else {
      descSpan.textContent = `Car button Lift ${ev.elevator} Fl ${ev.floor}`;
    }
  }

  row.appendChild(timeSpan);
  row.appendChild(tagSpan);
  row.appendChild(descSpan);

  dom.logFeed.prepend(row);
  dom.logCounter.textContent = `${currentEventIndex + 1} / ${simulationData.logs.length} events`;
}

function stepPlayback() {
  if (!simulationData || currentEventIndex >= simulationData.logs.length) {
    pausePlayback();
    dom.simStatus.textContent = "Finished";
    dom.simStatus.className = "status-badge finished";
    return;
  }

  const ev = simulationData.logs[currentEventIndex];
  applyEvent(ev);
  currentEventIndex++;

  if (currentEventIndex >= simulationData.logs.length) {
    pausePlayback();
    dom.simStatus.textContent = "Finished";
    dom.simStatus.className = "status-badge finished";
    dom.btnPlay.disabled = true;
    dom.btnStep.disabled = true;
  }
}

function startPlayback() {
  if (!simulationData) return;
  if (currentEventIndex >= simulationData.logs.length) {
    resetSimulation();
  }

  isPlaying = true;
  dom.simStatus.textContent = "Running";
  dom.simStatus.className = "status-badge running";
  dom.btnPlay.disabled = true;
  dom.btnPause.disabled = false;
  dom.btnStep.disabled = false;

  scheduleNextEvent();
}

function scheduleNextEvent() {
  if (!isPlaying) return;

  if (currentEventIndex >= simulationData.logs.length) {
    stepPlayback();
    return;
  }

  const currentEv = simulationData.logs[currentEventIndex];
  const nextTime = currentEv.t;
  const timeDelta = Math.max(0.05, nextTime - currentSimTime);

  const delayMs = (timeDelta * 1000) / speedFactor;

  playbackTimer = setTimeout(() => {
    stepPlayback();
    scheduleNextEvent();
  }, Math.min(delayMs, 1000));
}

function pausePlayback() {
  isPlaying = false;
  if (playbackTimer) {
    clearTimeout(playbackTimer);
    playbackTimer = null;
  }
  dom.simStatus.textContent = "Paused";
  dom.simStatus.className = "status-badge paused";
  dom.btnPlay.disabled = false;
  dom.btnPause.disabled = true;
  dom.btnStep.disabled = false;
}
