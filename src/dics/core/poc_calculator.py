"""POCCalculator - calculates Point of Control from volume profile."""

from datetime import datetime, timedelta
from decimal import Decimal
from collections import defaultdict

from dics.config import Config
from dics.domain import POC, PriceUpdate
from dics.ports import DataFeed, Clock


class POCCalculator:
    """Calculates Point of Control from volume profile."""

    def __init__(
        self,
        config: Config,
        data_feed: DataFeed,
        clock: Clock,
    ):
        self.config = config
        self.data_feed = data_feed
        self.clock = clock
        # Cache for pre-calculated POCs during backtest
        self._poc_cache: dict[str, dict[datetime, POC]] = defaultdict(dict)

    async def calculate(self, pair: str) -> POC:
        """Calculate POC for a pair using volume profile."""
        now = self.clock.now()
        lookback_days = self.config.poc_lookback_days

        # Check cache first
        if pair in self._poc_cache:
            # Find closest cached POC before current time
            cache = self._poc_cache[pair]
            cached_times = [t for t in cache.keys() if t <= now]
            if cached_times:
                latest = max(cached_times)
                return cache[latest]

        # Calculate from historical data
        end = now
        start = end - timedelta(days=lookback_days)

        candles = await self.data_feed.get_candles(pair, start, end)

        if not candles:
            # Fallback to current price if no historical data
            current_price = await self.data_feed.get_current_price(pair)
            return POC(
                price=current_price,
                calculated_at=now,
                lookback_start=start,
                lookback_end=end,
                volume=Decimal("0"),
            )

        # Build volume profile
        poc = self._calculate_volume_profile_poc(candles, start, end, now)
        return poc

    def _calculate_volume_profile_poc(
        self,
        candles: list[PriceUpdate],
        lookback_start: datetime,
        lookback_end: datetime,
        calculated_at: datetime,
    ) -> POC:
        """Calculate POC from candles using volume profile."""
        if not candles:
            raise ValueError("No candles provided for POC calculation")

        # Create price bins and accumulate volume
        # Use 0.1% price bins
        volume_by_price: dict[Decimal, Decimal] = defaultdict(Decimal)

        for candle in candles:
            # Distribute volume across the candle's price range
            # Simplified: assign all volume to the typical price (HLC/3)
            typical_price = (candle.high + candle.low + candle.close) / 3

            # Round to nearest 0.1% bin
            bin_size = typical_price * Decimal("0.001")
            if bin_size > 0:
                price_bin = (typical_price / bin_size).quantize(Decimal("1")) * bin_size
            else:
                price_bin = typical_price

            volume_by_price[price_bin] += candle.volume

        # Find price with highest volume (POC)
        poc_price = max(volume_by_price.keys(), key=lambda p: volume_by_price[p])
        poc_volume = volume_by_price[poc_price]

        return POC(
            price=poc_price,
            calculated_at=calculated_at,
            lookback_start=lookback_start,
            lookback_end=lookback_end,
            volume=poc_volume,
        )

    def precompute_pocs(
        self,
        pair: str,
        candles: list[PriceUpdate],
    ) -> None:
        """Pre-compute POCs for all candles (for backtest efficiency).

        This calculates a rolling POC for each candle using the previous
        N days of data.
        """
        if not candles:
            return

        lookback_days = self.config.poc_lookback_days
        lookback_hours = lookback_days * 24

        # Sort candles by timestamp
        sorted_candles = sorted(candles, key=lambda c: c.timestamp)

        for i, candle in enumerate(sorted_candles):
            # Get candles in lookback window
            window_start_idx = max(0, i - lookback_hours)
            window_candles = sorted_candles[window_start_idx : i + 1]

            if len(window_candles) < lookback_hours // 2:
                # Not enough data, skip
                continue

            lookback_start = window_candles[0].timestamp
            lookback_end = candle.timestamp

            poc = self._calculate_volume_profile_poc(
                window_candles,
                lookback_start,
                lookback_end,
                candle.timestamp,
            )

            self._poc_cache[pair][candle.timestamp] = poc

    def get_cached_poc(self, pair: str, timestamp: datetime) -> POC | None:
        """Get a pre-computed POC for a specific timestamp."""
        if pair not in self._poc_cache:
            return None

        cache = self._poc_cache[pair]

        # Find the POC calculated at or just before this timestamp
        valid_times = [t for t in cache.keys() if t <= timestamp]
        if not valid_times:
            return None

        closest_time = max(valid_times)
        return cache[closest_time]
