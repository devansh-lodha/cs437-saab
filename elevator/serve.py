#!/usr/bin/env python3
"""Local HTTP server for the elevator simulation web dashboard.

Zero-dependency server using Python standard library http.server.
Serves interactive UI assets and provides REST endpoints for scenario replay.

Usage:
    uv run elevator/serve.py [port]
"""

from __future__ import annotations

import json
import sys
from http import HTTPStatus
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any

# Ensure elevator package is resolvable
_elevator_dir = Path(__file__).resolve().parent
_repo_root = _elevator_dir.parent
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
if str(_elevator_dir) not in sys.path:
    sys.path.insert(0, str(_elevator_dir))

from elevator.core.simulation import Simulation  # noqa: E402


class ElevatorRequestHandler(SimpleHTTPRequestHandler):
    """Custom request handler serving static UI assets and simulation APIs."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        ui_dir = _elevator_dir / "ui"
        super().__init__(*args, directory=str(ui_dir), **kwargs)

    def do_GET(self) -> None:
        """Handle GET requests for static files and API endpoints."""
        if self.path == "/api/scenarios":
            self._handle_list_scenarios()
        elif self.path.startswith("/api/scenario/"):
            scenario_name = self.path.removeprefix("/api/scenario/")
            self._handle_get_scenario(scenario_name)
        else:
            super().do_GET()

    def do_POST(self) -> None:
        """Handle POST requests for simulating scenarios."""
        if self.path == "/api/simulate":
            self._handle_simulate()
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def _handle_list_scenarios(self) -> None:
        """Return metadata for all available scenarios."""
        scenarios_dir = _elevator_dir / "scenarios"
        scenario_list: list[dict[str, Any]] = []

        for p in sorted(scenarios_dir.glob("*.json")):
            try:
                with p.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                scenario_list.append(
                    {
                        "filename": p.name,
                        "description": data.get("description", "No description"),
                        "floors": data.get("floors", 10),
                        "lowest": data.get("lowest", 0),
                        "elevators": data.get("elevators", 2),
                        "events_count": len(data.get("events", [])),
                    }
                )
            except Exception as err:
                scenario_list.append({"filename": p.name, "error": str(err)})

        self._send_json(scenario_list)

    def _handle_get_scenario(self, scenario_name: str) -> None:
        """Return the raw JSON content of a specific scenario."""
        safe_name = Path(scenario_name).name
        target = _elevator_dir / "scenarios" / safe_name
        if not target.exists():
            self.send_error(HTTPStatus.NOT_FOUND, f"Scenario {safe_name} not found")
            return

        with target.open("r", encoding="utf-8") as f:
            data = json.load(f)
        self._send_json(data)

    def _handle_simulate(self) -> None:
        """Execute a scenario payload and return generated log entries and metrics."""
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8")

        try:
            scenario_data = json.loads(body)
            floors = int(scenario_data["floors"])
            lowest = int(scenario_data.get("lowest", 0))
            elevators = int(scenario_data["elevators"])

            sim = Simulation(floors=floors, elevators=elevators, lowest=lowest)
            sim.load_scenario(scenario_data)
            logs = sim.run()

            # Calculate metrics
            avg_wait = sum(sim.waiting_times) / len(sim.waiting_times) if sim.waiting_times else 0.0
            max_wait = max(sim.waiting_times) if sim.waiting_times else 0.0

            response_data = {
                "success": True,
                "floors": floors,
                "lowest": lowest,
                "elevators": elevators,
                "logs": logs,
                "metrics": {
                    "total_events": len(logs),
                    "serviced_calls": len(sim.waiting_times),
                    "avg_wait_time": round(avg_wait, 2),
                    "max_wait_time": round(max_wait, 2),
                },
            }
            self._send_json(response_data)
        except Exception as err:
            self._send_json({"success": False, "error": str(err)}, status=HTTPStatus.BAD_REQUEST)

    def _send_json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        """Serialize and send a JSON HTTP response."""
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(payload)


def run_server(port: int = 8000) -> None:
    """Start the HTTP server on specified port."""
    server_address = ("127.0.0.1", port)
    httpd = HTTPServer(server_address, ElevatorRequestHandler)
    print(f"Elevator Dashboard server running at http://127.0.0.1:{port}/")
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server.")
        httpd.server_close()


def main() -> int:
    """CLI entry point."""
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    run_server(port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
