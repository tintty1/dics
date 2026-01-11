#!/usr/bin/env python3
"""DICS Backtest Runner.

Loads config, historical data, and runs the DICS strategy engine.

Usage:
    python -m dics.runners.backtest
    python -m dics.runners.backtest --config config/backtest.yaml
"""

import asyncio
import argparse
import logging
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from dics.domain.enums import PositionStatus, TradeSide

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Run DICS backtest on historical data",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config/backtest.yaml",
        help="Path to config file (default: config/backtest.yaml)",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=None,
        help="Start date for backtest (format: YYYY-MM-DD or YYYY-MM-DD HH:MM:SS)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="End date for backtest (format: YYYY-MM-DD or YYYY-MM-DD HH:MM:SS)",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging",
    )
    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="Reduce logging output",
    )
    return parser.parse_args()


def parse_date(date_str: str | None) -> datetime | None:
    """Parse a date string into a datetime object."""
    if date_str is None:
        return None

    # Try common date formats
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ]

    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue

    raise ValueError(f"Invalid date format: {date_str}. Use YYYY-MM-DD or YYYY-MM-DD HH:MM:SS")


async def run_backtest(
    config_path: str,
    verbose: bool = False,
    quiet: bool = False,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict:
    """Run the backtest and return results.

    Returns a dict with:
        - cycles_opened: number of cycles opened
        - cycles_completed: number of cycles completed
        - total_trades: number of trades executed
        - final_inventory: dict of final balances
        - pnl: total P&L in quote terms
        - duration: elapsed time for backtest
    """
    from dics.config import load_config
    from dics.adapters.backtest import (
        BacktestClock,
        BacktestExchange,
        BacktestDataFeed,
        InMemoryCycleRepository,
        InMemoryPositionRepository,
        InMemoryTradeRepository,
        InMemoryInventoryRepository,
    )
    from dics.adapters.policies import (
        SpacingCycleOpenPolicy,
        NoAveragingPolicy,
        TargetCloseLosingSidePolicy,
    )
    from dics.adapters.notifier import ConsoleNotifier
    from dics.core import (
        CycleManager,
        InventoryManager,
        POCCalculator,
        PositionSizer,
        StrategyEngine,
    )

    start_time = datetime.now()

    # Load config
    logger.info("Loading config from %s", config_path)
    config = load_config(config_path)

    # Set log level from config (but respect --quiet and --verbose flags)
    if verbose:
        logging.getLogger("dics").setLevel(logging.DEBUG)
    elif quiet:
        logging.getLogger("dics").setLevel(logging.WARNING)
    else:
        logging.getLogger("dics").setLevel(getattr(logging, config.log_level.upper(), logging.INFO))

    # Initialize backtest infrastructure
    clock = BacktestClock()
    exchange = BacktestExchange(config, clock)
    data_feed = BacktestDataFeed(config, clock, exchange)

    # Load historical data for each pair
    for pair in config.pair_symbols:
        pair_config = config.get_pair(pair)

        # Determine data file path
        data_dir = config.backtest.data_dir
        data_file = data_dir / f"Binance_{pair}_1h.csv"

        if not data_file.exists():
            logger.error("Data file not found: %s", data_file)
            raise FileNotFoundError(f"Data file not found: {data_file}")

        logger.info("Loading data from %s", data_file)
        candle_count = data_feed.load_data(pair, data_file)
        logger.info("Loaded %d candles for %s", candle_count, pair)

        # Filter by date range if specified
        if start_date is not None or end_date is not None:
            candle_count = data_feed.filter_by_date_range(pair, start_date, end_date)
            date_range_str = ""
            if start_date:
                date_range_str += f" from {start_date.strftime('%Y-%m-%d')}"
            if end_date:
                date_range_str += f" to {end_date.strftime('%Y-%m-%d')}"
            logger.info("Filtered to %d candles%s", candle_count, date_range_str)

        # Initialize exchange balances
        exchange.set_balance("BTC", pair_config.initial_base)
        exchange.set_balance("USDT", pair_config.initial_quote)

    # Initialize repositories
    cycle_repo = InMemoryCycleRepository()
    position_repo = InMemoryPositionRepository()
    trade_repo = InMemoryTradeRepository()
    inventory_repo = InMemoryInventoryRepository()

    # Initialize managers
    cycle_manager = CycleManager(cycle_repo, position_repo)
    inventory_manager = InventoryManager(inventory_repo)
    poc_calculator = POCCalculator(config, data_feed, clock)
    position_sizer = PositionSizer(config, inventory_manager, cycle_manager)

    # Initialize inventory for each pair
    for pair in config.pair_symbols:
        pair_config = config.get_pair(pair)

        # Parse asset names from pair (e.g., BTCUSDT -> BTC, USDT)
        if pair.endswith("USDT"):
            base_asset = pair[:-4]
            quote_asset = "USDT"
        elif pair.endswith("USDC"):
            base_asset = pair[:-4]
            quote_asset = "USDC"
        else:
            # Fallback: assume first 3 chars are base
            base_asset = pair[:3]
            quote_asset = pair[3:]

        inventory_manager.initialize_inventory(
            pair=pair,
            base_asset=base_asset,
            quote_asset=quote_asset,
            initial_base=pair_config.initial_base,
            initial_quote=pair_config.initial_quote,
        )
        logger.info(
            "Initialized inventory for %s: %s %s, %s %s",
            pair,
            pair_config.initial_base,
            base_asset,
            pair_config.initial_quote,
            quote_asset,
        )

    # Initialize policies
    cycle_open_policy = SpacingCycleOpenPolicy(config)
    averaging_policy = NoAveragingPolicy(config)
    close_losing_side_policy = TargetCloseLosingSidePolicy(config)

    # Initialize notifier
    notifier = ConsoleNotifier(verbose=False)

    # Pre-compute POCs for backtest efficiency
    logger.info("Pre-computing POCs (this may take a moment)...")
    for pair in config.pair_symbols:
        df = data_feed.get_candle_dataframe(pair)
        if df is not None:
            # Convert DataFrame rows to PriceUpdate objects for POC calculation
            from dics.domain import PriceUpdate

            candles = []
            for _, row in df.iterrows():
                candles.append(
                    PriceUpdate(
                        pair=pair,
                        price=row["close"],
                        open=row["open"],
                        high=row["high"],
                        low=row["low"],
                        close=row["close"],
                        volume=row["volume"],
                        open_timestamp=row["timestamp"].to_pydatetime(),
                        timestamp=row["timestamp"].to_pydatetime(),
                    )
                )

            poc_calculator.precompute_pocs(pair, candles)
            logger.info(
                "Pre-computed %d POCs for %s", len(poc_calculator._poc_cache.get(pair, {})), pair
            )

    # Create strategy engine
    engine = StrategyEngine(
        config=config,
        exchange=exchange,
        data_feed=data_feed,
        cycle_manager=cycle_manager,
        inventory_manager=inventory_manager,
        poc_calculator=poc_calculator,
        position_sizer=position_sizer,
        cycle_open_policy=cycle_open_policy,
        averaging_policy=averaging_policy,
        close_losing_side_policy=close_losing_side_policy,
        notifier=notifier,
        clock=clock,
    )

    # Run the strategy
    logger.info("Starting backtest...")
    await engine.run()

    # Calculate results
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    # Gather statistics
    all_cycles = cycle_repo.get_all()
    completed_cycles = cycle_repo.get_completed()
    all_trades = exchange.get_all_trades()

    # Calculate P&L
    # Initial value uses price at the START of the backtest
    # Final value uses price at the END of the backtest
    initial_base = Decimal("0")
    initial_quote = Decimal("0")
    final_base = Decimal("0")
    final_quote = Decimal("0")

    for pair in config.pair_symbols:
        pair_config = config.get_pair(pair)
        initial_base += pair_config.initial_base
        initial_quote += pair_config.initial_quote

        inventory = inventory_manager.get_inventory(pair)
        if inventory:
            final_base += inventory.base_real
            final_quote += inventory.quote_real

    # Get first and last prices from the data feed
    first_price = Decimal("0")
    last_price = Decimal("0")
    for pair in config.pair_symbols:
        df = data_feed.get_candle_dataframe(pair)
        if df is not None and len(df) > 0:
            first_price = Decimal(str(df.iloc[0]["close"]))
            last_price = Decimal(str(df.iloc[-1]["close"]))
            break  # Use first pair's prices

    # Calculate total value in quote terms
    # Initial value = initial_quote + (initial_base * price_at_start)
    # Final value = final_quote + (final_base * price_at_end)
    initial_value = initial_quote + (initial_base * first_price)
    final_value = final_quote + (final_base * last_price)
    pnl = final_value - initial_value
    pnl_pct = (pnl / initial_value * 100) if initial_value > 0 else Decimal("0")

    # Calculate total fees
    total_fees = sum((t.fee for t in all_trades), Decimal("0"))

    # Analyze cycle outcomes
    buy_side_wins = 0  # Buy side hit profit target (price went up from POC)
    sell_side_wins = 0  # Sell side hit profit target (price went down from POC)
    cycle_durations: list[float] = []  # Duration in hours for completed cycles
    cycle_profits: list[Decimal] = []  # Profit per completed cycle in quote terms

    for cycle in completed_cycles:
        # Determine winner based on which side took profit
        if cycle.buy_side and cycle.buy_side.status == PositionStatus.PROFIT_TAKEN:
            buy_side_wins += 1
        elif cycle.sell_side and cycle.sell_side.status == PositionStatus.PROFIT_TAKEN:
            sell_side_wins += 1

        # Calculate cycle duration
        if cycle.completed_at and cycle.created_at:
            duration_hours = (cycle.completed_at - cycle.created_at).total_seconds() / 3600
            cycle_durations.append(duration_hours)

        # Calculate cycle profit (profit target - fees on both sides)
        # Winner profit = position_size * profit_target_pct
        # Loser closes at breakeven, so net profit is winner's profit minus fees
        cycle_profit = Decimal("0")
        for side in [cycle.buy_side, cycle.sell_side]:
            if side and side.trades:
                for trade in side.trades:
                    # Buy trades cost quote, sell trades gain quote
                    if trade.side == TradeSide.BUY:
                        cycle_profit -= trade.value + trade.fee
                    else:
                        cycle_profit += trade.value - trade.fee
        cycle_profits.append(cycle_profit)

    # Calculate average and stats
    avg_cycle_profit = sum(cycle_profits) / len(cycle_profits) if cycle_profits else Decimal("0")
    avg_cycle_duration = sum(cycle_durations) / len(cycle_durations) if cycle_durations else 0.0
    min_cycle_duration = min(cycle_durations) if cycle_durations else 0.0
    max_cycle_duration = max(cycle_durations) if cycle_durations else 0.0

    results = {
        "cycles_opened": len(all_cycles),
        "cycles_completed": len(completed_cycles),
        "cycles_open": len(all_cycles) - len(completed_cycles),
        "total_trades": len(all_trades),
        "total_fees": total_fees,
        "initial_base": initial_base,
        "initial_quote": initial_quote,
        "final_base": final_base,
        "final_quote": final_quote,
        "first_price": first_price,
        "last_price": last_price,
        "initial_value": initial_value,
        "final_value": final_value,
        "pnl": pnl,
        "pnl_pct": pnl_pct,
        "duration_seconds": duration,
        # New metrics
        "buy_side_wins": buy_side_wins,
        "sell_side_wins": sell_side_wins,
        "avg_cycle_profit": avg_cycle_profit,
        "avg_cycle_duration_hours": avg_cycle_duration,
        "min_cycle_duration_hours": min_cycle_duration,
        "max_cycle_duration_hours": max_cycle_duration,
    }

    return results


def print_results(results: dict) -> None:
    """Print backtest results in a formatted way."""
    print("\n" + "=" * 60)
    print("DICS BACKTEST RESULTS")
    print("=" * 60)

    print("\nCYCLE STATISTICS:")
    print(f"  Cycles Opened:     {results['cycles_opened']:>10}")
    print(f"  Cycles Completed:  {results['cycles_completed']:>10}")
    print(f"  Cycles Still Open: {results['cycles_open']:>10}")

    # Win rate analysis
    total_completed = results["cycles_completed"]
    buy_wins = results.get("buy_side_wins", 0)
    sell_wins = results.get("sell_side_wins", 0)
    if total_completed > 0:
        buy_win_pct = buy_wins / total_completed * 100
        sell_win_pct = sell_wins / total_completed * 100
    else:
        buy_win_pct = sell_win_pct = 0.0

    print("\nWIN ANALYSIS:")
    print(f"  Buy Side Wins:     {buy_wins:>10} ({buy_win_pct:.1f}%)")
    print(f"  Sell Side Wins:    {sell_wins:>10} ({sell_win_pct:.1f}%)")
    print(f"  Avg Profit/Cycle:  {results.get('avg_cycle_profit', 0):>10.2f} USDT")

    # Cycle duration stats
    avg_dur = results.get("avg_cycle_duration_hours", 0)
    min_dur = results.get("min_cycle_duration_hours", 0)
    max_dur = results.get("max_cycle_duration_hours", 0)
    print("\nCYCLE DURATION:")
    print(f"  Average:           {avg_dur:>10.1f} hours ({avg_dur / 24:.1f} days)")
    print(f"  Minimum:           {min_dur:>10.1f} hours ({min_dur / 24:.1f} days)")
    print(f"  Maximum:           {max_dur:>10.1f} hours ({max_dur / 24:.1f} days)")

    print("\nTRADING STATISTICS:")
    print(f"  Total Trades:      {results['total_trades']:>10}")
    print(f"  Total Fees:        {results['total_fees']:>10.2f} USDT")

    print("\nINVENTORY:")
    print(f"  Initial BTC:       {results['initial_base']:>10.4f}")
    print(f"  Final BTC:         {results['final_base']:>10.4f}")
    print(f"  BTC Change:        {results['final_base'] - results['initial_base']:>+10.4f}")
    print(f"  Initial USDT:      {results['initial_quote']:>10.2f}")
    print(f"  Final USDT:        {results['final_quote']:>10.2f}")
    print(f"  USDT Change:       {results['final_quote'] - results['initial_quote']:>+10.2f}")

    print("\nPERFORMANCE:")
    print(f"  Start Price:       {results['first_price']:>10.2f} USDT/BTC")
    print(f"  End Price:         {results['last_price']:>10.2f} USDT/BTC")
    print(f"  Initial Value:     {results['initial_value']:>10.2f} USDT")
    print(f"  Final Value:       {results['final_value']:>10.2f} USDT")
    print(f"  P&L:               {results['pnl']:>+10.2f} USDT ({results['pnl_pct']:+.2f}%)")

    print(f"\nBacktest Duration: {results['duration_seconds']:.1f} seconds")
    print("=" * 60 + "\n")


def main() -> int:
    """Main entry point."""
    args = parse_args()

    try:
        # Parse date arguments
        start_date = parse_date(args.start_date)
        end_date = parse_date(args.end_date)

        results = asyncio.run(
            run_backtest(
                args.config,
                args.verbose,
                args.quiet,
                start_date=start_date,
                end_date=end_date,
            )
        )
        print_results(results)
        return 0
    except KeyboardInterrupt:
        logger.info("Backtest interrupted by user")
        return 1
    except Exception as e:
        logger.exception("Backtest failed: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
