"""Live trading runner"""

import asyncio
import logging
import signal

from sqlalchemy.orm import Session

from dics.adapters.binance import BinanceDataFeed, BinanceExchange
from dics.adapters.backtest.clock import RealClock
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

logger = logging.getLogger(__name__)


class LiveRunner:
    """Runner for live trading"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: StrategyEngine | None = None
        self._session: Session | None = None

    async def run(self) -> None:
        """Start live trading"""
        logger.info("Starting live trading runner")

        # Create database session
        self._session = create_session(self._settings.database.url)

        # Create repositories
        cycle_repo = PostgresCycleRepository(self._session)
        position_repo = PostgresPositionRepository(self._session)
        trade_repo = PostgresTradeRepository(self._session)
        inventory_repo = PostgresInventoryRepository(self._session)

        # Create managers
        cycle_manager = CycleManager(cycle_repo, position_repo)
        inventory_manager = InventoryManager(inventory_repo)

        # Create adapters
        clock = RealClock()
        exchange = BinanceExchange(self._settings.exchange)
        data_feed = BinanceDataFeed(self._settings.exchange)
        notifier = ConsoleNotifier()

        # Create calculators
        poc_calculator = POCCalculator(data_feed, clock, self._settings.strategy)
        position_sizer = PositionSizer(
            inventory_manager, cycle_manager, self._settings.strategy
        )

        # Initialize inventory for each pair if not exists
        for pair in self._settings.strategy.pairs:
            if inventory_manager.get_inventory(pair) is None:
                if pair in self._settings.inventory:
                    config = self._settings.inventory[pair]
                    # Extract base and quote assets from pair (e.g., BTCUSDT -> BTC, USDT)
                    base_asset = pair.replace("USDT", "").replace("BUSD", "")
                    quote_asset = "USDT" if "USDT" in pair else "BUSD"
                    inventory_manager.initialize_inventory(
                        pair, base_asset, quote_asset, config
                    )
                    logger.info("Initialized inventory for %s", pair)
                else:
                    logger.warning("No inventory config for %s", pair)

        # Create engine
        self._engine = StrategyEngine(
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

        # Setup signal handlers
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, lambda: asyncio.create_task(self.stop()))

        # Start engine
        await self._engine.start()

        # Keep running until stopped
        while self._engine._running:
            await asyncio.sleep(1)

    async def stop(self) -> None:
        """Stop live trading gracefully"""
        logger.info("Stopping live trading runner")
        if self._engine:
            await self._engine.stop()
        if self._session:
            self._session.close()


async def main(config_path: str | None = None) -> None:
    """Main entry point for live trading"""
    from pathlib import Path

    from dics.config import get_settings

    settings = get_settings(Path(config_path) if config_path else None)
    runner = LiveRunner(settings)
    await runner.run()


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    config = sys.argv[1] if len(sys.argv) > 1 else None
    asyncio.run(main(config))
