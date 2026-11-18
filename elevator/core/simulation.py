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

        # Destination dispatch: set of call_keys locked to a specific elevator (no rebalancing)
        # These are NOT in lit_hall_calls - tracked separately so no light_on/light_off is emitted
        self.dest_hall_calls: dict[tuple[int, Direction], int] = {}  # call_key -> elevator_id

        # Destination dispatch car stops: (elevator_id, floor) pairs NOT in lit_car_buttons
        self.dest_car_stops: set[tuple[int, int]] = set()

        # Generation counter for door close timers to invalidate outdated timer events
        self.door_timer_generations: dict[int, int] = {i: 0 for i in range(elevators)}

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

        # Any dest dispatch requests still pending?
        if self.dest_hall_calls or self.dest_car_stops:
            return False

        # Are all cabins stationary, doors closed, idle?
        for cabin in self.cabins:
            if cabin.is_moving or cabin.is_door_open() or cabin.direction != Direction.IDLE:
                return False

        return True

    def _handle_scenario_event(self, event: ScenarioEvent) -> None:
        """Process an external scenario event."""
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

        elif event.type == "dest":
            self._handle_dest_dispatch(event)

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
        elif car_key in self.dest_car_stops:
            # Dest dispatch car stop: silently clear, no light events
            self.dest_car_stops.discard(car_key)
            cabin.remove_car_request(floor)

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
        elif call_key in self.dest_hall_calls and self.dest_hall_calls.get(call_key) == cabin.elevator_id:
            # Dest hall call: silently clear, no light events
            self.dest_hall_calls.pop(call_key, None)
            hall_call = HallCall(floor=floor, dir=dep_dir)
            cabin.remove_assigned_call(hall_call)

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

    def _handle_dest_dispatch(self, event: ScenarioEvent) -> None:
        """Handle a destination-dispatch request (type=dest).

        A passenger at from_floor keys in to_floor.  The system picks one lift,
        logs an assign event, then treats it as:
          - a private hall call at from_floor in direction of to_floor (that lift only), and
          - a car press for to_floor inside that lift.
        Nothing lights up for it: no light_on/light_off events are emitted.
        """
        from_floor = event.from_floor
        to_floor = event.to_floor

        if from_floor is None or to_floor is None:
            return
        if from_floor == to_floor:
            return
        # Validate bounds
        if from_floor < 0 or from_floor >= self.floors or to_floor < 0 or to_floor >= self.floors:
            return

        direction = Direction.UP if to_floor > from_floor else Direction.DOWN

        # Pick the best lift using the standard ETA dispatcher
        best_lift_id = self.dispatcher.assign_hall_call(
            self.cabins, from_floor, direction, self.current_time
        )
        cabin = self.cabins[best_lift_id]

        # Log the assign event
        self._log(
            {
                "t": self._format_time(self.current_time),
                "event": LogEventType.ASSIGN,
                "from": from_floor,
                "to": to_floor,
                "elevator": best_lift_id,
            }
        )

        # Register private hall call at from_floor (tracked in dest_hall_calls, not lit_hall_calls)
        call_key = (from_floor, direction)
        if call_key not in self.dest_hall_calls and call_key not in self.lit_hall_calls:
            hall_call = HallCall(floor=from_floor, dir=direction)
            cabin.add_assigned_call(hall_call)
            self.dest_hall_calls[call_key] = best_lift_id

        # Register car stop for to_floor (tracked in dest_car_stops, not lit_car_buttons)
        car_key = (best_lift_id, to_floor)
        if car_key not in self.dest_car_stops and car_key not in self.lit_car_buttons:
            cabin.add_car_request(to_floor)
            self.dest_car_stops.add(car_key)

        # Trigger movement if the cabin is idle
        if cabin.current_floor == from_floor and not cabin.is_moving:
            if cabin.door_state == DoorState.CLOSED:
                self._open_cabin_doors(cabin, departure_dir=direction)
            elif cabin.is_door_open() and cabin.direction in (direction, Direction.IDLE):
                self._open_cabin_doors(cabin, departure_dir=direction)
        elif not cabin.is_moving and cabin.door_state == DoorState.CLOSED and cabin.direction == Direction.IDLE:
            self._plan_cabin_departure(cabin)

    @staticmethod
    def _format_time(t: float) -> int | float:
        """Format timestamp cleanly as integer if whole number."""
        return int(t) if t.is_integer() else round(t, 3)
