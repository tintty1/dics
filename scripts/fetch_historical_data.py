"""Script to fetch historical trade data from Binance"""

import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
from binance.client import Client

from dics.config import get_settings

logger = logging.getLogger(__name__)


def fetch_data(
    pair: str,
    start_date: str,
    end_date: str,
    config_path: Path | None = None,
) -> None:
    """
    Fetch historical trade data from Binance and save to parquet files.

    Args:
        pair: Trading pair (e.g., BTCUSDT)
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
        config_path: Path to config file
    """
    settings = get_settings(config_path)

    client = Client(
        api_key=settings.exchange.api_key,
        api_secret=settings.exchange.api_secret,
        testnet=settings.exchange.testnet,
    )

    start = datetime.fromisoformat(start_date)
    end = datetime.fromisoformat(end_date)

    # Create output directory
    output_dir = settings.backtest.data_dir / pair
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Fetching trades for %s from %s to %s", pair, start, end)

    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)

    all_trades = []
    last_id = 0
    batch_count = 0

    while True:
        if last_id == 0:
            trades = client.get_aggregate_trades(
                symbol=pair,
                startTime=start_ms,
                endTime=end_ms,
                limit=1000,
            )
        else:
            trades = client.get_aggregate_trades(
                symbol=pair,
                fromId=last_id + 1,
                limit=1000,
            )

        if not trades:
            break

        for trade in trades:
            trade_time = datetime.fromtimestamp(trade["T"] / 1000)

            if trade_time > end:
                break

            if trade_time >= start:
                all_trades.append(
                    {
                        "timestamp": trade_time,
                        "price": Decimal(trade["p"]),
                        "quantity": Decimal(trade["q"]),
                        "trade_id": trade["a"],
                    }
                )

            last_id = trade["a"]

        batch_count += 1
        if batch_count % 100 == 0:
            logger.info("Fetched %d trades so far...", len(all_trades))

        if len(trades) < 1000:
            break

        # Check if we've gone past end date
        if trades and datetime.fromtimestamp(trades[-1]["T"] / 1000) > end:
            break

    logger.info("Total trades fetched: %d", len(all_trades))

    if not all_trades:
        logger.warning("No trades found")
        return

    # Convert to DataFrame
    df = pd.DataFrame(all_trades)

    # Save by month for easier loading
    df["year_month"] = df["timestamp"].dt.to_period("M")

    for period, group in df.groupby("year_month"):
        filename = f"trades_{period.year}_{period.month:02d}.parquet"
        filepath = output_dir / filename
        group.drop(columns=["year_month"]).to_parquet(filepath, index=False)
        logger.info("Saved %d trades to %s", len(group), filepath)

    logger.info("Done!")


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)

    if len(sys.argv) < 4:
        print("Usage: python fetch_historical_data.py PAIR START_DATE END_DATE [CONFIG_PATH]")
        print("Example: python fetch_historical_data.py BTCUSDT 2024-01-01 2024-12-31")
        sys.exit(1)

    pair = sys.argv[1]
    start = sys.argv[2]
    end = sys.argv[3]
    config = Path(sys.argv[4]) if len(sys.argv) > 4 else None

    fetch_data(pair, start, end, config)
