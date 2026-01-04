"""Main entry point for DICS"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path


def setup_logging(level: str = "INFO") -> None:
    """Configure logging"""
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def main() -> int:
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description="DICS - Dual-Inventory Cycle Strategy",
    )
    parser.add_argument(
        "--config",
        "-c",
        type=str,
        default="config/settings.yaml",
        help="Path to config file",
    )
    parser.add_argument(
        "--log-level",
        "-l",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # Live trading command
    live_parser = subparsers.add_parser("live", help="Run live trading")

    # Backtest command
    backtest_parser = subparsers.add_parser("backtest", help="Run backtest")
    backtest_parser.add_argument(
        "--start",
        type=str,
        required=True,
        help="Start date (YYYY-MM-DD)",
    )
    backtest_parser.add_argument(
        "--end",
        type=str,
        required=True,
        help="End date (YYYY-MM-DD)",
    )
    backtest_parser.add_argument(
        "--interval",
        type=int,
        default=60,
        help="Price check interval in seconds (default: 60)",
    )

    # Fetch data command
    fetch_parser = subparsers.add_parser("fetch", help="Fetch historical data")
    fetch_parser.add_argument(
        "--pair",
        type=str,
        required=True,
        help="Trading pair (e.g., BTCUSDT)",
    )
    fetch_parser.add_argument(
        "--start",
        type=str,
        required=True,
        help="Start date (YYYY-MM-DD)",
    )
    fetch_parser.add_argument(
        "--end",
        type=str,
        required=True,
        help="End date (YYYY-MM-DD)",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)

    config_path = Path(args.config)

    if args.command == "live":
        from dics.runners.live import main as live_main

        asyncio.run(live_main(str(config_path)))

    elif args.command == "backtest":
        from dics.runners.backtest import main as backtest_main

        backtest_main(str(config_path), args.start, args.end)

    elif args.command == "fetch":
        from scripts.fetch_historical_data import fetch_data

        fetch_data(args.pair, args.start, args.end, config_path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
