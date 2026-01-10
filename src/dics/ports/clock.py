"""Clock port - time abstraction."""

from abc import ABC, abstractmethod
from datetime import datetime


class Clock(ABC):
    """Abstract interface for time operations."""

    @abstractmethod
    def now(self) -> datetime:
        """Get current time."""
        ...

    @abstractmethod
    def sleep(self, seconds: float) -> None:
        """Sleep for a duration."""
        ...
