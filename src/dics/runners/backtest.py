"""Backtest runner"""

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from dics.adapters.backtest import BacktestExchange, HistoricalDataFeed, SimulatedClock
from dics.adapters.notifier import ConsoleNotifier
from dics.adapters.postgres import (
    PostgresCycleRepository,
    PostgresInventoryRepository,
    PostgresPositionRepository,
    PostgresTradeRepository,
)
from dics.adapters.postgres.repository import create_session
from dics.config import Settings
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.poc_calculator import POCCalculator
from dics.core.position_sizer import PositionSizer
from dics.core.strategy_engine import StrategyEngine
from dics.domain.entities import Inventory

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """Results of a backtest run"""

    start_date: datetime
    end_date: datetime
    initial_inventory: dict[str, Inventory]
    final_inventory: dict[str, Inventory]
    total_cycles: int
    completed_cycles: int
    stuck_cycles: int
    total_profit_quote: Decimal
    total_profit_base: Decimal
    duration_seconds: float


class BacktestRunner:
    """Runner for backtesting the strategy"""

    def __init__(
        self,
        settings: Settings,
        start_date: datetime,
        end_date: datetime,
        price_interval_seconds: int = 60,  # Check prices every minute
    ) -> None:
        self._settings = settings
        self._start_date = start_date
        self._end_date = end_date
        self._price_interval = price_interval_seconds

    def run(self) -> BacktestResult:
        """Run backtest and return results"""
        import time

        run_start = time.time()
        logger.info(
            "Starting backtest from %s to %s",
            self._start_date,
            self._end_date,
        )

        # Create database session (could use in-memory SQLite for faster backtests)
        session = create_session(self._settings.database.url)

        # Create repositories
        cycle_repo = PostgresCycleRepository(session)
        position_repo = PostgresPositionRepository(session)
        inventory_repo = PostgresInventoryRepository(session)

        # Create managers
        cycle_manager = CycleManager(cycle_repo, position_repo)
        inventory_manager = InventoryManager(inventory_repo)

        # Create backtest adapters
        clock = SimulatedClock(self._start_date)
        data_feed = HistoricalDataFeed(self._settings.backtest.data_dir)
        exchange = BacktestExchange(
            fee_rate=Decimal("0.001"),
            current_time_fn=clock.now,
        )
        notifier = ConsoleNotifier()

        # Load historical data for all pairs
        for pair in self._settings.strategy.pairs:
            data_feed.load_data(pair, self._start_date, self._end_date)
            exchange.configure_symbol(pair)

        # Create calculators
        poc_calculator = POCCalculator(data_feed, clock, self._settings.strategy)
        position_sizer = PositionSizer(
            inventory_manager, cycle_manager, self._settings.strategy
        )

        # Initialize inventory for each pair
        initial_inventories: dict[str, Inventory] = {}
        for pair in self._settings.strategy.pairs:
            if pair in self._settings.inventory:
                config = self._settings.inventory[pair]
                base_asset = pair.replace("USDT", "").replace("BUSD", "")
                quote_asset = "USDT" if "USDT" in pair else "BUSD"
                inventory = inventory_manager.initialize_inventory(
                    pair, base_asset, quote_asset, config
                )
                initial_inventories[pair] = inventory
                logger.info("Initialized inventory for %s", pair)

        # Create engine
        engine = StrategyEngine(
            cycle_manager=cycle_manager,
            inventory_manager=inventory_manager,
            poc_calculator=poc_calculator,
            position_sizer=position_sizer,
            exchange=exchange,
            data_feed=data_feed,
            clock=clock,
            notifier=notifier,
            config=self._settings.strategy,
        )

        # Run through historical data
        for pair in self._settings.strategy.pairs:
            price_series = data_feed.get_price_series(pair, self._price_interval)
            logger.info("Processing %d price points for %s", len(price_series), pair)

            for timestamp, price in price_series:
                # Advance clock to this timestamp
                clock.set_time(timestamp)

                # Update exchange price
                exchange.set_price(pair, price)

                # Emit price update to trigger strategy logic
                data_feed.emit_price_update(pair, price, timestamp)

        # Collect results
        final_inventories: dict[str, Inventory] = {}
        total_profit_quote = Decimal("0")
        total_profit_base = Decimal("0")

        for pair in self._settings.strategy.pairs:
            inv = inventory_manager.get_inventory(pair)
            if inv:
                final_inventories[pair] = inv
                initial = initial_inventories.get(pair)
                if initial:
                    total_profit_quote += inv.quote_total - initial.quote_total
                    total_profit_base += inv.base_total - initial.base_total

        # Count cycles
        total_cycles = 0
        completed_cycles = 0
        stuck_cycles = 0

        for pair in self._settings.strategy.pairs:
            open_cycles = cycle_manager.get_open_cycles(pair)
            stuck_cycles += len(open_cycles)
            # Note: We'd need to query all cycles to get total count
            # For now, just count open as stuck

        run_end = time.time()

        result = BacktestResult(
            start_date=self._start_date,
            end_date=self._end_date,
            initial_inventory=initial_inventories,
            final_inventory=final_inventories,
            total_cycles=total_cycles,
            completed_cycles=completed_cycles,
            stuck_cycles=stuck_cycles,
            total_profit_quote=total_profit_quote,
            total_profit_base=total_profit_base,
            duration_seconds=run_end - run_start,
        )

        self._print_results(result)
        session.close()

        return result

    def _print_results(self, result: BacktestResult) -> None:
        """Print backtest results summary"""
        logger.info("=" * 60)
        logger.info("BACKTEST RESULTS")
        logger.info("=" * 60)
        logger.info("Period: %s to %s", result.start_date, result.end_date)
        logger.info("Duration: %.2f seconds", result.duration_seconds)
        logger.info("-" * 60)

        for pair in result.final_inventory:
            initial = result.initial_inventory.get(pair)
            final = result.final_inventory[pair]

            if initial:
                quote_change = final.quote_total - initial.quote_total
                base_change = final.base_total - initial.base_total
                quote_pct = (quote_change / initial.quote_total * 100) if initial.quote_total else 0
                base_pct = (base_change / initial.base_total * 100) if initial.base_total else 0

                logger.info("%s:", pair)
                logger.info(
                    "  USDT: %s -> %s (%+.2f%%)",
                    initial.quote_total,
                    final.quote_total,
                    quote_pct,
                )
                logger.info(
                    "  %s: %s -> %s (%+.2f%%)",
                    final.base_asset,
                    initial.base_total,
                    final.base_total,
                    base_pct,
                )

        logger.info("-" * 60)
        logger.info("Total USDT profit: %s", result.total_profit_quote)
        logger.info("Total BTC profit: %s", result.total_profit_base)
        logger.info("Stuck cycles: %d", result.stuck_cycles)
        logger.info("=" * 60)


def main(
    config_path: str | None = None,
    start_date: str = "2024-01-01",
    end_date: str = "2024-12-31",
) -> BacktestResult:
    """Main entry point for backtesting"""
    from dics.config import get_settings

    settings = get_settings(Path(config_path) if config_path else None)

    start = datetime.fromisoformat(start_date)
    end = datetime.fromisoformat(end_date)

    runner = BacktestRunner(settings, start, end)
    return runner.run()


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    config = sys.argv[1] if len(sys.argv) > 1 else None
    start = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
    end = sys.argv[3] if len(sys.argv) > 3 else "2024-12-31"
    main(config, start, end)
