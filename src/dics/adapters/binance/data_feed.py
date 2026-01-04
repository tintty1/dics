"""Binance data feed adapter"""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from threading import Thread

from binance.client import Client

from dics.config import ExchangeConfig
from dics.domain.value_objects import PriceUpdate, TradeData
from dics.ports.data_feed import DataFeed


class BinanceDataFeed(DataFeed):
    """Binance data feed implementation using REST API and websockets"""

    def __init__(self, config: ExchangeConfig) -> None:
        self._config = config
        self._client = Client(
            api_key=config.api_key,
            api_secret=config.api_secret,
            testnet=config.testnet,
        )
        self._callbacks: dict[str, Callable[[PriceUpdate], None]] = {}
        self._running = False
        self._price_cache: dict[str, Decimal] = {}
        self._poll_thread: Thread | None = None

    def subscribe_price(
        self,
        pair: str,
        callback: Callable[[PriceUpdate], None],
    ) -> None:
        """Subscribe to price updates via polling (simple implementation)"""
        self._callbacks[pair] = callback

        if not self._running:
            self._running = True
            self._poll_thread = Thread(target=self._poll_prices, daemon=True)
            self._poll_thread.start()

    def unsubscribe_price(self, pair: str) -> None:
        """Unsubscribe from price updates"""
        if pair in self._callbacks:
            del self._callbacks[pair]

        if not self._callbacks:
            self._running = False

    def get_current_price(self, pair: str) -> Decimal:
        """Get current price for a pair"""
        if pair in self._price_cache:
            return self._price_cache[pair]

        ticker = self._client.get_symbol_ticker(symbol=pair)
        price = Decimal(ticker["price"])
        self._price_cache[pair] = price
        return price

    def get_trades(
        self,
        pair: str,
        start: datetime,
        end: datetime,
    ) -> list[TradeData]:
        """Get historical trades for volume profile calculation"""
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)

        all_trades: list[TradeData] = []
        last_id = 0

        # Binance returns max 1000 trades per request
        # We need to paginate through all trades in the time range
        while True:
            if last_id == 0:
                # First request - use time range
                trades = self._client.get_aggregate_trades(
                    symbol=pair,
                    startTime=start_ms,
                    endTime=end_ms,
                    limit=1000,
                )
            else:
                # Subsequent requests - use fromId
                trades = self._client.get_aggregate_trades(
                    symbol=pair,
                    fromId=last_id + 1,
                    limit=1000,
                )

            if not trades:
                break

            for trade in trades:
                trade_time = datetime.fromtimestamp(trade["T"] / 1000)

                # Stop if we've gone past end time
                if trade_time > end:
                    return all_trades

                if trade_time >= start:
                    all_trades.append(
                        TradeData(
                            price=Decimal(trade["p"]),
                            quantity=Decimal(trade["q"]),
                            timestamp=trade_time,
                        )
                    )

                last_id = trade["a"]

            # If we got less than 1000, we've reached the end
            if len(trades) < 1000:
                break

        return all_trades

    def _poll_prices(self) -> None:
        """Background thread to poll prices"""
        import time

        while self._running:
            for pair, callback in list(self._callbacks.items()):
                try:
                    ticker = self._client.get_symbol_ticker(symbol=pair)
                    price = Decimal(ticker["price"])
                    self._price_cache[pair] = price

                    update = PriceUpdate(
                        pair=pair,
                        price=price,
                        timestamp=datetime.now(UTC),
                    )
                    callback(update)
                except Exception:
                    pass  # Ignore errors in background thread

            time.sleep(1)  # Poll every second
