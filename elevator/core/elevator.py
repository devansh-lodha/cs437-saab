"""Elevator cabin model and state machine."""

from __future__ import annotations

from elevator.core.types import Direction, DoorState, HallCall


class ElevatorCabin:
    """Represents a single elevator cabin with motion and door state tracking."""

    def __init__(self, elevator_id: int, total_floors: int, lowest_floor: int = 0) -> None:
        self.elevator_id: int = elevator_id
        self.total_floors: int = total_floors
        self.lowest_floor: int = lowest_floor
        self.top_floor: int = lowest_floor + total_floors - 1
        self.current_floor: int = 0
        self.direction: Direction = Direction.IDLE
        self.door_state: DoorState = DoorState.CLOSED
        self.door_close_time: float = 0.0
        self.car_requests: set[int] = set()
        self.assigned_calls: set[HallCall] = set()
        self.is_moving: bool = False

    def is_door_open(self) -> bool:
        """Return True if door is currently open or closing."""
        return self.door_state in (DoorState.OPEN, DoorState.CLOSING)

    def add_car_request(self, floor: int) -> None:
        """Register an interior car button press for target floor."""
        self.car_requests.add(floor)

    def remove_car_request(self, floor: int) -> None:
        """Clear an interior car button request upon arrival."""
        self.car_requests.discard(floor)

    def add_assigned_call(self, call: HallCall) -> None:
        """Assign an exterior hall call to this cabin."""
        self.assigned_calls.add(call)

    def remove_assigned_call(self, call: HallCall) -> None:
        """Clear an exterior hall call upon servicing."""
        self.assigned_calls.discard(call)

    def has_requests_above(self, floor: int) -> bool:
        """Return True if there are car requests or assigned calls above floor."""
        if any(f > floor for f in self.car_requests):
            return True
        return any(c.floor > floor for c in self.assigned_calls)

    def has_requests_below(self, floor: int) -> bool:
        """Return True if there are car requests or assigned calls below floor."""
        if any(f < floor for f in self.car_requests):
            return True
        return any(c.floor < floor for c in self.assigned_calls)

    def count_stops_above(self, floor: int) -> int:
        """Count unique floors with pending requests strictly above floor."""
        stops = {f for f in self.car_requests if f > floor}
        stops.update(c.floor for c in self.assigned_calls if c.floor > floor)
        return len(stops)

    def count_stops_below(self, floor: int) -> int:
        """Count unique floors with pending requests strictly below floor."""
        stops = {f for f in self.car_requests if f < floor}
        stops.update(c.floor for c in self.assigned_calls if c.floor < floor)
        return len(stops)

    def count_stops_between(self, low: int, high: int) -> int:
        """Count unique floors with pending requests strictly between low and high."""
        stops = {f for f in self.car_requests if low < f < high}
        stops.update(c.floor for c in self.assigned_calls if low < c.floor < high)
        return len(stops)

    def get_highest_target(self, fallback: int) -> int:
        """Return highest requested floor, or fallback if none."""
        all_floors: set[int] = set(self.car_requests)
        all_floors.update(c.floor for c in self.assigned_calls)
        return max(all_floors) if all_floors else fallback

    def get_lowest_target(self, fallback: int) -> int:
        """Return lowest requested floor, or fallback if none."""
        all_floors: set[int] = set(self.car_requests)
        all_floors.update(c.floor for c in self.assigned_calls)
        return min(all_floors) if all_floors else fallback

    def has_pending_requests(self) -> bool:
        """Return True if this cabin has any unserved car requests or assigned calls."""
        return bool(self.car_requests or self.assigned_calls)

    def should_stop_at(self, floor: int) -> bool:
        """Check whether the cabin should stop at the specified floor."""
        # Condition 1: Interior passenger requested this floor
        if floor in self.car_requests:
            return True

        # Condition 2: Assigned hall call matches current direction
        for call in self.assigned_calls:
            if call.floor == floor and call.dir == self.direction:
                return True

        # Condition 3: Elevator has reached terminal floor of current direction run
        # and has an assigned call at this floor in the opposite direction
        if self.direction == Direction.UP and not self.has_requests_above(floor):
            if any(c.floor == floor for c in self.assigned_calls):
                return True
        elif self.direction == Direction.DOWN and not self.has_requests_below(floor):
            if any(c.floor == floor for c in self.assigned_calls):
                return True

        return False

    def _has_call_at(self, floor: int, direction: Direction) -> bool:
        """Return True if an assigned hall call waits at floor for direction."""
        return any(c.floor == floor and c.dir == direction for c in self.assigned_calls)

    def compute_departure_direction(self, floor: int) -> Direction:
        """Determine leaving direction at floor respecting Rule 4 (no premature reversal)."""
        if self.direction == Direction.UP:
            # A hall call here in the travel direction is served before any reversal (Rules 3, 5).
            if self.has_requests_above(floor) or self._has_call_at(floor, Direction.UP):
                return Direction.UP
            if self.has_requests_below(floor):
                return Direction.DOWN
            # Check for call at this floor
            calls_at_floor = [c for c in self.assigned_calls if c.floor == floor]
            if calls_at_floor:
                return calls_at_floor[0].dir
            return Direction.IDLE

        if self.direction == Direction.DOWN:
            if self.has_requests_below(floor) or self._has_call_at(floor, Direction.DOWN):
                return Direction.DOWN
            if self.has_requests_above(floor):
                return Direction.UP
            calls_at_floor = [c for c in self.assigned_calls if c.floor == floor]
            if calls_at_floor:
                return calls_at_floor[0].dir
            return Direction.IDLE

        # If currently IDLE
        if self.has_requests_above(floor):
            return Direction.UP
        if self.has_requests_below(floor):
            return Direction.DOWN
        calls_at_floor = [c for c in self.assigned_calls if c.floor == floor]
        if calls_at_floor:
            return calls_at_floor[0].dir
        return Direction.IDLE
