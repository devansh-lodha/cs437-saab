"""Type definitions and enumerations for elevator simulation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Self


class Direction(StrEnum):
    """Direction of travel or departure intent."""

    UP = "up"
    DOWN = "down"
    IDLE = "idle"


class DoorState(StrEnum):
    """State of an elevator cabin door."""

    CLOSED = "closed"
    OPEN = "open"
    CLOSING = "closing"


class ButtonType(StrEnum):
    """Categories of illuminated call buttons."""

    CALL = "call"
    PRESS = "press"


class LogEventType(StrEnum):
    """Discrete events recorded in simulation logs."""

    ARRIVE = "arrive"
    DOOR_OPEN = "door_open"
    DOOR_CLOSE = "door_close"
    LIGHT_ON = "light_on"
    LIGHT_OFF = "light_off"
    ASSIGN = "assign"


@dataclass(frozen=True, slots=True)
class ScenarioEvent:
    """An external event defined in a scenario file."""

    t: float
    type: str
    floor: int | None = None
    dir: Direction | None = None
    elevator: int | None = None
    from_floor: int | None = None
    to_floor: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Parse raw JSON event dictionary into a typed ScenarioEvent."""
        dir_val = Direction(data["dir"]) if "dir" in data and data["dir"] is not None else None
        return cls(
            t=float(data["t"]),
            type=str(data["type"]),
            floor=int(data["floor"]) if "floor" in data and data["floor"] is not None else None,
            dir=dir_val,
            elevator=(
                int(data["elevator"])
                if "elevator" in data and data["elevator"] is not None
                else None
            ),
            from_floor=(
                int(data["from"])
                if "from" in data and data["from"] is not None
                else None
            ),
            to_floor=(
                int(data["to"])
                if "to" in data and data["to"] is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class HallCall:
    """An outstanding call request from a floor outside the elevators."""

    floor: int
    dir: Direction
