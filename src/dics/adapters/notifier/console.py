"""Console notifier for development and testing"""

import logging
from decimal import Decimal

from dics.domain.entities import Cycle, Position
from dics.ports.notifier import Notifier

logger = logging.getLogger(__name__)


class ConsoleNotifier(Notifier):
    """Simple notifier that logs to console"""

    def notify_cycle_opened(self, cycle: Cycle) -> None:
        logger.info(
            "[CYCLE OPENED] %s - POC: %s, ID: %s",
            cycle.pair,
            cycle.poc,
            cycle.id[:8],
        )

    def notify_profit_taken(self, position: Position, profit: Decimal) -> None:
        side = position.side.value.upper()
        asset = "USDT" if position.side.value == "buy" else "BTC"
        logger.info(
            "[PROFIT] %s-side - %s %s",
            side,
            profit,
            asset,
        )

    def notify_breakeven_closed(self, position: Position) -> None:
        side = position.side.value.upper()
        logger.info(
            "[BREAKEVEN] %s-side closed at POC %s",
            side,
            position.entry_price,
        )

    def notify_cycle_completed(self, cycle: Cycle) -> None:
        logger.info(
            "[CYCLE COMPLETED] %s - ID: %s",
            cycle.pair,
            cycle.id[:8],
        )

    def notify_error(self, error: Exception, context: str) -> None:
        logger.error(
            "[ERROR] %s - %s: %s",
            context,
            type(error).__name__,
            str(error),
        )
