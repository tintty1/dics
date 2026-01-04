"""Simulated clock for backtesting"""

from datetime import UTC, datetime, timedelta

from dics.ports.clock import Clock


class SimulatedClock(Clock):
    """
    Clock that can be controlled for backtesting.
    Time advances manually or in steps.
    """

    def __init__(self, start_time: datetime) -> None:
        self._current_time = start_time

    def now(self) -> datetime:
        """Get current simulated time"""
        return self._current_time

    def sleep(self, seconds: float) -> None:
        """Advance time by seconds (no actual sleep)"""
        self._current_time += timedelta(seconds=seconds)

    def advance(self, delta: timedelta) -> None:
        """Advance time by a timedelta"""
        self._current_time += delta

    def set_time(self, time: datetime) -> None:
        """Set current time directly"""
        self._current_time = time


class RealClock(Clock):
    """Real clock for live trading"""

    def now(self) -> datetime:
        """Get current real time"""
        return datetime.now(UTC)

    def sleep(self, seconds: float) -> None:
        """Actually sleep"""
        import time

        time.sleep(seconds)
