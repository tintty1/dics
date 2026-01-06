"""Backtest runner with CLI support"""

import argparse
import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from dics.adapters.backtest import (
    BacktestExchange,
    HistoricalDataFeed,
    InMemoryCycleRepository,
    InMemoryInventoryRepository,
    InMemoryPositionRepository,
    InMemoryTradeRepository,
    SimulatedClock,
)
from dics.adapters.notifier import ConsoleNotifier
from dics.adapters.policies.default import (
    FixedQuantityAveragingPolicy,
    NoAveragingPolicy,
    SpacingCycleOpenPolicy,
    TargetCloseLosingSidePolicy,
)
from dics.config import PairInventoryConfig, Settings, StrategyConfig
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.poc_calculator import POCCalculator
from dics.core.position_sizer import PositionSizer
from dics.core.strategy_engine import StrategyEngine
from dics.domain.entities import Inventory
from dics.domain.value_objects import CycleStatus

from dics.ports.notifier import Notifier

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """Results of a backtest run"""

    start_date: datetime
    end_date: datetime
    initial_base: Decimal
    initial_quote: Decimal
    final_base: Decimal
    final_quote: Decimal
    total_cycles: int
    completed_cycles: int
    open_cycles: int
    total_profit_quote: Decimal
    total_profit_base: Decimal
    duration_seconds: float
    price_points_processed: int
    trades_executed: int = 0
    config: dict = field(default_factory=dict)


