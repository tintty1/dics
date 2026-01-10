"""BacktestDataFeed - reads historical data for backtesting."""

from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd

from dics.config import Config
from dics.domain import PriceUpdate
from dics.ports import DataFeed
from dics.adapters.backtest.clock import BacktestClock
from dics.adapters.backtest.exchange import BacktestExchange


class BacktestDataFeed(DataFeed):
    """Reads historical OHLCV data and replays it for backtesting.

    Simulates price movement within each candle:
    - Green candle (close > open): open -> low -> high -> close
    - Red candle (close <= open): open -> high -> low -> close
    """

    def __init__(
        self,
        config: Config,
        clock: BacktestClock,
        exchange: BacktestExchange,
    ):
        self.config = config
        self.clock = clock
        self.exchange = exchange

        # Loaded candle data per pair
        self._candles: dict[str, pd.DataFrame] = {}
        self._current_idx: dict[str, int] = {}

    def load_data(self, pair: str, filepath: str | Path) -> int:
        """Load historical data from CSV file. Returns number of candles loaded."""
        filepath = Path(filepath)

        df = pd.read_csv(filepath)

        # Normalize column names
        df.columns = df.columns.str.lower().str.strip()

        # Parse timestamp - prefer date column as it's cleaner
        if "date" in df.columns:
            df["timestamp"] = pd.to_datetime(df["date"], format="mixed")
        elif "unix" in df.columns:
            # Unix timestamp - handle both milliseconds and microseconds
            # Normalize to milliseconds if needed (16 digits = microseconds)
            unix_col = df["unix"].astype(str)
            if unix_col.str.len().max() > 13:
                # Has microsecond timestamps, convert to ms
                df["unix_normalized"] = df["unix"] // 1000
                df["timestamp"] = pd.to_datetime(df["unix_normalized"], unit="ms")
            else:
                df["timestamp"] = pd.to_datetime(df["unix"], unit="ms")
        else:
            raise ValueError("Could not find timestamp column in data")

        # Ensure required columns exist
        required = ["open", "high", "low", "close"]
        for col in required:
            if col not in df.columns:
                raise ValueError(f"Missing required column: {col}")

        # Handle volume column - may be named differently
        if "volume btc" in df.columns:
            df["volume"] = df["volume btc"]
        elif "volume" not in df.columns:
            df["volume"] = Decimal("0")

        # Sort by timestamp ascending
        df = df.sort_values("timestamp").reset_index(drop=True)

        # Convert to Decimal for precision
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].apply(lambda x: Decimal(str(x)))

        self._candles[pair] = df
        self._current_idx[pair] = 0

        return len(df)

    async def subscribe_price(self, pair: str) -> AsyncIterator[PriceUpdate]:
        """Replay historical candles as price updates.

        For each candle, yields 4 price points simulating intra-candle movement.
        """
        if pair not in self._candles:
            raise ValueError(f"No data loaded for pair: {pair}")

        df = self._candles[pair]

        for idx, row in df.iterrows():
            candle_time = row["timestamp"].to_pydatetime()
            open_price = row["open"]
            high_price = row["high"]
            low_price = row["low"]
            close_price = row["close"]
            volume = row["volume"]

            # Determine candle direction
            is_green = close_price > open_price

            # Define price sequence within candle
            if is_green:
                # Green candle: open -> low -> high -> close
                price_sequence = [open_price, low_price, high_price, close_price]
            else:
                # Red candle: open -> high -> low -> close
                price_sequence = [open_price, high_price, low_price, close_price]

            # Yield price updates for each point in the sequence
            for i, price in enumerate(price_sequence):
                # Set the current time and price
                self.clock.set_time(candle_time)
                self.exchange.set_price(pair, price)

                yield PriceUpdate(
                    pair=pair,
                    price=price,
                    open=open_price,
                    high=high_price,
                    low=low_price,
                    close=close_price,
                    volume=volume,
                    open_timestamp=candle_time,
                    timestamp=candle_time,
                )

            self._current_idx[pair] = int(idx) + 1

    async def get_current_price(self, pair: str) -> Decimal:
        """Get the current simulated price."""
        return self.exchange.get_current_price(pair)

    async def get_candles(
        self,
        pair: str,
        start: datetime,
        end: datetime,
    ) -> list[PriceUpdate]:
        """Get historical candles in a date range."""
        if pair not in self._candles:
            return []

        df = self._candles[pair]

        # Filter by date range
        mask = (df["timestamp"] >= start) & (df["timestamp"] <= end)
        filtered = df[mask]

        updates = []
        for _, row in filtered.iterrows():
            updates.append(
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

        return updates

    def get_loaded_candle_count(self, pair: str) -> int:
        """Get number of candles loaded for a pair."""
        if pair not in self._candles:
            return 0
        return len(self._candles[pair])

    def get_candle_dataframe(self, pair: str) -> pd.DataFrame | None:
        """Get raw candle DataFrame for analysis."""
        return self._candles.get(pair)

    def filter_by_date_range(
        self,
        pair: str,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> int:
        """Filter loaded candles to a date range. Returns number of candles remaining.

        Args:
            pair: Trading pair to filter
            start_date: Include candles on or after this date (inclusive)
            end_date: Include candles on or before this date (inclusive)

        Returns:
            Number of candles after filtering
        """
        if pair not in self._candles:
            return 0

        df = self._candles[pair]

        if start_date is not None:
            df = df[df["timestamp"] >= start_date]

        if end_date is not None:
            df = df[df["timestamp"] <= end_date]

        # Reset index after filtering
        df = df.reset_index(drop=True)
        self._candles[pair] = df
        self._current_idx[pair] = 0

        return len(df)
