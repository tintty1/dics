"""ConsoleNotifier - prints notifications to stdout."""

import logging
from decimal import Decimal

from dics.domain import Cycle, Position
from dics.ports import Notifier

logger = logging.getLogger(__name__)


class ConsoleNotifier(Notifier):
    """Prints notifications to console/logs."""

    def __init__(self, verbose: bool = True):
        self.verbose = verbose

    def notify_cycle_opened(self, cycle: Cycle) -> None:
        """Log cycle opened."""
        if self.verbose:
            logger.info(
                "CYCLE OPENED: %s at POC %.2f (%s)",
                cycle.id[:8],
                cycle.poc,
                cycle.pair,
            )

    def notify_profit_taken(self, position: Position, profit: Decimal) -> None:
        """Log profit taken."""
        if self.verbose:
            logger.info(
                "PROFIT TAKEN: %s side, profit: %.2f (%s)",
                position.side.value.upper(),
                profit,
                position.pair,
            )

    def notify_position_closed(self, position: Position) -> None:
        """Log position closed."""
        if self.verbose:
            logger.info(
                "POSITION CLOSED: %s side at avg %.2f (%s)",
                position.side.value.upper(),
                position.avg_price,
                position.pair,
            )

    def notify_cycle_completed(self, cycle: Cycle) -> None:
        """Log cycle completed."""
        if self.verbose:
            logger.info(
                "CYCLE COMPLETED: %s (%s)",
                cycle.id[:8],
                cycle.pair,
            )

    def notify_error(self, error: Exception, context: str) -> None:
        """Log error."""
        logger.error("ERROR [%s]: %s", context, error)
