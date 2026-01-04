"""POCCalculator - calculates Point of Control from volume profile"""

from datetime import datetime, timedelta
from decimal import Decimal

from dics.config import StrategyConfig
from dics.domain.value_objects import POC, TradeData
from dics.ports.clock import Clock
from dics.ports.data_feed import DataFeed


class POCCalculator:
    """Calculates Point of Control from volume profile"""

    def __init__(
        self,
        data_feed: DataFeed,
        clock: Clock,
        config: StrategyConfig,
    ) -> None:
        self._data_feed = data_feed
        self._clock = clock
        self._config = config

    def calculate(
        self,
        pair: str,
        lookback_days: int | None = None,
        num_bins: int = 100,
    ) -> POC:
        """
        Calculate POC from recent trades.

        Args:
            pair: Trading pair (e.g., "BTCUSDT")
            lookback_days: Days of data to use (default from config)
            num_bins: Number of price bins for volume profile

        Returns:
            POC with price level of highest volume
        """
        if lookback_days is None:
            lookback_days = self._config.volume_profile_lookback_days

        now = self._clock.now()
        lookback_start = now - timedelta(days=lookback_days)
        lookback_end = now

        # Get historical trades
        trades = self._data_feed.get_trades(pair, lookback_start, lookback_end)

        if not trades:
            # Fallback to current price if no trades
            current_price = self._data_feed.get_current_price(pair)
            return POC(
                price=current_price,
                calculated_at=now,
                lookback_start=lookback_start,
                lookback_end=lookback_end,
                volume=Decimal("0"),
            )

        # Build volume profile
        volume_profile = self._build_volume_profile(trades, num_bins)

        # Find POC (price level with highest volume)
        poc_price, poc_volume = self._find_poc(volume_profile)

        return POC(
            price=poc_price,
            calculated_at=now,
            lookback_start=lookback_start,
            lookback_end=lookback_end,
            volume=poc_volume,
        )

    def _build_volume_profile(
        self,
        trades: list[TradeData],
        num_bins: int,
    ) -> dict[Decimal, Decimal]:
        """
        Group trades into price bins and sum volume per bin.

        Returns dict mapping bin center price -> total volume
        """
        if not trades:
            return {}

        # Find price range
        prices = [t.price for t in trades]
        min_price = min(prices)
        max_price = max(prices)

        if min_price == max_price:
            # All trades at same price
            total_volume = sum((t.quantity for t in trades), start=Decimal("0"))
            return {min_price: total_volume}

        # Calculate bin size
        price_range = max_price - min_price
        bin_size = price_range / num_bins

        # Aggregate volume into bins
        volume_by_bin: dict[int, Decimal] = {}
        for i in range(num_bins):
            volume_by_bin[i] = Decimal("0")

        for trade in trades:
            # Determine bin index
            bin_index = int((trade.price - min_price) / bin_size)
            # Clamp to valid range
            bin_index = max(0, min(bin_index, num_bins - 1))
            volume_by_bin[bin_index] += trade.quantity

        # Convert bin indices to center prices
        volume_profile: dict[Decimal, Decimal] = {}
        for bin_index, volume in volume_by_bin.items():
            bin_center = min_price + (Decimal(bin_index) + Decimal("0.5")) * bin_size
            volume_profile[bin_center] = volume

        return volume_profile

    def _find_poc(
        self,
        volume_profile: dict[Decimal, Decimal],
    ) -> tuple[Decimal, Decimal]:
        """Find price level with highest volume"""
        if not volume_profile:
            return (Decimal("0"), Decimal("0"))

        poc_price = max(volume_profile, key=lambda p: volume_profile[p])
        poc_volume = volume_profile[poc_price]

        return (poc_price, poc_volume)
