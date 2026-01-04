"""Binance exchange adapter"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from binance.client import Client

from dics.config import ExchangeConfig
from dics.domain.entities import Trade
from dics.domain.value_objects import TradeSide
from dics.ports.exchange import Exchange


class BinanceExchange(Exchange):
    """Binance exchange implementation"""

    def __init__(self, config: ExchangeConfig) -> None:
        self._config = config
        self._client = Client(
            api_key=config.api_key,
            api_secret=config.api_secret,
            testnet=config.testnet,
        )
        self._symbol_info: dict[str, dict] = {}

    def _get_symbol_info(self, pair: str) -> dict:
        """Get and cache symbol info from exchange"""
        if pair not in self._symbol_info:
            info = self._client.get_symbol_info(pair)
            if info is None:
                raise ValueError(f"Symbol {pair} not found on Binance")
            self._symbol_info[pair] = info
        return self._symbol_info[pair]

    def place_market_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
    ) -> Trade:
        """Execute market order on Binance"""
        # Round quantity to symbol precision
        precision = self.get_quantity_precision(pair)
        rounded_qty = round(quantity, precision)

        # Place order
        order = self._client.create_order(
            symbol=pair,
            side=side.value.upper(),
            type="MARKET",
            quantity=str(rounded_qty),
        )

        # Parse fill information
        fills = order.get("fills", [])
        total_qty = Decimal("0")
        total_quote = Decimal("0")
        total_fee = Decimal("0")
        fee_asset = ""

        for fill in fills:
            qty = Decimal(fill["qty"])
            price = Decimal(fill["price"])
            fee = Decimal(fill["commission"])
            total_qty += qty
            total_quote += qty * price
            total_fee += fee
            fee_asset = fill["commissionAsset"]

        avg_price = total_quote / total_qty if total_qty > 0 else Decimal("0")

        return Trade(
            id=str(uuid.uuid4()),
            position_id="",  # Will be set by caller
            pair=pair,
            side=side,
            price=avg_price,
            quantity=total_qty,
            fee=total_fee,
            fee_asset=fee_asset,
            executed_at=datetime.now(UTC),
            exchange_order_id=str(order["orderId"]),
        )

    def get_balance(self, asset: str) -> Decimal:
        """Get current balance for an asset"""
        account = self._client.get_account()
        for balance in account["balances"]:
            if balance["asset"] == asset:
                return Decimal(balance["free"])
        return Decimal("0")

    def get_min_quantity(self, pair: str) -> Decimal:
        """Get minimum order quantity for a pair"""
        info = self._get_symbol_info(pair)
        for filter_info in info["filters"]:
            if filter_info["filterType"] == "LOT_SIZE":
                return Decimal(filter_info["minQty"])
        return Decimal("0")

    def get_quantity_precision(self, pair: str) -> int:
        """Get decimal precision for quantity"""
        info = self._get_symbol_info(pair)
        for filter_info in info["filters"]:
            if filter_info["filterType"] == "LOT_SIZE":
                step_size = filter_info["stepSize"]
                # Count decimal places in step size
                if "." in step_size:
                    return len(step_size.rstrip("0").split(".")[1])
                return 0
        return 8

    def get_price_precision(self, pair: str) -> int:
        """Get decimal precision for price"""
        info = self._get_symbol_info(pair)
        for filter_info in info["filters"]:
            if filter_info["filterType"] == "PRICE_FILTER":
                tick_size = filter_info["tickSize"]
                if "." in tick_size:
                    return len(tick_size.rstrip("0").split(".")[1])
                return 0
        return 8
