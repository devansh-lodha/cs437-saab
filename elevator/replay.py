#!/usr/bin/env python3
"""Scenario replayer for elevator bank simulation.

Reads a scenario JSON file, executes the simulation deterministically,
and writes the resulting event log in JSON Lines format to stdout or an output file.

Usage:
    uv run elevator/replay.py <scenario.json> [<output.jsonl>]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure package is importable regardless of working directory
_elevator_dir = Path(__file__).resolve().parent
_repo_root = _elevator_dir.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
if str(_elevator_dir) not in sys.path:
    sys.path.insert(0, str(_elevator_dir))

from elevator.core.simulation import Simulation  # noqa: E402


def run_scenario(scenario_path: Path, output_path: Path | None = None) -> list[dict]:
    """Execute a scenario and stream JSONL log records."""
    with scenario_path.open("r", encoding="utf-8") as f:
        scenario_data = json.load(f)

    floors = int(scenario_data["floors"])
    lowest = int(scenario_data.get("lowest", 0))
    elevators = int(scenario_data["elevators"])

    sim = Simulation(floors=floors, elevators=elevators, lowest=lowest)
    sim.load_scenario(scenario_data)
    log_entries = sim.run()

    # Format JSONL output
    lines = [json.dumps(entry) for entry in log_entries]

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
    else:
        for line in lines:
            sys.stdout.write(line + "\n")

    return log_entries


def main() -> int:
    """CLI entry point."""
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        print("Usage: python elevator/replay.py <scenario.json> [<output.jsonl>]", file=sys.stderr)
        return 2

    scenario_path = Path(sys.argv[1])
    if not scenario_path.exists():
        print(f"Error: Scenario file {scenario_path} not found", file=sys.stderr)
        return 2

    output_path = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    run_scenario(scenario_path, output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