class BacktestRunner:
    """Runner for backtesting the strategy with in-memory storage"""

    def __init__(
        self,
        pair: str,
        data_file: Path,
        initial_base: Decimal,
        initial_quote: Decimal,
        cycle_spacing_pct: Decimal = Decimal("5"),
        profit_target_pct: Decimal = Decimal("5"),
        lose_side_target_pct: Decimal = Decimal("0"),
        lose_side_auto_close_days: int | None = None,
        max_cycles: int = 10,
        fee_rate: Decimal = Decimal("0.001"),
        averaging_enabled: bool = False,
        averaging_trigger_pct: Decimal = Decimal("2"),
        volume_lookback_days: int = 3,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        verbose: bool = False,
    ) -> None:
        self.pair = pair
        self.data_file = data_file
        self.initial_base = initial_base
        self.initial_quote = initial_quote
        self.cycle_spacing_pct = cycle_spacing_pct
        self.profit_target_pct = profit_target_pct
        self.lose_side_target_pct = lose_side_target_pct
        self.lose_side_auto_close_days = lose_side_auto_close_days
        self.max_cycles = max_cycles
        self.fee_rate = fee_rate
        self.averaging_enabled = averaging_enabled
        self.averaging_trigger_pct = averaging_trigger_pct
        self.volume_lookback_days = volume_lookback_days
        self.start_date = start_date
        self.end_date = end_date
        self.verbose = verbose

    def run(self) -> BacktestResult:
        """Run backtest and return results"""
        run_start = time.time()

        # Create in-memory repositories
        cycle_repo = InMemoryCycleRepository()
        position_repo = InMemoryPositionRepository()
        trade_repo = InMemoryTradeRepository()
        inventory_repo = InMemoryInventoryRepository()

        # Create managers
        cycle_manager = CycleManager(cycle_repo, position_repo)
        inventory_manager = InventoryManager(inventory_repo)

        # Load data
        data_feed = HistoricalDataFeed()

        if self.data_file.is_dir():
            rows = data_feed.load_csv_directory(
                self.pair,
                self.data_file,
                start=self.start_date,
                end=self.end_date,
            )
        else:
            rows = data_feed.load_csv(
                self.pair,
                self.data_file,
                start=self.start_date,
                end=self.end_date,
            )

        if rows == 0:
            raise ValueError(f"No data loaded from {self.data_file}")

        data_range = data_feed.get_data_range(self.pair)
        if not data_range:
            raise ValueError("Failed to determine data range")

        actual_start, actual_end = data_range
        logger.info(
            "Loaded %d data points from %s to %s",
            rows,
            actual_start,
            actual_end,
        )

        # Create clock starting at data start
        clock = SimulatedClock(actual_start)

        # Create exchange
        exchange = BacktestExchange(
            fee_rate=self.fee_rate,
            current_time_fn=clock.now,
        )
        exchange.configure_symbol(self.pair)

        # Create notifier
        notifier = ConsoleNotifier() if self.verbose else SilentNotifier()

        # Create strategy config
        config = StrategyConfig(
            pairs=[self.pair],
            volume_profile_lookback_days=self.volume_lookback_days,
            cycle_spacing_pct=self.cycle_spacing_pct,
            profit_target_pct=self.profit_target_pct,
            lose_side_target_pct=self.lose_side_target_pct,
            max_cycles=self.max_cycles,
        )

        # Create POC calculator and position sizer
        poc_calculator = POCCalculator(data_feed, clock, config)
        position_sizer = PositionSizer(inventory_manager, cycle_manager, config)

        # Create policies
        cycle_open_policy = SpacingCycleOpenPolicy(self.cycle_spacing_pct)

        if self.averaging_enabled:
            averaging_policy = FixedQuantityAveragingPolicy(self.averaging_trigger_pct)
        else:
            averaging_policy = NoAveragingPolicy()

        close_policy = TargetCloseLosingSidePolicy(
            target_pct=self.lose_side_target_pct,
            tolerance_pct=Decimal("0.1"),
            auto_close_days=self.lose_side_auto_close_days,
        )

        # Initialize inventory
        base_asset = self.pair.replace("USDT", "").replace("BUSD", "")
        quote_asset = "USDT" if "USDT" in self.pair else "BUSD"

        initial_inventory = Inventory(
            id=f"inv-{self.pair}",
            pair=self.pair,
            base_asset=base_asset,
            quote_asset=quote_asset,
            base_total=self.initial_base,
            quote_total=self.initial_quote,
            base_reserve=Decimal("0"),
            quote_reserve=Decimal("0"),
        )
        inventory_repo.save(initial_inventory)

        # Connect inventory manager to cycle manager for computing available
        inventory_manager.set_cycle_manager(cycle_manager)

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
            config=config,
            cycle_open_policy=cycle_open_policy,
            averaging_policy=averaging_policy,
            close_losing_side_policy=close_policy,
        )

        # Subscribe to price updates (bypass start() since we drive the loop)
        engine._running = True
        data_feed.subscribe_price(self.pair, engine._on_price_update)

        # Process price series
        price_series = data_feed.get_price_series(self.pair)
        logger.info("Processing %d price points for %s", len(price_series), self.pair)

        for i, (timestamp, price) in enumerate(price_series):
            # Advance clock
            clock.set_time(timestamp)

            # Update exchange price
            exchange.set_price(self.pair, price)

            # Emit price update (triggers engine logic)
            data_feed.emit_price_update(self.pair, price, timestamp)

            # Progress logging
            if self.verbose and i % 10000 == 0 and i > 0:
                logger.info("Processed %d/%d price points", i, len(price_series))

        # Collect results
        final_inventory = inventory_repo.get(self.pair)
        if not final_inventory:
            raise ValueError("Failed to get final inventory")

        # Get available amounts (real - reserved from open cycles)
        available_base, available_quote = inventory_manager.get_available(self.pair)

        # Debug: print inventory details
        logger.info(
            "Final inventory: base_total=%s, base_available=%s, quote_total=%s, quote_available=%s",
            final_inventory.base_total,
            available_base,
            final_inventory.quote_total,
            available_quote,
        )

        all_cycles = cycle_repo.get_all()
        completed = [c for c in all_cycles if c.status == CycleStatus.COMPLETED]
        open_cycles = [c for c in all_cycles if c.status == CycleStatus.OPEN]

        run_end = time.time()

        result = BacktestResult(
            start_date=actual_start,
            end_date=actual_end,
            initial_base=self.initial_base,
            initial_quote=self.initial_quote,
            final_base=final_inventory.base_total,
            final_quote=final_inventory.quote_total,
            total_cycles=len(all_cycles),
            completed_cycles=len(completed),
            open_cycles=len(open_cycles),
            total_profit_quote=final_inventory.quote_total - self.initial_quote,
            total_profit_base=final_inventory.base_total - self.initial_base,
            duration_seconds=run_end - run_start,
            price_points_processed=len(price_series),
            config={
                "pair": self.pair,
                "cycle_spacing_pct": str(self.cycle_spacing_pct),
                "profit_target_pct": str(self.profit_target_pct),
                "lose_side_target_pct": str(self.lose_side_target_pct),
                "max_cycles": self.max_cycles,
                "fee_rate": str(self.fee_rate),
                "averaging_enabled": self.averaging_enabled,
            },
        )

        return result


class SilentNotifier(Notifier):
    """Notifier that does nothing (for quiet backtest runs)"""

    def notify_cycle_opened(self, cycle) -> None:
        pass

    def notify_profit_taken(self, position, profit) -> None:
        pass

    def notify_position_closed(self, position) -> None:
        pass

    def notify_cycle_completed(self, cycle) -> None:
        pass

    def notify_error(self, error, context) -> None:
        logger.error("Error in %s: %s", context, error)


