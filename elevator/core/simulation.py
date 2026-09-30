"""Discrete-event simulation engine for elevator banks."""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any

from elevator.core.dispatcher import Dispatcher
from elevator.core.elevator import ElevatorCabin
from elevator.core.types import (
    ButtonType,
    Direction,
    DoorState,
    HallCall,
    LogEventType,
    ScenarioEvent,
)


@dataclass(order=True)
class SimEvent:
    """Internal priority queue event."""

    t: float
    priority: int
    seq: int
    event_type: str = field(compare=False)
    data: Any = field(compare=False, default=None)


class Simulation:
    """Deterministic discrete-event simulator for a building elevator system."""

    def __init__(self, floors: int, elevators: int) -> None:
        if floors < 2 or floors > 20:
            raise ValueError(f"floors must be between 2 and 20, got {floors}")
        if elevators < 1 or elevators > 4:
            raise ValueError(f"elevators must be between 1 and 4, got {elevators}")

        self.floors: int = floors
        self.num_elevators: int = elevators
        self.cabins: list[ElevatorCabin] = [
            ElevatorCabin(elevator_id=i, total_floors=floors) for i in range(elevators)
        ]
        self.dispatcher: Dispatcher = Dispatcher()

        # State tracking
        self.current_time: float = 0.0
        self.lit_car_buttons: set[tuple[int, int]] = set()  # (elevator_id, floor)
        self.lit_hall_calls: set[tuple[int, Direction]] = set()  # (floor, direction)

        # Call assignment tracking: (floor, direction) -> elevator_id
        self.hall_call_assignments: dict[tuple[int, Direction], int] = {}

        # Generation counter for door close timers to invalidate outdated timer events
        self.door_timer_generations: dict[int, int] = {i: 0 for i in range(elevators)}
        self.fire_mode: bool = False

        # Monotonic sequence counter for FIFO ordering on equal timestamps
        self._seq_counter: int = 0

        # Priority event queue
        self.event_queue: list[SimEvent] = []

        # Generated log entries (ordered)
        self.log_entries: list[dict[str, Any]] = []

        # Service performance metrics
        self.hall_call_request_times: dict[tuple[int, Direction], float] = {}
        self.waiting_times: list[float] = []

    def _schedule(self, t: float, priority: int, event_type: str, data: Any = None) -> None:
        """Schedule an event on the simulation priority queue."""
        self._seq_counter += 1
        heapq.heappush(
            self.event_queue,
            SimEvent(
                t=t,
                priority=priority,
                seq=self._seq_counter,
                event_type=event_type,
                data=data,
            ),
        )

    def _log(self, entry: dict[str, Any]) -> None:
        """Append an entry to the simulation log."""
        self.log_entries.append(entry)

    def load_scenario(self, scenario_data: dict[str, Any]) -> None:
        """Load external scenario events into the simulation event queue."""
        events_raw = scenario_data.get("events", [])
        for item in events_raw:
            event = ScenarioEvent.from_dict(item)
            # Priority 0 for scenario inputs ensures they are processed before internal step actions
            self._schedule(t=event.t, priority=0, event_type="scenario", data=event)

    def run(self, max_time: float = 3600.0) -> list[dict[str, Any]]:
        """Run the simulation until completion or max_time. Returns the log entries."""
        while self.event_queue:
            sim_ev = heapq.heappop(self.event_queue)

            if sim_ev.t > max_time:
                self.current_time = max_time
                break

            self.current_time = sim_ev.t

            if sim_ev.event_type == "scenario":
                self._handle_scenario_event(sim_ev.data)
            elif sim_ev.event_type == "cabin_reach_floor":
                elev_id, reached_floor = sim_ev.data
                self._handle_cabin_reach_floor(elev_id, reached_floor)
            elif sim_ev.event_type == "door_close_timer":
                elev_id, gen = sim_ev.data
                self._handle_door_close_timer(elev_id, gen)

            # Check termination condition:
            # no pending scenario events, all lights off, all lifts idle & closed
            if self._is_quiescent():
                break

        return self.log_entries

    def _is_quiescent(self) -> bool:
        """Check if all scenario events have passed, all lights are off, and all lifts idle."""
        # Any future scenario event?
        has_future_scenario = any(e.event_type == "scenario" for e in self.event_queue)
        if has_future_scenario:
            return False

        # Any lit buttons remaining?
        if self.lit_car_buttons or self.lit_hall_calls:
            return False

        # Are all cabins stationary, doors closed, idle?
        for cabin in self.cabins:
            if cabin.is_moving or cabin.is_door_open() or cabin.direction != Direction.IDLE:
                return False

        return True

    def _handle_scenario_event(self, event: ScenarioEvent) -> None:
        """Process an external scenario event."""
        if event.type == "fire":
            self._activate_fire_mode()
            return
        if event.type == "reset":
            self._reset_fire_mode()
            return
        if self.fire_mode:
            return

        if event.type == "call":
            if event.floor is None or event.dir is None:
                return
            floor = event.floor
            direction = event.dir

            # Validate physical boundaries: ground has only Up, top floor has only Down
            if floor < 0 or floor >= self.floors:
                return
            if floor == 0 and direction == Direction.DOWN:
                return
            if floor == self.floors - 1 and direction == Direction.UP:
                return

            call_key = (floor, direction)

            # Rule 7: no lit button gets a second light_on
            if call_key not in self.lit_hall_calls:
                self.lit_hall_calls.add(call_key)
                self.hall_call_request_times[call_key] = self.current_time
                self._log(
                    {
                        "t": self._format_time(self.current_time),
                        "event": LogEventType.LIGHT_ON,
                        "button": ButtonType.CALL,
                        "floor": floor,
                        "dir": direction,
                    }
                )

                # Dispatch call
                best_lift_id = self.dispatcher.assign_hall_call(
                    self.cabins, floor, direction, self.current_time
                )
                hall_call = HallCall(floor=floor, dir=direction)
                cabin = self.cabins[best_lift_id]
                cabin.add_assigned_call(hall_call)
                self.hall_call_assignments[call_key] = best_lift_id

                # If cabin is at this floor and not moving:
                if cabin.current_floor == floor and not cabin.is_moving:
                    if cabin.door_state == DoorState.CLOSED:
                        self._open_cabin_doors(cabin, departure_dir=direction)
                    elif cabin.is_door_open() and (
                        cabin.direction == direction or cabin.direction == Direction.IDLE
                    ):
                        self._open_cabin_doors(cabin, departure_dir=direction)
                elif (
                    not cabin.is_moving
                    and cabin.door_state == DoorState.CLOSED
                    and cabin.direction == Direction.IDLE
                ):
                    self._plan_cabin_departure(cabin)

                self._rebalance_hall_calls()

        elif event.type == "press":
            if event.elevator is None or event.floor is None:
                return
            elev_id = event.elevator
            floor = event.floor

            # Validate cabin index and floor bounds
            if elev_id < 0 or elev_id >= self.num_elevators or floor < 0 or floor >= self.floors:
                return

            press_key = (elev_id, floor)
            cabin = self.cabins[elev_id]

            # Rule 7: no lit button gets a second light_on
            if press_key not in self.lit_car_buttons:
                self.lit_car_buttons.add(press_key)
                self._log(
                    {
                        "t": self._format_time(self.current_time),
                        "event": LogEventType.LIGHT_ON,
                        "button": ButtonType.PRESS,
                        "elevator": elev_id,
                        "floor": floor,
                    }
                )
                cabin.add_car_request(floor)

                # If cabin is at this floor and not moving:
                if cabin.current_floor == floor and not cabin.is_moving:
                    if cabin.door_state == DoorState.CLOSED or cabin.is_door_open():
                        self._open_cabin_doors(cabin, departure_dir=cabin.direction)
                elif (
                    not cabin.is_moving
                    and cabin.door_state == DoorState.CLOSED
                    and cabin.direction == Direction.IDLE
                ):
                    self._plan_cabin_departure(cabin)

                self._rebalance_hall_calls()

        elif event.type == "open":
            if event.elevator is None or event.elevator < 0 or event.elevator >= self.num_elevators:
                return
            cabin = self.cabins[event.elevator]
            # Open door button behavior
            if cabin.is_door_open():
                # Extends open time
                self.door_timer_generations[cabin.elevator_id] += 1
                gen = self.door_timer_generations[cabin.elevator_id]
                cabin.door_close_time = self.current_time + Dispatcher.DOOR_DWELL_TIME
                self._schedule(
                    t=cabin.door_close_time,
                    priority=2,
                    event_type="door_close_timer",
                    data=(cabin.elevator_id, gen),
                )
            elif not cabin.is_moving and cabin.door_state == DoorState.CLOSED:
                # Elevator is idle at floor: opens door
                self._open_cabin_doors(cabin, departure_dir=Direction.IDLE)

        elif event.type == "close":
            if event.elevator is None or event.elevator < 0 or event.elevator >= self.num_elevators:
                return
            cabin = self.cabins[event.elevator]
            if cabin.is_door_open():
                # Close door at once
                self.door_timer_generations[cabin.elevator_id] += 1
                self._close_cabin_doors(cabin)

    def _activate_fire_mode(self) -> None:
        """Cancel requests and send every cabin directly to the ground floor."""
        if self.fire_mode:
            return
        self.fire_mode = True
        self._log({"t": self._format_time(self.current_time), "event": LogEventType.FIRE})

        for elevator_id, floor in sorted(self.lit_car_buttons):
            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "event": LogEventType.LIGHT_OFF,
                    "button": ButtonType.PRESS,
                    "elevator": elevator_id,
                    "floor": floor,
                }
            )
        for floor, direction in sorted(self.lit_hall_calls, key=lambda item: (item[0], item[1])):
            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "event": LogEventType.LIGHT_OFF,
                    "button": ButtonType.CALL,
                    "floor": floor,
                    "dir": direction,
                }
            )

        self.lit_car_buttons.clear()
        self.lit_hall_calls.clear()
        self.hall_call_assignments.clear()
        self.hall_call_request_times.clear()
        for cabin in self.cabins:
            cabin.car_requests.clear()
            cabin.assigned_calls.clear()
            if cabin.is_door_open() and cabin.current_floor > 0:
                self.door_timer_generations[cabin.elevator_id] += 1
                self._close_cabin_doors(cabin)
            elif not cabin.is_moving and cabin.current_floor == 0:
                if not cabin.is_door_open():
                    self._open_cabin_doors(cabin, departure_dir=Direction.IDLE)
            elif not cabin.is_moving:
                self._plan_cabin_departure(cabin)

    def _reset_fire_mode(self) -> None:
        """Close doors and return every cabin to its ready state at floor zero."""
        if not self.fire_mode:
            return

        for cabin in self.cabins:
            elevator_id = cabin.elevator_id
            self.door_timer_generations[elevator_id] += 1
            if cabin.is_door_open():
                self._log(
                    {
                        "t": self._format_time(self.current_time),
                        "elevator": elevator_id,
                        "floor": cabin.current_floor,
                        "dir": Direction.IDLE,
                        "event": LogEventType.DOOR_CLOSE,
                    }
                )
            cabin.current_floor = 0
            cabin.direction = Direction.IDLE
            cabin.door_state = DoorState.CLOSED
            cabin.is_moving = False
            cabin.car_requests.clear()
            cabin.assigned_calls.clear()

        self.event_queue = [event for event in self.event_queue if event.event_type == "scenario"]
        heapq.heapify(self.event_queue)
        self.fire_mode = False
        self._log({"t": self._format_time(self.current_time), "event": LogEventType.RESET})

    def _open_cabin_doors(self, cabin: ElevatorCabin, departure_dir: Direction) -> None:
        """Open cabin doors at current floor, extinguishing matching button lights."""
        floor = cabin.current_floor
        # Compute departure direction if not explicitly idle
        dep_dir = departure_dir
        if dep_dir == Direction.IDLE and cabin.has_pending_requests():
            dep_dir = cabin.compute_departure_direction(floor)

        cabin.direction = dep_dir
        cabin.door_state = DoorState.OPEN
        cabin.door_close_time = self.current_time + Dispatcher.DOOR_DWELL_TIME
        self.door_timer_generations[cabin.elevator_id] += 1
        gen = self.door_timer_generations[cabin.elevator_id]

        # Log door_open event
        self._log(
            {
                "t": self._format_time(self.current_time),
                "elevator": cabin.elevator_id,
                "floor": floor,
                "dir": dep_dir,
                "event": LogEventType.DOOR_OPEN,
            }
        )

        # Rule 7: extinguish car button at current floor at same timestamp
        car_key = (cabin.elevator_id, floor)
        if car_key in self.lit_car_buttons:
            self.lit_car_buttons.remove(car_key)
            cabin.remove_car_request(floor)
            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "event": LogEventType.LIGHT_OFF,
                    "button": ButtonType.PRESS,
                    "elevator": cabin.elevator_id,
                    "floor": floor,
                }
            )

        # Rule 7: extinguish matching hall call leaving in dep_dir
        call_key = (floor, dep_dir)
        if call_key in self.lit_hall_calls:
            self.lit_hall_calls.remove(call_key)
            hall_call = HallCall(floor=floor, dir=dep_dir)
            cabin.remove_assigned_call(hall_call)
            self.hall_call_assignments.pop(call_key, None)
            req_time = self.hall_call_request_times.pop(call_key, self.current_time)
            self.waiting_times.append(self.current_time - req_time)

            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "event": LogEventType.LIGHT_OFF,
                    "button": ButtonType.CALL,
                    "floor": floor,
                    "dir": dep_dir,
                }
            )

        # Schedule automatic door close
        self._schedule(
            t=cabin.door_close_time,
            priority=2,
            event_type="door_close_timer",
            data=(cabin.elevator_id, gen),
        )

    def _close_cabin_doors(self, cabin: ElevatorCabin) -> None:
        """Close cabin doors and schedule next departure."""
        floor = cabin.current_floor
        if self.fire_mode:
            departure_dir = Direction.DOWN if floor > 0 else Direction.IDLE
            cabin.direction = departure_dir
            cabin.door_state = DoorState.CLOSED
            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "elevator": cabin.elevator_id,
                    "floor": floor,
                    "dir": departure_dir,
                    "event": LogEventType.DOOR_CLOSE,
                }
            )
            if floor == 0:
                self._open_cabin_doors(cabin, departure_dir=Direction.IDLE)
            else:
                self._plan_cabin_departure(cabin)
            return

        # Compute departure direction for when door closes
        dep_dir = cabin.compute_departure_direction(floor)
        cabin.direction = dep_dir
        cabin.door_state = DoorState.CLOSED

        self._log(
            {
                "t": self._format_time(self.current_time),
                "elevator": cabin.elevator_id,
                "floor": floor,
                "dir": dep_dir,
                "event": LogEventType.DOOR_CLOSE,
            }
        )

        self._plan_cabin_departure(cabin)
        self._rebalance_hall_calls()

    def _plan_cabin_departure(self, cabin: ElevatorCabin) -> None:
        """Initiate cabin travel toward next target if closed and requests exist."""
        if cabin.door_state != DoorState.CLOSED or cabin.is_moving:
            return

        if self.fire_mode:
            if cabin.current_floor == 0:
                cabin.direction = Direction.IDLE
                self._open_cabin_doors(cabin, departure_dir=Direction.IDLE)
                return
            dep_dir = Direction.DOWN
        else:
            dep_dir = cabin.compute_departure_direction(cabin.current_floor)
        cabin.direction = dep_dir

        if dep_dir == Direction.UP:
            cabin.is_moving = True
            self._schedule(
                t=self.current_time + Dispatcher.FLOOR_TRAVEL_TIME,
                priority=1,
                event_type="cabin_reach_floor",
                data=(cabin.elevator_id, cabin.current_floor + 1),
            )
        elif dep_dir == Direction.DOWN:
            cabin.is_moving = True
            self._schedule(
                t=self.current_time + Dispatcher.FLOOR_TRAVEL_TIME,
                priority=1,
                event_type="cabin_reach_floor",
                data=(cabin.elevator_id, cabin.current_floor - 1),
            )
        else:
            cabin.is_moving = False

    def _handle_cabin_reach_floor(self, elev_id: int, reached_floor: int) -> None:
        """Process cabin reaching an adjacent floor."""
        cabin = self.cabins[elev_id]
        cabin.current_floor = reached_floor

        if self.fire_mode:
            if reached_floor == 0:
                cabin.is_moving = False
                cabin.direction = Direction.IDLE
                self._log(
                    {
                        "t": self._format_time(self.current_time),
                        "elevator": cabin.elevator_id,
                        "floor": reached_floor,
                        "dir": Direction.DOWN,
                        "event": LogEventType.ARRIVE,
                    }
                )
                self._open_cabin_doors(cabin, departure_dir=Direction.IDLE)
                return

            if cabin.direction == Direction.UP:
                cabin.direction = Direction.DOWN
            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "elevator": cabin.elevator_id,
                    "floor": reached_floor,
                    "dir": cabin.direction,
                    "event": LogEventType.ARRIVE,
                }
            )
            cabin.is_moving = True
            self._schedule(
                t=self.current_time + Dispatcher.FLOOR_TRAVEL_TIME,
                priority=1,
                event_type="cabin_reach_floor",
                data=(cabin.elevator_id, reached_floor - 1),
            )
            return

        # Determine whether to stop at this floor
        if cabin.should_stop_at(reached_floor):
            cabin.is_moving = False
            dep_dir = cabin.compute_departure_direction(reached_floor)

            # Log arrive event
            self._log(
                {
                    "t": self._format_time(self.current_time),
                    "elevator": cabin.elevator_id,
                    "floor": reached_floor,
                    "dir": dep_dir,
                    "event": LogEventType.ARRIVE,
                }
            )

            # Open doors
            self._open_cabin_doors(cabin, departure_dir=dep_dir)

        else:
            # Check if cabin has reached the boundary of its requests in this direction
            has_more_ahead = (
                cabin.has_requests_above(reached_floor)
                if cabin.direction == Direction.UP
                else cabin.has_requests_below(reached_floor)
            )

            if has_more_ahead:
                # Continue traveling to next adjacent floor
                next_floor = (
                    reached_floor + 1 if cabin.direction == Direction.UP else reached_floor - 1
                )
                self._schedule(
                    t=self.current_time + Dispatcher.FLOOR_TRAVEL_TIME,
                    priority=1,
                    event_type="cabin_reach_floor",
                    data=(cabin.elevator_id, next_floor),
                )
            else:
                # No more requests ahead: stop moving and turn around or become idle
                cabin.is_moving = False
                dep_dir = cabin.compute_departure_direction(reached_floor)
                cabin.direction = dep_dir
                if dep_dir != Direction.IDLE:
                    self._plan_cabin_departure(cabin)

    def _handle_door_close_timer(self, elev_id: int, gen: int) -> None:
        """Handle automatic door close timer expiration."""
        cabin = self.cabins[elev_id]
        if self.door_timer_generations[elev_id] != gen:
            # Timer was superseded by a later open or close action
            return
        if self.fire_mode:
            return
        if cabin.is_door_open():
            self._close_cabin_doors(cabin)

    def _is_call_committed(self, cabin: ElevatorCabin, call: HallCall) -> bool:
        """Return True if cabin is actively moving toward this call."""
        if not cabin.is_moving:
            return False
        if cabin.direction == Direction.UP and cabin.current_floor <= call.floor:
            return True
        if cabin.direction == Direction.DOWN and cabin.current_floor >= call.floor:
            return True
        return False

    def _rebalance_hall_calls(self) -> None:
        """Re-evaluate unserviced hall call assignments across cabins for global efficiency."""
        for call_key in list(self.lit_hall_calls):
            floor, direction = call_key
            current_assigned = self.hall_call_assignments.get(call_key)
            if current_assigned is None:
                continue

            old_cabin = self.cabins[current_assigned]
            hall_call = HallCall(floor=floor, dir=direction)

            # Do not reassign calls from cabins already en route
            if self._is_call_committed(old_cabin, hall_call):
                continue

            best_lift_id = self.dispatcher.assign_hall_call(
                self.cabins, floor, direction, self.current_time
            )
            if best_lift_id != current_assigned:
                new_cabin = self.cabins[best_lift_id]
                old_cabin.remove_assigned_call(hall_call)
                new_cabin.add_assigned_call(hall_call)
                self.hall_call_assignments[call_key] = best_lift_id
                if (
                    not new_cabin.is_moving
                    and new_cabin.door_state == DoorState.CLOSED
                    and new_cabin.direction == Direction.IDLE
                ):
                    self._plan_cabin_departure(new_cabin)

    @staticmethod
    def _format_time(t: float) -> int | float:
        """Format timestamp cleanly as integer if whole number."""
        return int(t) if t.is_integer() else round(t, 3)
