"""Simulated exchange for backtesting"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from dics.domain.entities import Trade
from dics.domain.value_objects import TradeSide
from dics.ports.exchange import Exchange


class BacktestExchange(Exchange):
    """
    Simulated exchange for backtesting.
    Executes orders at current price with configurable fees.
    """

    def __init__(
        self,
        fee_rate: Decimal = Decimal("0.001"),  # 0.1% fee
        current_time_fn: callable = None,
    ) -> None:
        self._fee_rate = fee_rate
        self._current_time_fn = current_time_fn or (lambda: datetime.now(UTC))
        self._prices: dict[str, Decimal] = {}
        self._balances: dict[str, Decimal] = {}

        # Symbol info for precision
        self._quantity_precision: dict[str, int] = {}
        self._price_precision: dict[str, int] = {}
        self._min_quantity: dict[str, Decimal] = {}

    def set_price(self, pair: str, price: Decimal) -> None:
        """Set current price for a pair (called by backtest runner)"""
        self._prices[pair] = price

    def set_balance(self, asset: str, amount: Decimal) -> None:
        """Set balance for an asset"""
        self._balances[asset] = amount

    def configure_symbol(
        self,
        pair: str,
        quantity_precision: int = 5,
        price_precision: int = 2,
        min_quantity: Decimal = Decimal("0.00001"),
    ) -> None:
        """Configure symbol trading parameters"""
        self._quantity_precision[pair] = quantity_precision
        self._price_precision[pair] = price_precision
        self._min_quantity[pair] = min_quantity

    def place_market_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
    ) -> Trade:
        """Simulate market order execution"""
        if pair not in self._prices:
            raise ValueError(f"No price set for {pair}")

        price = self._prices[pair]

        # Calculate fee in the asset received
        if side == TradeSide.BUY:
            # Buying base asset, fee deducted from base received
            fee = quantity * self._fee_rate  # Fee in base asset (BTC)
            fee_asset = pair.replace("USDT", "").replace("BUSD", "")
        else:
            # Selling base asset, fee deducted from quote received
            fee = quantity * price * self._fee_rate  # Fee in quote asset (USDT)
            fee_asset = "USDT"

        return Trade(
            id=str(uuid.uuid4()),
            position_id="",  # Will be set by caller
            pair=pair,
            side=side,
            price=price,
            quantity=quantity,
            fee=fee,
            fee_asset=fee_asset,
            executed_at=self._current_time_fn(),
            exchange_order_id=None,  # No real order in backtest
        )

    def get_balance(self, asset: str) -> Decimal:
        """Get simulated balance"""
        return self._balances.get(asset, Decimal("0"))

    def get_min_quantity(self, pair: str) -> Decimal:
        """Get minimum order quantity"""
        return self._min_quantity.get(pair, Decimal("0.00001"))

    def get_quantity_precision(self, pair: str) -> int:
        """Get quantity precision"""
        return self._quantity_precision.get(pair, 5)

    def get_price_precision(self, pair: str) -> int:
        """Get price precision"""
        return self._price_precision.get(pair, 2)
