"""BacktestExchange - simulated exchange for backtesting."""

import uuid
from decimal import Decimal

from dics.config import Config
from dics.domain import Trade, TradeSide
from dics.ports import Exchange
from dics.adapters.backtest.clock import BacktestClock


class BacktestExchange(Exchange):
    """Simulated exchange for backtesting.

    Fills orders at current price with configurable fees.
    Simulates candle price movement: for green candles (close > open),
    price moves open -> low -> high -> close. For red candles,
    price moves open -> high -> low -> close.
    """

    def __init__(
        self,
        config: Config,
        clock: BacktestClock,
    ):
        self.config = config
        self.clock = clock
        self.fee_rate = config.backtest.fee_rate

        # Current simulated price per pair
        self._current_prices: dict[str, Decimal] = {}

        # Balances per asset
        self._balances: dict[str, Decimal] = {}

        # Trade history
        self._trades: list[Trade] = []

        # Pair info (hardcoded for now)
        self._pair_info: dict[str, dict] = {
            "BTCUSDT": {
                "min_quantity": Decimal("0.00001"),
                "quantity_precision": 5,
                "price_precision": 2,
                "base_asset": "BTC",
                "quote_asset": "USDT",
            },
            "ETHUSDT": {
                "min_quantity": Decimal("0.0001"),
                "quantity_precision": 4,
                "price_precision": 2,
                "base_asset": "ETH",
                "quote_asset": "USDT",
            },
        }

    def set_price(self, pair: str, price: Decimal) -> None:
        """Set current price for a pair."""
        self._current_prices[pair] = price

    def set_balance(self, asset: str, amount: Decimal) -> None:
        """Set balance for an asset."""
        self._balances[asset] = amount

    def get_current_price(self, pair: str) -> Decimal:
        """Get current simulated price."""
        if pair not in self._current_prices:
            raise ValueError(f"No price set for pair: {pair}")
        return self._current_prices[pair]

    def place_market_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
        expected_price: Decimal | None = None,
    ) -> Trade:
        """Execute a market order at expected price (or current price if not provided).

        For backtesting accuracy, the caller should pass the expected_price which
        represents the simulated price at which the order should fill. This is
        important because intra-candle price movement is simulated, and the
        "current price" set by the data feed may not reflect the actual execution price.
        """
        if expected_price is not None:
            price = expected_price
        else:
            price = self.get_current_price(pair)
        return self._execute_trade(pair, side, quantity, price)

    def place_limit_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
        price: Decimal,
    ) -> Trade:
        """Place a limit order (fills immediately at limit price for backtest)."""
        # In backtest, we simplify and fill at the limit price
        return self._execute_trade(pair, side, quantity, price)

    def _execute_trade(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
        price: Decimal,
    ) -> Trade:
        """Execute a trade and update balances.

        Fee is charged in the asset received:
        - BUY: receive base, fee in base
        - SELL: receive quote, fee in quote
        """
        pair_info = self._pair_info.get(pair, {})
        base_asset = pair_info.get("base_asset", pair[:3])
        quote_asset = pair_info.get("quote_asset", pair[3:])

        value = price * quantity

        # Update balances based on side
        if side == TradeSide.BUY:
            # Buying: spend quote, receive base (fee in base)
            fee = quantity * self.fee_rate
            fee_asset = base_asset
            base_received = quantity - fee
            quote_spent = value

            self._balances[quote_asset] = (
                self._balances.get(quote_asset, Decimal("0")) - quote_spent
            )
            self._balances[base_asset] = (
                self._balances.get(base_asset, Decimal("0")) + base_received
            )
        else:
            # Selling: spend base, receive quote (fee in quote)
            fee = value * self.fee_rate
            fee_asset = quote_asset
            quote_received = value - fee

            self._balances[base_asset] = self._balances.get(base_asset, Decimal("0")) - quantity
            self._balances[quote_asset] = (
                self._balances.get(quote_asset, Decimal("0")) + quote_received
            )

        trade = Trade(
            id=str(uuid.uuid4()),
            position_id="",  # Will be set by caller
            pair=pair,
            side=side,
            price=price,
            quantity=quantity,
            fee=fee,
            fee_asset=fee_asset,
            executed_at=self.clock.now(),
            exchange_order_id=f"backtest_{uuid.uuid4().hex[:8]}",
        )

        self._trades.append(trade)
        return trade

    def get_balance(self, asset: str) -> Decimal:
        """Get current balance for an asset."""
        return self._balances.get(asset, Decimal("0"))

    def get_min_quantity(self, pair: str) -> Decimal:
        """Get minimum order quantity for a pair."""
        info = self._pair_info.get(pair, {})
        return info.get("min_quantity", Decimal("0.00001"))

    def get_quantity_precision(self, pair: str) -> int:
        """Get quantity decimal precision for a pair."""
        info = self._pair_info.get(pair, {})
        return info.get("quantity_precision", 5)

    def get_price_precision(self, pair: str) -> int:
        """Get price decimal precision for a pair."""
        info = self._pair_info.get(pair, {})
        return info.get("price_precision", 2)

    def get_all_trades(self) -> list[Trade]:
        """Get all executed trades (for analysis)."""
        return self._trades.copy()
