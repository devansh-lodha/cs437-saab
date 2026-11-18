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
        lowest = int(sc_data.get("lowest", 0))
        elevators = int(sc_data["elevators"])
        sim = Simulation(floors=floors, elevators=elevators, lowest=lowest)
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


def test_basement_unit() -> tuple[int, int]:
    """Explicitly verify basement floor bounds, starting floor, and out-of-bounds rule checks."""
    print("\n=== Verifying Basement Unit Tests ===")
    passed = 0
    total = 3

    # Test 1: Elevator Cabin initializes at ground floor 0 and respects lowest/top floors
    sim = Simulation(floors=10, elevators=1, lowest=-2)
    if sim.lowest == -2 and sim.top_floor == 7 and sim.cabins[0].current_floor == 0:
        passed += 1
        print("  PASS: Simulation initializes lowest=-2, top=7, lift at floor 0")
    else:
        print("  FAIL: Simulation initialization incorrect")

    # Test 2: Invalid floor in basement log is caught by check_log
    bad_sc = {"floors": 10, "lowest": -2, "elevators": 1}
    bad_log = [json.dumps({"t": 1.0, "elevator": 0, "floor": -3, "dir": "idle", "event": "arrive"})]
    violations = check_log(bad_sc, bad_log)
    if any(v.rule == 2 for v in violations):
        passed += 1
        print("  PASS: Rule 2 correctly caught floor -3 out of bounds for lowest=-2")
    else:
        print("  FAIL: Rule 2 did not catch floor -3 out of bounds")

    # Test 3: Down call at lowest floor is dropped/ignored safely
    call_sc = {
        "floors": 5,
        "lowest": -2,
        "elevators": 1,
        "events": [{"t": 0, "type": "call", "floor": -2, "dir": "down"}],
    }
    sim = Simulation(floors=5, elevators=1, lowest=-2)
    sim.load_scenario(call_sc)
    logs = sim.run()
    if len(logs) == 0:
        passed += 1
        print("  PASS: Invalid DOWN call at lowest floor (-2) was dropped safely")
    else:
        print("  FAIL: Invalid DOWN call at lowest floor was not dropped")

    return passed, total


def main() -> int:
    """Run all test suites and exit with appropriate status code."""
    scenarios_dir = _elevator_dir / "scenarios"
    bad_logs_dir = _elevator_dir / "tests" / "bad-logs"

    sc_passed, sc_total = test_scenarios(scenarios_dir)
    bad_passed, bad_total = test_bad_logs(bad_logs_dir)
    b_passed, b_total = test_basement_unit()

    print("\n=== Test Summary ===")
    print(f"Scenarios: {sc_passed}/{sc_total} passed")
    print(f"Bad logs caught: {bad_passed}/{bad_total} caught")
    print(f"Basement unit tests: {b_passed}/{b_total} passed")

    if (
        sc_passed == sc_total
        and bad_passed == bad_total
        and b_passed == b_total
        and sc_total > 0
        and bad_total > 0
    ):
        print("\nALL TESTS PASSED")
        return 0

    print("\nSOME TESTS FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
