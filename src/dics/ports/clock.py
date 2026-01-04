"""Clock port - abstraction for time operations"""

from abc import ABC, abstractmethod
from datetime import datetime


class Clock(ABC):
    """Abstract time interface - allows simulated time for backtest"""

    @abstractmethod
    def now(self) -> datetime:
        """Get current time"""
        ...

    @abstractmethod
    def sleep(self, seconds: float) -> None:
        """Sleep (real or simulated)"""
        ...
