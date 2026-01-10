"""BacktestClock - simulated time for backtesting."""

from datetime import datetime

from dics.ports import Clock


class BacktestClock(Clock):
    """Simulated clock for backtesting."""

    def __init__(self, start_time: datetime | None = None):
        self._current_time = start_time or datetime.now()

    def now(self) -> datetime:
        """Get current simulated time."""
        return self._current_time

    def sleep(self, seconds: float) -> None:
        """No-op for backtest - time advances via set_time."""
        pass

    def set_time(self, time: datetime) -> None:
        """Advance simulated time to a specific point."""
        self._current_time = time

    def advance(self, seconds: float) -> None:
        """Advance time by a number of seconds."""
        from datetime import timedelta

        self._current_time += timedelta(seconds=seconds)
