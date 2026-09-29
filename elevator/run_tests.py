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


def main() -> int:
    """Run all test suites and exit with appropriate status code."""
    scenarios_dir = _elevator_dir / "scenarios"
    bad_logs_dir = _elevator_dir / "tests" / "bad-logs"

    sc_passed, sc_total = test_scenarios(scenarios_dir)
    bad_passed, bad_total = test_bad_logs(bad_logs_dir)

    print("\n=== Test Summary ===")
    print(f"Scenarios: {sc_passed}/{sc_total} passed")
    print(f"Bad logs caught: {bad_passed}/{bad_total} caught")

    if sc_passed == sc_total and bad_passed == bad_total and sc_total > 0 and bad_total > 0:
        print("\nALL TESTS PASSED")
        return 0

    print("\nSOME TESTS FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
