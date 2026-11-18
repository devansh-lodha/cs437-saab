#!/usr/bin/env python3
"""Unified test runner for the elevator system.

Replays every scenario in scenarios/ through the simulator, runs the rule checker
on the resulting logs, and verifies that the checker detects every bad log in tests/bad-logs/.

Usage:
    uv run elevator/run_tests.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure elevator package is resolvable
_elevator_dir = Path(__file__).resolve().parent
_repo_root = _elevator_dir.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
if str(_elevator_dir) not in sys.path:
    sys.path.insert(0, str(_elevator_dir))

from elevator.core.simulation import Simulation  # noqa: E402
from elevator.tests.check import check_log  # noqa: E402


def test_scenarios(scenarios_dir: Path) -> tuple[int, int]:
    """Replay all scenarios and verify with the rule checker."""
    passed = 0
    total = 0

    scenario_files = sorted(scenarios_dir.glob("*.json"))
    if not scenario_files:
        print(f"Warning: No scenarios found in {scenarios_dir}")
        return 0, 0

    print("=== Replaying Scenarios and Verifying Rules ===")
    for sc_path in scenario_files:
        total += 1
        with sc_path.open("r", encoding="utf-8") as f:
            sc_data = json.load(f)

        floors = int(sc_data["floors"])
        elevators = int(sc_data["elevators"])
        sim = Simulation(floors=floors, elevators=elevators)
        sim.load_scenario(sc_data)
        log_entries = sim.run()

        log_lines = [json.dumps(entry) for entry in log_entries]
        violations = check_log(sc_data, log_lines)

        if not violations:
            passed += 1
            desc = sc_data.get("description", "")
            desc_str = f" - {desc}" if desc else ""
            print(f"  PASS: {sc_path.name} ({len(log_lines)} events){desc_str}")
        else:
            print(f"  FAIL: {sc_path.name} encountered {len(violations)} violation(s):")
            for v in violations:
                print(f"    {v}")

    return passed, total


def test_bad_logs(bad_logs_dir: Path) -> tuple[int, int]:
    """Verify that the rule checker catches every hand-crafted bad log."""
    passed = 0
    total = 0

    print("\n=== Verifying Bad Logs are Caught ===")
    rule_dirs = sorted(
        [d for d in bad_logs_dir.iterdir() if d.is_dir() and d.name.startswith("rule")],
        key=lambda d: int(d.name.replace("rule", "")),
    )

    for r_dir in rule_dirs:
        total += 1
        expected_rule = int(r_dir.name.replace("rule", ""))
        sc_path = r_dir / "scenario.json"
        log_path = r_dir / "log.jsonl"

        if not sc_path.exists() or not log_path.exists():
            print(f"  FAIL: Missing scenario or log in {r_dir.name}")
            continue

        with sc_path.open("r", encoding="utf-8") as f:
            sc_data = json.load(f)
        with log_path.open("r", encoding="utf-8") as f:
            log_lines = f.readlines()

        violations = check_log(sc_data, log_lines)
        caught_expected = any(v.rule == expected_rule for v in violations)

        if caught_expected:
            passed += 1
            print(f"  PASS: {r_dir.name} correctly caught breaking Rule {expected_rule}")
        else:
            print(
                f"  FAIL: {r_dir.name} did not catch expected Rule {expected_rule}. "
                f"Found: {[v.rule for v in violations]}"
            )

    return passed, total


def test_dest_dispatch_unit() -> tuple[int, int]:
    """Verify destination dispatch behaviour: assign log, silent buttons, pickup and delivery."""
    print("\n=== Verifying Destination Dispatch Unit Tests ===")
    passed = 0
    total = 4

    sc = {
        "floors": 10,
        "elevators": 2,
        "events": [{"t": 5, "type": "dest", "from": 3, "to": 9}],
    }

    sim = Simulation(floors=10, elevators=2)
    sim.load_scenario(sc)
    log_entries = sim.run()
    log_lines = [json.dumps(e) for e in log_entries]

    # Test 1: assign event is in the log
    assign_events = [e for e in log_entries if e.get("event") == "assign"]
    if len(assign_events) == 1 and assign_events[0]["from"] == 3 and assign_events[0]["to"] == 9:
        passed += 1
        print("  PASS: assign event logged with correct from/to")
    else:
        print(f"  FAIL: expected one assign(from=3,to=9), got {assign_events}")

    # Test 2: no light_on / light_off events (nothing lights up)
    light_events = [e for e in log_entries if e.get("event") in ("light_on", "light_off")]
    if not light_events:
        passed += 1
        print("  PASS: no light_on/light_off events emitted for dest dispatch")
    else:
        print(f"  FAIL: unexpected light events: {light_events}")

    # Test 3: lift opens at from_floor=3 (pickup)
    pickup_opens = [
        e for e in log_entries
        if e.get("event") == "door_open" and e.get("floor") == 3
    ]
    if pickup_opens:
        passed += 1
        print("  PASS: lift opened at pickup floor 3")
    else:
        print("  FAIL: lift never opened at pickup floor 3")

    # Test 4: lift opens at to_floor=9 (delivery) AND checker passes
    delivery_opens = [
        e for e in log_entries
        if e.get("event") == "door_open" and e.get("floor") == 9
    ]
    violations = check_log(sc, log_lines)
    if delivery_opens and not violations:
        passed += 1
        print("  PASS: lift opened at delivery floor 9 with no rule violations")
    else:
        if not delivery_opens:
            print("  FAIL: lift never opened at delivery floor 9")
        if violations:
            print(f"  FAIL: rule violations: {[str(v) for v in violations]}")

    return passed, total



def main() -> int:
    """Run all test suites and exit with appropriate status code."""
    scenarios_dir = _elevator_dir / "scenarios"
    bad_logs_dir = _elevator_dir / "tests" / "bad-logs"

    sc_passed, sc_total = test_scenarios(scenarios_dir)
    bad_passed, bad_total = test_bad_logs(bad_logs_dir)
    dd_passed, dd_total = test_dest_dispatch_unit()

    print("\n=== Test Summary ===")
    print(f"Scenarios: {sc_passed}/{sc_total} passed")
    print(f"Bad logs caught: {bad_passed}/{bad_total} caught")
    print(f"Destination dispatch unit tests: {dd_passed}/{dd_total} passed")

    if (
        sc_passed == sc_total
        and bad_passed == bad_total
        and dd_passed == dd_total
        and sc_total > 0
        and bad_total > 0
    ):
        print("\nALL TESTS PASSED")
        return 0

    print("\nSOME TESTS FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
