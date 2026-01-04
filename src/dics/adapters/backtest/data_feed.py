"""Historical data feed for backtesting"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd

from dics.domain.value_objects import PriceUpdate, TradeData
from dics.ports.data_feed import DataFeed


def _parse_unix_timestamp(series: pd.Series) -> pd.Series:
    """
    Parse Unix timestamps that may be in milliseconds or microseconds.

    Heuristic: If value as ms gives year > 2100, it's likely microseconds.
    - 4102444800000 ms = 2100-01-01
    - Values above this when parsed as ms are actually microseconds
    """
    numeric = pd.to_numeric(series, errors="coerce")

    # Threshold: 2100-01-01 in milliseconds
    # Any value larger than this is microseconds (would give year > 2100 if parsed as ms)
    threshold_ms = 4102444800000  # 2100-01-01 00:00:00 UTC in ms

    is_microseconds = numeric > threshold_ms

    # Convert μs to ms by dividing by 1e3
    ms_values = numeric.copy()
    ms_values[is_microseconds] = numeric[is_microseconds] / 1e3

    return pd.to_datetime(ms_values, unit="ms", utc=True)


class HistoricalDataFeed(DataFeed):
    """
    Data feed that reads from historical data files.
    Supports CSV files with OHLCV data.

    Expected CSV format:
        Unix,Date,Symbol,Open,High,Low,Close,Volume BTC,Volume USDT,tradecount
        1767484740000,2026-01-03 23:59:00,BTCUSDT,90628.0,90628.01,...
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = data_dir
        self._callbacks: dict[str, Callable[[PriceUpdate], None]] = {}
        self._current_prices: dict[str, Decimal] = {}
        self._ohlcv_data: dict[str, pd.DataFrame] = {}

    def load_csv(
        self,
        pair: str,
        file_path: Path,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> int:
        """
        Load OHLCV data from a CSV file.

        Args:
            pair: Trading pair (e.g., "BTCUSDT")
            file_path: Path to CSV file
            start: Optional start datetime filter
            end: Optional end datetime filter

        Returns:
            Number of rows loaded
        """
        df = pd.read_csv(file_path)

        # Parse timestamp - handle both Unix ms/ns and Date string
        if "Unix" in df.columns:
            df["timestamp"] = _parse_unix_timestamp(df["Unix"])
        elif "Date" in df.columns:
            df["timestamp"] = pd.to_datetime(df["Date"], utc=True)
        else:
            raise ValueError("CSV must have 'Unix' or 'Date' column")

        # Validate required OHLC columns
        for col in ["Open", "High", "Low", "Close"]:
            if col not in df.columns:
                raise ValueError(f"CSV must have '{col}' column")

        # Get volume - try different column names
        if "Volume BTC" in df.columns:
            df["volume"] = df["Volume BTC"]
        elif "Volume" in df.columns:
            df["volume"] = df["Volume"]
        else:
            df["volume"] = 0

        # Filter by time range
        if start:
            start_utc = start if start.tzinfo else start.replace(tzinfo=UTC)
            df = df[df["timestamp"] >= start_utc]
        if end:
            end_utc = end if end.tzinfo else end.replace(tzinfo=UTC)
            df = df[df["timestamp"] <= end_utc]

        # Sort by timestamp ascending
        df = df.sort_values("timestamp").reset_index(drop=True)

        # Keep OHLCV columns
        df = df[["timestamp", "Open", "High", "Low", "Close", "volume"]].copy()
        df.columns = ["timestamp", "open", "high", "low", "close", "volume"]

        self._ohlcv_data[pair] = df
        return len(df)

    def load_csv_directory(
        self,
        pair: str,
        directory: Path,
        pattern: str = "*.csv",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> int:
        """
        Load and concatenate multiple CSV files from a directory.

        Args:
            pair: Trading pair
            directory: Directory containing CSV files
            pattern: Glob pattern for files (default: *.csv)
            start: Optional start datetime filter
            end: Optional end datetime filter

        Returns:
            Total number of rows loaded
        """
        all_dfs = []

        for csv_file in sorted(directory.glob(pattern)):
            df = pd.read_csv(csv_file)

            # Parse timestamp
            if "Unix" in df.columns:
                df["timestamp"] = _parse_unix_timestamp(df["Unix"])
            elif "Date" in df.columns:
                df["timestamp"] = pd.to_datetime(df["Date"], utc=True)
            else:
                continue  # Skip files without timestamp

            # Skip if missing OHLC
            if not all(col in df.columns for col in ["Open", "High", "Low", "Close"]):
                continue

            if "Volume BTC" in df.columns:
                df["volume"] = df["Volume BTC"]
            elif "Volume" in df.columns:
                df["volume"] = df["Volume"]
            else:
                df["volume"] = 0

            df = df[["timestamp", "Open", "High", "Low", "Close", "volume"]]
            df.columns = ["timestamp", "open", "high", "low", "close", "volume"]
            all_dfs.append(df)

        if not all_dfs:
            self._ohlcv_data[pair] = pd.DataFrame(
                columns=["timestamp", "open", "high", "low", "close", "volume"]
            )
            return 0

        df = pd.concat(all_dfs, ignore_index=True)
        df = df.sort_values("timestamp").reset_index(drop=True)

        # Filter by time range
        if start:
            start_utc = start if start.tzinfo else start.replace(tzinfo=UTC)
            df = df[df["timestamp"] >= start_utc]
        if end:
            end_utc = end if end.tzinfo else end.replace(tzinfo=UTC)
            df = df[df["timestamp"] <= end_utc]

        self._ohlcv_data[pair] = df
        return len(df)

    def subscribe_price(
        self,
        pair: str,
        callback: Callable[[PriceUpdate], None],
    ) -> None:
        """Register callback for price updates"""
        self._callbacks[pair] = callback

    def unsubscribe_price(self, pair: str) -> None:
        """Unregister callback"""
        if pair in self._callbacks:
            del self._callbacks[pair]

    def get_current_price(self, pair: str) -> Decimal:
        """Get current price (last known price)"""
        return self._current_prices.get(pair, Decimal("0"))

    def set_current_price(self, pair: str, price: Decimal) -> None:
        """Set current price (called by backtest runner)"""
        self._current_prices[pair] = price

    def get_trades(
        self,
        pair: str,
        start: datetime,
        end: datetime,
    ) -> list[TradeData]:
        """
        Get historical trades for a time range.
        Uses OHLCV data, treating each bar as a single trade at close price.
        """
        if pair not in self._ohlcv_data:
            return []

        df = self._ohlcv_data[pair]
        start_utc = start if start.tzinfo else start.replace(tzinfo=UTC)
        end_utc = end if end.tzinfo else end.replace(tzinfo=UTC)

        mask = (df["timestamp"] >= start_utc) & (df["timestamp"] <= end_utc)
        filtered = df[mask]

        return [
            TradeData(
                price=Decimal(str(row["close"])),
                quantity=Decimal(str(row["volume"])) if row["volume"] > 0 else Decimal("1"),
                timestamp=row["timestamp"].to_pydatetime(),
            )
            for _, row in filtered.iterrows()
        ]

    def emit_price_update(self, pair: str, price: Decimal, timestamp: datetime) -> None:
        """
        Emit a price update to registered callbacks.
        Called by backtest runner as it iterates through historical data.
        """
        self._current_prices[pair] = price

        if pair in self._callbacks:
            update = PriceUpdate(pair=pair, price=price, timestamp=timestamp)
            self._callbacks[pair](update)

    def get_price_series(
        self,
        pair: str,
        expand_ohlc: bool = True,
    ) -> list[tuple[datetime, Decimal]]:
        """
        Get price series for backtesting.

        Expands each OHLC candle into 4 price points to simulate intra-candle
        movement. This allows both buy and sell targets to trigger within
        a single candle if the price range covers both.

        Args:
            pair: Trading pair
            expand_ohlc: If True (default), expand each candle to 4 prices.
                        If False, return only close prices.

        Returns:
            List of (timestamp, price) tuples

        Price ordering per candle:
            - Bullish (close >= open): open -> low -> high -> close
            - Bearish (close < open): open -> high -> low -> close
        """
        if pair not in self._ohlcv_data:
            return []

        df = self._ohlcv_data[pair]
        if df.empty:
            return []

        if not expand_ohlc:
            # Just return close prices
            return [
                (row["timestamp"].to_pydatetime(), Decimal(str(row["close"])))
                for _, row in df.iterrows()
            ]

        # Expand OHLC into 4 price points per candle
        # Calculate candle duration from first two data points
        if len(df) >= 2:
            t1_ts = df.iloc[0]["timestamp"].to_pydatetime()
            t2_ts = df.iloc[1]["timestamp"].to_pydatetime()
            candle_duration = t2_ts - t1_ts
        else:
            # Fallback for single candle
            candle_duration = timedelta(hours=1)

        result: list[tuple[datetime, Decimal]] = []

        for _, row in df.iterrows():
            ts: datetime = row["timestamp"].to_pydatetime()
            o = Decimal(str(row["open"]))
            h = Decimal(str(row["high"]))
            l = Decimal(str(row["low"]))
            c = Decimal(str(row["close"]))

            # Distribute 4 price points across the candle duration
            t0 = ts
            t1 = ts + candle_duration / 4
            t2 = ts + candle_duration / 2
            t3 = ts + candle_duration * 3 / 4

            if c >= o:
                # Bullish: open -> low -> high -> close
                result.extend([(t0, o), (t1, l), (t2, h), (t3, c)])
            else:
                # Bearish: open -> high -> low -> close
                result.extend([(t0, o), (t1, h), (t2, l), (t3, c)])

        return result

    def get_data_range(self, pair: str) -> tuple[datetime, datetime] | None:
        """Get the time range of loaded data for a pair"""
        if pair not in self._ohlcv_data or self._ohlcv_data[pair].empty:
            return None

        df = self._ohlcv_data[pair]
        return (
            df["timestamp"].min().to_pydatetime(),
            df["timestamp"].max().to_pydatetime(),
        )

    # Legacy method for compatibility
    def load_data(self, pair: str, start: datetime, end: datetime) -> None:
        """Legacy method - loads from parquet files if data_dir is set"""
        if self._data_dir is None:
            return

        pair_dir = self._data_dir / pair
        if not pair_dir.exists():
            return

        # Try CSV first, then parquet
        csv_files = list(pair_dir.glob("*.csv"))
        if csv_files:
            self.load_csv_directory(pair, pair_dir, "*.csv", start, end)
            return

        # Fall back to parquet
        all_trades = []
        for parquet_file in sorted(pair_dir.glob("trades_*.parquet")):
            df = pd.read_parquet(parquet_file)
            df = df[(df["timestamp"] >= start) & (df["timestamp"] <= end)]
            if not df.empty:
                all_trades.append(df)

        if all_trades:
            combined = pd.concat(all_trades, ignore_index=True)
            combined = combined.sort_values("timestamp")
            combined["price"] = combined["price"]
            combined["volume"] = combined.get("quantity", 1)
            self._ohlcv_data[pair] = combined[["timestamp", "price", "volume"]]
