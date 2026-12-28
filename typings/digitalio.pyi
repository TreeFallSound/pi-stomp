from enum import Enum

from board import Pin

class Direction(Enum):
    INPUT = 0
    OUTPUT = 1

class DigitalInOut:
    direction: Direction
    value: bool
    def __init__(self, pin: Pin) -> None: ...
    def switch_to_output(self, value: bool = False) -> None: ...
