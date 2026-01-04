"""Exchange port - abstraction for trading operations"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from dics.domain.entities import Trade
from dics.domain.value_objects import TradeSide


class OrderStatus(Enum):
    """Status of an order on the exchange"""

    PENDING = "pending"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


@dataclass
class OrderResult:
    """Result of placing an order"""

    order_id: str
    status: OrderStatus
    filled_quantity: Decimal
    average_price: Decimal
    fee: Decimal
    fee_asset: str


class Exchange(ABC):
    """Abstract exchange interface for trade execution"""

    @abstractmethod
    def place_market_order(
        self,
        pair: str,
        side: TradeSide,
        quantity: Decimal,
    ) -> Trade:
        """
        Execute market order immediately.
        Returns the executed trade with fill details.
        """
        ...

    @abstractmethod
    def get_balance(self, asset: str) -> Decimal:
        """Get current balance for an asset"""
        ...

    @abstractmethod
    def get_min_quantity(self, pair: str) -> Decimal:
        """Get minimum order quantity for a pair"""
        ...

    @abstractmethod
    def get_quantity_precision(self, pair: str) -> int:
        """Get decimal precision for quantity (e.g., 5 means 0.00001)"""
        ...

    @abstractmethod
    def get_price_precision(self, pair: str) -> int:
        """Get decimal precision for price"""
        ...
