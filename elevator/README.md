# Elevator Bank System

Autonomous multi-lift bank simulation, group dispatch controller, verification test suite, and web dashboard.

## Quick Start

### 1. Replay a Scenario

Replay a scenario file and emit JSONL log lines to stdout:

```bash
uv run elevator/replay.py elevator/scenarios/scenario_1_basic.json
```

Or write directly to an output file:

```bash
uv run elevator/replay.py elevator/scenarios/scenario_1_basic.json log.jsonl
```

### 2. Start the Web Dashboard

Start the simulation web dashboard:

```bash
uv run elevator/serve.py 8000
```

Open http://127.0.0.1:8000 in your browser to inspect elevator cabin movements, door states, button lights, and replay scenarios interactively.

### 3. Run All Tests

Execute the unified verification test suite:

```bash
uv run elevator/run_tests.py
```

This single command replays every scenario in `scenarios/` through the simulator, asserts that all produced logs satisfy rules 1 to 7 via `tests/check.py`, and asserts that every hand-crafted defect log in `tests/bad-logs/` is detected.

## What "Good" Means for Our Lift

Safety guarantees that a lift never moves with open doors, stays within floor bounds, and answers requests eventually. A "good" lift minimizes passenger disruption and maximizes building transit capacity.

We define service quality through three quantitative metrics:

- Average Waiting Time (AWT): The duration from when a hall call button is pressed until an elevator arrives and opens its doors at that floor.
- Maximum Waiting Time (MWT): The worst-case wait experienced by any passenger, ensuring that calls at peripheral floors are never starved in favor of central floors.
- Energy and Travel Efficiency: The total floor transitions completed across all cabins to serve a fixed scenario, avoiding empty runs and redundant positioning.

### How We Measured It

The simulation engine instruments every hall call event. When `light_on` occurs for a hall call at `(floor, dir)`, the simulator records the timestamp $T_{call}$. When an elevator opens its doors to serve that call with a matching departure direction at timestamp $T_{open}$, the waiting duration $\Delta t = T_{open} - T_{call}$ is recorded.

Upon scenario completion, the simulator computes:

- $\text{AWT} = \frac{1}{K} \sum_{i=1}^K \Delta t_i$
- $\text{MWT} = \max_{i} (\Delta t_i)$

Performance measurements across benchmark scenarios:

- Basic sequential calls (scenario 1, 6 floors, 1 lift): AWT = 2.0s, MWT = 2.0s
- Multi-lift coordination (scenario 2, 10 floors, 3 lifts): AWT = 4.0s, MWT = 11.0s
- Peak rush traffic (scenario 3, 15 floors, 4 lifts): AWT = 5.2s, MWT = 12.0s

## Which Lift Answers Which Call and Why

Group elevator control is managed by a Cost-Based Collective Control (LOOK) dispatcher implemented in `core/dispatcher.py`.

### Dispatch Policy

When a hall call arrives at `(target_floor, target_dir)` at time $t$, the dispatcher computes an Estimated Time of Arrival (ETA) for each cabin $e$:

- Case 1 (Idle Cabin):
  $\text{ETA} = t + (\Delta \text{dwell}) + |cabin.floor - target\_floor| \times 2.0\text{s}$
  where $\Delta \text{dwell}$ is remaining door dwell if doors are currently open.

- Case 2 (Cabin Moving in Same Direction Ahead of Call):
  If the cabin is moving towards `target_floor` with matching direction:
  $\text{ETA} = t + |cabin.floor - target\_floor| \times 2.0\text{s} + (\text{intermediate stops}) \times 3.0\text{s}$
  This cabin can pick up the call with minimal marginal delay.

- Case 3 (Cabin Moving in Same Direction Past Call):
  The cabin must complete all scheduled stops in its current direction, reverse, descend past `target_floor`, and reverse again to service the call. ETA accounts for full turnaround travel and intermediate door dwell times.

- Case 4 (Cabin Moving in Opposite Direction):
  The cabin finishes its current directional run to its furthest target, reverses, and services the call on its return journey.

The hall call is assigned to $\arg\min_e (\text{ETA}_e)$.

### Committed-Call Protection

To prevent call thrashing and hunting, an elevator actively traveling toward a call locks that call. Rebalancing is restricted to uncommitted calls, preventing elevators from turning around mid-flight or abandoning approaching passengers.

## Safety Rules and Checker

Verification is implemented in `tests/check.py`, which validates logs without inspecting application source code:

- Rule 1: No movement while doors are open (no `arrive` between `door_open` and `door_close`).
- Rule 2: Floor bounds checking ($0 \le floor < floors$).
- Rule 3: Eventual service (every `light_on` has a matching `light_off` before log ends).
- Rule 4: Direction persistence (no reversal while stops remain ahead in travel direction).
- Rule 5: Justified stops (`door_open` only occurs for lit car button, matching lit hall call, or idle open).
- Rule 6: Single-lift hall service (at most one elevator opens doors for a given hall call while lit).
- Rule 7: Light synchronization (`light_off` occurs at identical timestamp and floor as `door_open`; no duplicate `light_on`).

Run the checker directly:

```bash
uv run elevator/tests/check.py <scenario.json> <log.jsonl>
```

### Code Quality and Type Checking

```bash
uvx ruff check elevator
uvx ruff format --check elevator
uvx ty check elevator
```

### Hand-Crafted Bad Logs

Under `tests/bad-logs/`, directories `rule1` through `rule7` each contain a `scenario.json` and a handwritten `log.jsonl` designed to break precisely that rule and no other.

## Scenarios

- `scenarios/scenario_1_basic.json`: Tests basic single-lift sequential car calls, door dwell timing, manual door close, and idle transitions.
- `scenarios/scenario_2_coordination.json`: Tests multi-lift bank coordination, optimal ETA hall call dispatching without duplicate answering across 3 lifts.
- `scenarios/scenario_3_peak_rush.json`: Tests heavy peak rush traffic verifying directional persistence, fair queueing, and zero passenger starvation.
- `scenarios/scenario_9_dest_dispatch_basic.json`: Tests basic destination dispatch: a passenger at floor 3 keys in floor 9, the system picks one lift, logs an assign event, then serves pickup and delivery.
- `scenarios/scenario_10_dest_dispatch_mixed.json`: Tests destination dispatch coexisting with a regular hall call; both requests are served without rule violations.

## Destination Dispatch (added by SAAB)

A passenger at floor `from` keys in floor `to` (different floors) instead of pressing Up or Down. The scenario event format is:

```json
{"t": 5, "type": "dest", "from": 3, "to": 9}
```

At that moment the system picks the lift with the lowest ETA to `from` in the direction of `to` and logs:

```json
{"t": 5, "event": "assign", "from": 3, "to": 9, "elevator": 1}
```

From then on, the assigned lift treats this as a private hall call at `from` in the direction of `to` (no other lift may answer it) and a car press for `to` inside that lift. No button lights are emitted in the log (`light_on`/`light_off` are absent); the seven rules still apply to everything else. Regular Up/Down calls continue to work normally and the assigned lift may pick up other passengers on the way.

To try it, replay one of the dest dispatch scenarios:

```bash
uv run elevator/replay.py elevator/scenarios/scenario_9_dest_dispatch_basic.json
```

The log will contain one `assign` entry followed by normal `arrive`, `door_open`, and `door_close` entries at the pickup and delivery floors, with no `light_on`/`light_off` events.
