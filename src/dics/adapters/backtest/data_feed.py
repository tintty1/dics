"""Historical data feed for backtesting"""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd

from dics.domain.value_objects import PriceUpdate, TradeData
from dics.ports.data_feed import DataFeed


class HistoricalDataFeed(DataFeed):
    """
    Data feed that reads from historical data files.
    Used for backtesting.
    """

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._callbacks: dict[str, Callable[[PriceUpdate], None]] = {}
        self._current_prices: dict[str, Decimal] = {}
        self._trade_data: dict[str, pd.DataFrame] = {}

    def load_data(self, pair: str, start: datetime, end: datetime) -> None:
        """
        Pre-load trade data for a pair.
        Expects parquet files in format: {data_dir}/{pair}/trades_YYYY_MM.parquet
        """
        pair_dir = self._data_dir / pair
        if not pair_dir.exists():
            raise FileNotFoundError(f"No data directory for {pair}")

        all_trades = []

        # Load all relevant parquet files
        for parquet_file in sorted(pair_dir.glob("trades_*.parquet")):
            df = pd.read_parquet(parquet_file)

            # Filter to time range
            df = df[(df["timestamp"] >= start) & (df["timestamp"] <= end)]

            if not df.empty:
                all_trades.append(df)

        if all_trades:
            self._trade_data[pair] = pd.concat(all_trades, ignore_index=True)
            self._trade_data[pair] = self._trade_data[pair].sort_values("timestamp")
        else:
            self._trade_data[pair] = pd.DataFrame(columns=["price", "quantity", "timestamp"])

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
        """Get historical trades for a time range"""
        if pair not in self._trade_data:
            return []

        df = self._trade_data[pair]
        mask = (df["timestamp"] >= start) & (df["timestamp"] <= end)
        filtered = df[mask]

        return [
            TradeData(
                price=Decimal(str(row["price"])),
                quantity=Decimal(str(row["quantity"])),
                timestamp=row["timestamp"],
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
        interval_seconds: int = 60,
    ) -> list[tuple[datetime, Decimal]]:
        """
        Get price series at regular intervals for backtesting.
        Returns list of (timestamp, price) tuples.
        """
        if pair not in self._trade_data:
            return []

        df = self._trade_data[pair].copy()
        if df.empty:
            return []

        # Resample to intervals
        df.set_index("timestamp", inplace=True)
        resampled = df["price"].resample(f"{interval_seconds}s").last().dropna()

        return [(ts, Decimal(str(price))) for ts, price in resampled.items()]