def print_results(result: BacktestResult) -> None:
    """Print backtest results summary"""
    print("\n" + "=" * 60)
    print("BACKTEST RESULTS")
    print("=" * 60)
    print(f"Period: {result.start_date} to {result.end_date}")
    print(f"Duration: {result.duration_seconds:.2f} seconds")
    print(f"Price points: {result.price_points_processed:,}")
    print("-" * 60)

    # Inventory changes
    quote_change = result.final_quote - result.initial_quote
    base_change = result.final_base - result.initial_base
    quote_pct = (
        (quote_change / result.initial_quote * 100) if result.initial_quote else Decimal("0")
    )
    base_pct = (base_change / result.initial_base * 100) if result.initial_base else Decimal("0")

    print(
        f"USDT: {result.initial_quote:,.2f} -> {result.final_quote:,.2f} ({quote_change:+,.2f}, {quote_pct:+.2f}%)"
    )
    print(
        f"BTC:  {result.initial_base:.6f} -> {result.final_base:.6f} ({base_change:+.6f}, {base_pct:+.2f}%)"
    )
    print("-" * 60)
    print(f"Total cycles: {result.total_cycles}")
    print(f"Completed: {result.completed_cycles}")
    print(f"Still open: {result.open_cycles}")
    print("-" * 60)
    print(
        f"Config: spacing={result.config.get('cycle_spacing_pct')}%, "
        f"target={result.config.get('profit_target_pct')}%, "
        f"fee={result.config.get('fee_rate')}"
    )
    print("=" * 60 + "\n")


def parse_args() -> argparse.Namespace:
    """Parse command line arguments"""
    parser = argparse.ArgumentParser(
        description="DICS Backtest Runner",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    # Required arguments
    parser.add_argument(
        "data_file",
        type=Path,
        help="Path to CSV file or directory with CSV files",
    )

    # Optional arguments
    parser.add_argument(
        "--pair",
        type=str,
        default="BTCUSDT",
        help="Trading pair",
    )
    parser.add_argument(
        "--initial-base",
        type=Decimal,
        default=Decimal("1"),
        help="Initial base asset amount (e.g., BTC)",
    )
    parser.add_argument(
        "--initial-quote",
        type=Decimal,
        default=Decimal("100000"),
        help="Initial quote asset amount (e.g., USDT)",
    )
    parser.add_argument(
        "--spacing",
        type=Decimal,
        default=Decimal("5"),
        dest="cycle_spacing_pct",
        help="Cycle spacing percentage",
    )
    parser.add_argument(
        "--target",
        type=Decimal,
        default=Decimal("5"),
        dest="profit_target_pct",
        help="Profit target percentage",
    )
    parser.add_argument(
        "--lose-target",
        type=Decimal,
        default=Decimal("0"),
        dest="lose_side_target_pct",
        help="Losing side target: 0=breakeven, 1=1%% profit, -1=accept 1%% loss",
    )
    parser.add_argument(
        "--auto-close-days",
        type=int,
        default=None,
        dest="lose_side_auto_close_days",
        help="Auto-close losing side after N days (default: disabled)",
    )
    parser.add_argument(
        "--max-cycles",
        type=int,
        default=10,
        help="Maximum concurrent cycles",
    )
    parser.add_argument(
        "--fee",
        type=Decimal,
        default=Decimal("0.001"),
        dest="fee_rate",
        help="Trading fee rate (0.001 = 0.1%%)",
    )
    parser.add_argument(
        "--averaging",
        action="store_true",
        dest="averaging_enabled",
        help="Enable averaging into losing positions",
    )
    parser.add_argument(
        "--avg-trigger",
        type=Decimal,
        default=Decimal("2"),
        dest="averaging_trigger_pct",
        help="Averaging trigger percentage",
    )
    parser.add_argument(
        "--lookback",
        type=int,
        default=3,
        dest="volume_lookback_days",
        help="Volume profile lookback days for POC",
    )
    parser.add_argument(
        "--start",
        type=str,
        default=None,
        help="Start date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--end",
        type=str,
        default=None,
        help="End date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Verbose output",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )

    return parser.parse_args()


def main() -> int:
    """Main entry point"""
    args = parse_args()

    # Setup logging
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    # Parse dates
    start_date = None
    end_date = None
    if args.start:
        start_date = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    if args.end:
        end_date = datetime.fromisoformat(args.end).replace(tzinfo=UTC)

    # Validate data file
    if not args.data_file.exists():
        logger.error("Data file/directory not found: %s", args.data_file)
        return 1

    # Create and run backtest
    runner = BacktestRunner(
        pair=args.pair,
        data_file=args.data_file,
        initial_base=args.initial_base,
        initial_quote=args.initial_quote,
        cycle_spacing_pct=args.cycle_spacing_pct,
        profit_target_pct=args.profit_target_pct,
        lose_side_target_pct=args.lose_side_target_pct,
        lose_side_auto_close_days=args.lose_side_auto_close_days,
        max_cycles=args.max_cycles,
        fee_rate=args.fee_rate,
        averaging_enabled=args.averaging_enabled,
        averaging_trigger_pct=args.averaging_trigger_pct,
        volume_lookback_days=args.volume_lookback_days,
        start_date=start_date,
        end_date=end_date,
        verbose=args.verbose,
    )

    try:
        result = runner.run()
        print_results(result)
        return 0
    except Exception as e:
        logger.exception("Backtest failed: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
