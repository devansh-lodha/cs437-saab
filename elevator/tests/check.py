#!/usr/bin/env python3
"""Rule checker for elevator simulation logs.

Validates that a simulation log adheres to all seven safety and operational rules
defined in the specification for a given scenario.

Usage:
    uv run elevator/tests/check.py <scenario.json> <log.jsonl>
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class Violation:
    """Record of a rule violation."""

    rule: int
    t: float
    line_number: int
    line_text: str
    message: str

    def __str__(self) -> str:
        return (
            f"Rule {self.rule} broken at t={self.t} (line {self.line_number}): "
            f"{self.message}\n  Line: {self.line_text}"
        )


def check_log(scenario_data: dict[str, Any], log_lines: list[str]) -> list[Violation]:
    """Check a simulation log against scenario constraints and the seven safety rules.

    Returns a list of all detected RuleViolations.
    """
    violations: list[Violation] = []
    floors: int = int(scenario_data["floors"])
    num_elevators: int = int(scenario_data["elevators"])

    # Parse log entries with line numbers
    parsed_entries: list[tuple[int, str, dict[str, Any]]] = []
    for line_idx, raw_line in enumerate(log_lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
            parsed_entries.append((line_idx, line, entry))
        except json.JSONDecodeError as err:
            violations.append(
                Violation(
                    rule=0,
                    t=0.0,
                    line_number=line_idx,
                    line_text=line,
                    message=f"Malformed JSON: {err}",
                )
            )
            return violations

    # Pre-index door_open events by timestamp to synchronize with light_off
    # door_opens_at_t: (t, elevator) -> set of (floor, dir)
    door_opens_by_time_and_lift: dict[tuple[float, int], set[tuple[int, str]]] = {}
    # door_opens_by_time_and_floor: (t, floor) -> set of (elevator, dir)
    door_opens_by_time_and_floor: dict[tuple[float, int], set[tuple[int, str]]] = {}

    for line_idx, line_str, entry in parsed_entries:
        t = float(entry.get("t", 0.0))
        event = entry.get("event")
        if event == "door_open":
            elev = int(entry["elevator"])
            flr = int(entry["floor"])
            direction = str(entry["dir"])
            door_opens_by_time_and_lift.setdefault((t, elev), set()).add((flr, direction))
            door_opens_by_time_and_floor.setdefault((t, flr), set()).add((elev, direction))

    # Pre-parse destination dispatch assignments: (floor, direction) -> set of elevator_ids
    # and dest car stops: (elevator_id, to_floor)
    # These are exempted from Rule 5 (door open without lit button/call) since "nothing lights up"
    dest_pickup_floors: dict[tuple[int, str], set[int]] = {}  # (from, dir) -> {elev_id}
    dest_car_floors: set[tuple[int, int]] = set()  # (elevator_id, to_floor)
    for line_idx, line_str, entry in parsed_entries:
        if entry.get("event") == "assign":
            from_f = int(entry["from"])
            to_f = int(entry["to"])
            elev = int(entry["elevator"])
            direction = "up" if to_f > from_f else "down"
            dest_pickup_floors.setdefault((from_f, direction), set()).add(elev)
            dest_car_floors.add((elev, to_f))

    # State tracking
    # doors_open: elevator_id -> bool
    doors_open: dict[int, bool] = {i: False for i in range(num_elevators)}
    # last_dir: elevator_id -> direction string ("up", "down", "idle")
    elevator_dir: dict[int, str] = {i: "idle" for i in range(num_elevators)}
    # current_floor: elevator_id -> int
    elevator_floor: dict[int, int] = {i: 0 for i in range(num_elevators)}

    # Lit button tracking
    # lit_car_buttons: set of (elevator_id, floor)
    lit_car_buttons: set[tuple[int, int]] = set()
    # lit_hall_calls: set of (floor, dir)
    lit_hall_calls: set[tuple[int, str]] = set()

    # Track which elevators answered which call while lit: (floor, dir) -> set of elevator_ids
    call_answering_elevators: dict[tuple[int, str], set[int]] = {}

    for line_idx, line_str, entry in parsed_entries:
        t = float(entry.get("t", 0.0))
        event = entry.get("event")

        # --- Rule 2: Every floor in the log is between 0 and top floor ---
        if "floor" in entry:
            flr = int(entry["floor"])
            if flr < 0 or flr >= floors:
                violations.append(
                    Violation(
                        rule=2,
                        t=t,
                        line_number=line_idx,
                        line_text=line_str,
                        message=f"Floor {flr} out of bounds [0, {floors - 1}]",
                    )
                )

        if "elevator" in entry:
            elev = int(entry["elevator"])
            if elev < 0 or elev >= num_elevators:
                violations.append(
                    Violation(
                        rule=2,
                        t=t,
                        line_number=line_idx,
                        line_text=line_str,
                        message=f"Elevator {elev} out of bounds [0, {num_elevators - 1}]",
                    )
                )

        # --- Button Light Events ---
        if event == "light_on":
            button_type = entry.get("button")
            if button_type == "press":
                elev = int(entry["elevator"])
                flr = int(entry["floor"])
                key = (elev, flr)
                # Rule 7: no lit button gets a second light_on
                if key in lit_car_buttons:
                    violations.append(
                        Violation(
                            rule=7,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=f"Car button for elevator {elev} floor {flr} is already lit",
                        )
                    )
                lit_car_buttons.add(key)

            elif button_type == "call":
                flr = int(entry["floor"])
                direction = str(entry["dir"])
                call_key = (flr, direction)
                # Rule 7: no lit button gets a second light_on
                if call_key in lit_hall_calls:
                    violations.append(
                        Violation(
                            rule=7,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"Hall call button at floor {flr} dir {direction} is already lit"
                            ),
                        )
                    )
                lit_hall_calls.add(call_key)
                call_answering_elevators[call_key] = set()

        elif event == "light_off":
            button_type = entry.get("button")
            if button_type == "press":
                elev = int(entry["elevator"])
                flr = int(entry["floor"])
                key = (elev, flr)
                # Rule 7: A light_off for a floor button comes with that lift's door_open
                # at that floor at the same time
                matching_opens = door_opens_by_time_and_lift.get((t, elev), set())
                valid_open = any(open_flr == flr for open_flr, _ in matching_opens)
                if not valid_open or key not in lit_car_buttons:
                    violations.append(
                        Violation(
                            rule=7,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"light_off for car button (elevator {elev}, floor {flr}) "
                                f"without matching door_open at t={t} or button was not lit"
                            ),
                        )
                    )
                lit_car_buttons.discard(key)

            elif button_type == "call":
                flr = int(entry["floor"])
                direction = str(entry["dir"])
                call_key = (flr, direction)
                # Rule 7: for a call button, with some lift's door_open
                # at that floor leaving in that direction
                matching_floor_opens = door_opens_by_time_and_floor.get((t, flr), set())
                valid_open = any(open_dir == direction for _, open_dir in matching_floor_opens)
                if not valid_open or call_key not in lit_hall_calls:
                    violations.append(
                        Violation(
                            rule=7,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"light_off for hall call (floor {flr}, dir {direction}) "
                                f"without matching door_open leaving in {direction} at t={t} "
                                f"or call was not lit"
                            ),
                        )
                    )
                lit_hall_calls.discard(call_key)

        # --- Movement and Door Events ---
        elif event == "arrive":
            elev = int(entry["elevator"])
            flr = int(entry["floor"])
            direction = str(entry["dir"])
            old_floor = elevator_floor[elev]
            old_dir = elevator_dir[elev]

            # Rule 1: Between door_open and next door_close, no arrive at another floor
            if doors_open[elev]:
                violations.append(
                    Violation(
                        rule=1,
                        t=t,
                        line_number=line_idx,
                        line_text=line_str,
                        message=f"Elevator {elev} arrived at floor {flr} while doors were open",
                    )
                )

            # Check Rule 4: direction reversal
            motion_dir = "up" if flr > old_floor else ("down" if flr < old_floor else old_dir)
            incoming_dir = old_dir if old_dir in ("up", "down") else motion_dir

            if incoming_dir == "up" and direction == "down":
                # Check for lit buttons or calls above
                car_above = [f for e, f in lit_car_buttons if e == elev and f > flr]
                if car_above:
                    violations.append(
                        Violation(
                            rule=4,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"Elevator {elev} reversed from up to down at floor {flr} "
                                f"with lit car buttons above: {car_above}"
                            ),
                        )
                    )
                if num_elevators == 1:
                    calls_above = [f for f, _ in lit_hall_calls if f > flr]
                    if calls_above:
                        violations.append(
                            Violation(
                                rule=4,
                                t=t,
                                line_number=line_idx,
                                line_text=line_str,
                                message=(
                                    f"Elevator {elev} reversed from up to down at floor {flr} "
                                    f"with lit calls above: {calls_above}"
                                ),
                            )
                        )
            elif incoming_dir == "down" and direction == "up":
                car_below = [f for e, f in lit_car_buttons if e == elev and f < flr]
                if car_below:
                    violations.append(
                        Violation(
                            rule=4,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"Elevator {elev} reversed from down to up at floor {flr} "
                                f"with lit car buttons below: {car_below}"
                            ),
                        )
                    )
                if num_elevators == 1:
                    calls_below = [f for f, _ in lit_hall_calls if f < flr]
                    if calls_below:
                        violations.append(
                            Violation(
                                rule=4,
                                t=t,
                                line_number=line_idx,
                                line_text=line_str,
                                message=(
                                    f"Elevator {elev} reversed from down to up at floor {flr} "
                                    f"with lit calls below: {calls_below}"
                                ),
                            )
                        )

            elevator_dir[elev] = direction
            elevator_floor[elev] = flr

        elif event == "door_open":
            elev = int(entry["elevator"])
            flr = int(entry["floor"])
            direction = str(entry["dir"])

            # Check Rule 4 on door_open direction changes as well
            old_dir = elevator_dir[elev]
            if old_dir == "up" and direction == "down":
                car_above = [f for e, f in lit_car_buttons if e == elev and f > flr]
                if car_above:
                    violations.append(
                        Violation(
                            rule=4,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"Elevator {elev} changed dir to down at floor {flr} "
                                f"with lit car buttons above: {car_above}"
                            ),
                        )
                    )
                if num_elevators == 1:
                    calls_above = [f for f, _ in lit_hall_calls if f > flr]
                    if calls_above:
                        violations.append(
                            Violation(
                                rule=4,
                                t=t,
                                line_number=line_idx,
                                line_text=line_str,
                                message=(
                                    f"Elevator {elev} changed dir to down at floor {flr} "
                                    f"with lit calls above: {calls_above}"
                                ),
                            )
                        )
            elif old_dir == "down" and direction == "up":
                car_below = [f for e, f in lit_car_buttons if e == elev and f < flr]
                if car_below:
                    violations.append(
                        Violation(
                            rule=4,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"Elevator {elev} changed dir to up at floor {flr} "
                                f"with lit car buttons below: {car_below}"
                            ),
                        )
                    )
                if num_elevators == 1:
                    calls_below = [f for f, _ in lit_hall_calls if f < flr]
                    if calls_below:
                        violations.append(
                            Violation(
                                rule=4,
                                t=t,
                                line_number=line_idx,
                                line_text=line_str,
                                message=(
                                    f"Elevator {elev} changed dir to up at floor {flr} "
                                    f"with lit calls below: {calls_below}"
                                ),
                            )
                        )

            # Rule 5: Every door_open is at a floor that lift had a lit button for,
            # or where a call was lit in the direction it is leaving (or it was idle),
            # or it is serving a destination-dispatch pickup or delivery.
            has_lit_car_button = (elev, flr) in lit_car_buttons
            has_matching_call = (flr, direction) in lit_hall_calls
            is_idle = direction == "idle"
            is_dest_pickup = elev in dest_pickup_floors.get((flr, direction), set())
            is_dest_delivery = (elev, flr) in dest_car_floors

            if not (has_lit_car_button or has_matching_call or is_idle or is_dest_pickup or is_dest_delivery):
                violations.append(
                    Violation(
                        rule=5,
                        t=t,
                        line_number=line_idx,
                        line_text=line_str,
                        message=(
                            f"Elevator {elev} opened door at floor {flr} leaving in {direction} "
                            f"without a lit car button, matching lit call, or being idle"
                        ),
                    )
                )

            # Rule 6: For each call, at most one lift opens its door at that floor,
            # in that direction, while the call is lit.
            if has_matching_call:
                call_key = (flr, direction)
                responders = call_answering_elevators.setdefault(call_key, set())
                responders.add(elev)
                if len(responders) > 1:
                    violations.append(
                        Violation(
                            rule=6,
                            t=t,
                            line_number=line_idx,
                            line_text=line_str,
                            message=(
                                f"Multiple elevators {sorted(responders)} answered call "
                                f"at floor {flr} dir {direction} while lit"
                            ),
                        )
                    )

            doors_open[elev] = True
            elevator_dir[elev] = direction
            elevator_floor[elev] = flr

        elif event == "door_close":
            elev = int(entry["elevator"])
            flr = int(entry["floor"])
            direction = str(entry["dir"])
            doors_open[elev] = False
            elevator_dir[elev] = direction
            elevator_floor[elev] = flr

    # --- Rule 3: Every light_on has a matching light_off before log ends ---
    if lit_car_buttons:
        violations.append(
            Violation(
                rule=3,
                t=parsed_entries[-1][2].get("t", 0.0) if parsed_entries else 0.0,
                line_number=len(parsed_entries),
                line_text="[End of log]",
                message=f"Lit car buttons not served before log ended: {sorted(lit_car_buttons)}",
            )
        )

    if lit_hall_calls:
        violations.append(
            Violation(
                rule=3,
                t=parsed_entries[-1][2].get("t", 0.0) if parsed_entries else 0.0,
                line_number=len(parsed_entries),
                line_text="[End of log]",
                message=f"Lit hall calls not served before log ended: {sorted(lit_hall_calls)}",
            )
        )

    return violations


def main() -> int:
    """CLI entry point for checking scenario and log."""
    if len(sys.argv) != 3:
        print("Usage: python -m elevator.tests.check <scenario.json> <log.jsonl>", file=sys.stderr)
        return 2

    scenario_path = Path(sys.argv[1])
    log_path = Path(sys.argv[2])

    if not scenario_path.exists():
        print(f"Error: Scenario file {scenario_path} not found", file=sys.stderr)
        return 2
    if not log_path.exists():
        print(f"Error: Log file {log_path} not found", file=sys.stderr)
        return 2

    with scenario_path.open("r", encoding="utf-8") as f:
        scenario_data = json.load(f)

    with log_path.open("r", encoding="utf-8") as f:
        log_lines = f.readlines()

    violations = check_log(scenario_data, log_lines)

    if not violations:
        print(f"OK: Log {log_path.name} satisfies all rules for {scenario_path.name}")
        return 0

    print(
        f"FAILED: Found {len(violations)} rule violation(s) in {log_path.name}:",
        file=sys.stderr,
    )
    for v in violations:
        print(f"  {v}", file=sys.stderr)

    return 1


if __name__ == "__main__":
    sys.exit(main())
