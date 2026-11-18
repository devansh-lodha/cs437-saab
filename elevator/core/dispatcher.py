"""Dispatcher and call assignment algorithms for the elevator bank."""

from __future__ import annotations

from typing import TYPE_CHECKING

from elevator.core.types import Direction

if TYPE_CHECKING:
    from elevator.core.elevator import ElevatorCabin


class Dispatcher:
    """Assigns hall calls to elevators using an Estimated Time of Arrival (ETA) policy.

    The policy implements a collective control (LOOK/SCAN) strategy:
    1. Evaluate the projected arrival time for every elevator to reach the requested floor.
    2. Elevators moving toward the call in the matching direction incur minimal marginal delay.
    3. Idle elevators incur travel time proportional to distance plus any open-door dwell.
    4. Elevators moving away or in the opposite direction incur delay to complete their
       current trip before reversing.
    5. The call is assigned to the elevator with the minimum projected arrival time.
    """

    FLOOR_TRAVEL_TIME: float = 2.0
    DOOR_DWELL_TIME: float = 3.0

    def estimate_arrival_time(
        self,
        cabin: ElevatorCabin,
        target_floor: int,
        target_dir: Direction,
        current_time: float,
    ) -> float:
        """Estimate the time at which cabin can arrive at target_floor in target_dir."""
        # Case 1: Elevator is idle
        if cabin.direction == Direction.IDLE:
            dist = abs(cabin.current_floor - target_floor)
            dwell_wait = 0.0
            if cabin.is_door_open():
                dwell_wait = max(0.0, cabin.door_close_time - current_time)
            return current_time + dwell_wait + (dist * self.FLOOR_TRAVEL_TIME)

        # Case 2: Elevator is moving UP
        if cabin.direction == Direction.UP:
            if target_floor >= cabin.current_floor and target_dir == Direction.UP:
                # Along the way in same direction
                dist = target_floor - cabin.current_floor
                intermediate_stops = cabin.count_stops_between(cabin.current_floor, target_floor)
                return (
                    current_time
                    + (dist * self.FLOOR_TRAVEL_TIME)
                    + (intermediate_stops * self.DOOR_DWELL_TIME)
                )

            # Requires completing upward run, then reversing
            highest_stop = cabin.get_highest_target(fallback=cabin.current_floor)
            up_dist = max(0, highest_stop - cabin.current_floor)
            up_stops = cabin.count_stops_above(cabin.current_floor)

            if target_dir == Direction.DOWN:
                # Service on way down after reversing
                down_dist = max(0, highest_stop - target_floor)
                return (
                    current_time
                    + ((up_dist + down_dist) * self.FLOOR_TRAVEL_TIME)
                    + (up_stops * self.DOOR_DWELL_TIME)
                )

            # target_dir is UP, but target_floor < cabin.current_floor
            # Must go up to highest, down to lowest, and back up
            lowest_stop = cabin.get_lowest_target(fallback=cabin.lowest_floor)
            down_dist = max(0, highest_stop - lowest_stop)
            return_dist = max(0, target_floor - lowest_stop)
            return (
                current_time
                + ((up_dist + down_dist + return_dist) * self.FLOOR_TRAVEL_TIME)
                + (up_stops * self.DOOR_DWELL_TIME)
                + 10.0
            )

        # Case 3: Elevator is moving DOWN
        if cabin.direction == Direction.DOWN:
            if target_floor <= cabin.current_floor and target_dir == Direction.DOWN:
                # Along the way in same direction
                dist = cabin.current_floor - target_floor
                intermediate_stops = cabin.count_stops_between(target_floor, cabin.current_floor)
                return (
                    current_time
                    + (dist * self.FLOOR_TRAVEL_TIME)
                    + (intermediate_stops * self.DOOR_DWELL_TIME)
                )

            lowest_stop = cabin.get_lowest_target(fallback=cabin.current_floor)
            down_dist = max(0, cabin.current_floor - lowest_stop)
            down_stops = cabin.count_stops_below(cabin.current_floor)

            if target_dir == Direction.UP:
                up_dist = max(0, target_floor - lowest_stop)
                return (
                    current_time
                    + ((down_dist + up_dist) * self.FLOOR_TRAVEL_TIME)
                    + (down_stops * self.DOOR_DWELL_TIME)
                )

            # target_dir is DOWN, but target_floor > cabin.current_floor
            highest_stop = cabin.get_highest_target(fallback=cabin.top_floor)
            up_dist = max(0, highest_stop - lowest_stop)
            return_dist = max(0, highest_stop - target_floor)
            return (
                current_time
                + ((down_dist + up_dist + return_dist) * self.FLOOR_TRAVEL_TIME)
                + (down_stops * self.DOOR_DWELL_TIME)
                + 10.0
            )

        return current_time + 1000.0

    def assign_hall_call(
        self,
        cabins: list[ElevatorCabin],
        floor: int,
        direction: Direction,
        current_time: float,
    ) -> int:
        """Select the optimal elevator index to answer a new hall call."""
        best_cabin_id = 0
        min_eta = float("inf")

        for cabin in cabins:
            eta = self.estimate_arrival_time(cabin, floor, direction, current_time)
            if eta < min_eta:
                min_eta = eta
                best_cabin_id = cabin.elevator_id

        return best_cabin_id
