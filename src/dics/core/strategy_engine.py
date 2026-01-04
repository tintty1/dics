"""StrategyEngine - main orchestrator that coordinates all managers"""

import asyncio
import logging
from decimal import Decimal

from dics.config import StrategyConfig
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.poc_calculator import POCCalculator
from dics.core.position_sizer import PositionSizer
from dics.domain.entities import Cycle, Position
from dics.domain.value_objects import PositionSide, PriceUpdate, TradeSide
from dics.ports.clock import Clock
from dics.ports.data_feed import DataFeed
from dics.ports.exchange import Exchange
from dics.ports.notifier import Notifier

logger = logging.getLogger(__name__)


class StrategyEngine:
    """
    Main strategy orchestrator.

    Coordinates cycle creation, profit taking, and breakeven closes
    based on price updates.
    """

    def __init__(
        self,
        cycle_manager: CycleManager,
        inventory_manager: InventoryManager,
        poc_calculator: POCCalculator,
        position_sizer: PositionSizer,
        exchange: Exchange,
        data_feed: DataFeed,
        clock: Clock,
        notifier: Notifier,
        config: StrategyConfig,
    ) -> None:
        self._cycle_manager = cycle_manager
        self._inventory_manager = inventory_manager
        self._poc_calculator = poc_calculator
        self._position_sizer = position_sizer
        self._exchange = exchange
        self._data_feed = data_feed
        self._clock = clock
        self._notifier = notifier
        self._config = config

        self._running = False
        self._tasks: list[asyncio.Task] = []  # type: ignore

    async def start(self) -> None:
        """Start the strategy engine for all configured pairs"""
        self._running = True
        logger.info("Starting strategy engine for pairs: %s", self._config.pairs)

        # Subscribe to price updates for each pair
        for pair in self._config.pairs:
            self._data_feed.subscribe_price(pair, self._on_price_update)

        logger.info("Strategy engine started")

    async def stop(self) -> None:
        """Stop the strategy engine gracefully"""
        self._running = False
        logger.info("Stopping strategy engine")

        # Unsubscribe from all pairs
        for pair in self._config.pairs:
            self._data_feed.unsubscribe_price(pair)

        # Cancel any pending tasks
        for task in self._tasks:
            task.cancel()

        logger.info("Strategy engine stopped")

    def _on_price_update(self, update: PriceUpdate) -> None:
        """Handle price update from data feed"""
        if not self._running:
            return

        try:
            self._process_price_update(update)
        except Exception as e:
            logger.exception("Error processing price update: %s", e)
            self._notifier.notify_error(e, f"price_update:{update.pair}")

    def _process_price_update(self, update: PriceUpdate) -> None:
        """Process a single price update"""
        pair = update.pair
        price = update.price

        # Check if we need to open a new cycle
        if self._should_open_cycle(pair, price):
            self._open_new_cycle(pair)

        # Check profit targets for virtual positions
        self._check_profit_targets(pair, price)

        # Check breakeven closes for positions awaiting return to POC
        self._check_breakeven_closes(pair, price)

    def _should_open_cycle(self, pair: str, current_price: Decimal) -> bool:
        """Determine if price moved enough to open a new cycle"""
        # Check if we can open more cycles
        if not self._position_sizer.can_open_cycle(pair):
            return False

        last_cycle = self._cycle_manager.get_last_cycle(pair)

        # First cycle - always open
        if last_cycle is None:
            return True

        # Calculate price change from last cycle POC
        last_poc = last_cycle.poc
        price_change_pct = abs((current_price - last_poc) / last_poc) * 100

        return price_change_pct >= self._config.cycle_spacing_pct

    def _open_new_cycle(self, pair: str) -> Cycle:
        """Open a new cycle at current POC"""
        # Calculate POC
        poc = self._poc_calculator.calculate(pair)
        logger.info("Opening new cycle for %s at POC %s", pair, poc.price)

        # Get position sizes
        base_qty, quote_qty = self._position_sizer.calculate_size(pair)

        # Reserve inventory
        self._inventory_manager.reserve_for_cycle(pair, base_qty, quote_qty)

        # Create cycle with virtual positions
        cycle = self._cycle_manager.create_cycle(
            pair=pair,
            poc=poc,
            buy_quantity=base_qty,
            sell_quantity=base_qty,  # Both sides use same base qty
            timestamp=self._clock.now(),
        )

        self._notifier.notify_cycle_opened(cycle)
        logger.info("Opened cycle %s for %s", cycle.id, pair)

        return cycle

    def _check_profit_targets(self, pair: str, current_price: Decimal) -> None:
        """Check if any virtual positions hit profit target"""
        positions = self._cycle_manager.get_positions_awaiting_profit(pair)

        for position in positions:
            if self._hit_profit_target(position, current_price):
                self._take_profit(position, current_price)

    def _hit_profit_target(self, position: Position, current_price: Decimal) -> bool:
        """Check if position hit its profit target"""
        entry_price = position.entry_price
        target_pct = self._config.profit_target_pct / 100

        if position.side == PositionSide.BUY:
            # Buy side profits when price rises
            target_price = entry_price * (1 + target_pct)
            return current_price >= target_price
        else:
            # Sell side profits when price falls
            target_price = entry_price * (1 - target_pct)
            return current_price <= target_price

    def _take_profit(self, position: Position, current_price: Decimal) -> None:
        """Execute trade to take profit on a position"""
        logger.info(
            "Taking profit on position %s (side=%s) at price %s",
            position.id,
            position.side.value,
            current_price,
        )

        cycle = self._cycle_manager.get_cycle(position.cycle_id)
        if cycle is None:
            logger.error("Cycle not found for position %s", position.id)
            return

        if position.side == PositionSide.BUY:
            # Buy side: we "bought" at POC, now sell at higher price
            # Execute SELL order
            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.SELL,
                quantity=position.quantity,
            )

            # Calculate USDT profit (sell price - entry price) * quantity
            # Deduct fees from profit
            gross_profit = (trade.price - position.entry_price) * position.quantity
            net_profit = gross_profit - trade.fee
            position.trades.append(trade)

            self._cycle_manager.record_profit_taken(position, net_profit)
            self._inventory_manager.add_profit_quote(cycle.pair, net_profit)

            self._notifier.notify_profit_taken(position, net_profit)
            logger.info(
                "Buy-side profit taken: %s USDT (gross: %s, fee: %s)",
                net_profit,
                gross_profit,
                trade.fee,
            )

        else:
            # Sell side: we "sold" at POC, now buy back at lower price
            # Execute BUY order - buy more BTC with same USDT value
            # Original USDT value = entry_price * quantity
            usdt_value = position.entry_price * position.quantity

            # At lower price, we get more BTC
            btc_to_buy = usdt_value / current_price

            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.BUY,
                quantity=btc_to_buy,
            )

            # BTC profit = BTC received - original BTC
            # Deduct fees (in BTC) from profit
            btc_received = trade.quantity
            fee_in_btc = trade.fee if trade.fee_asset == "BTC" else Decimal("0")
            net_btc_profit = btc_received - position.quantity - fee_in_btc
            position.trades.append(trade)

            self._cycle_manager.record_profit_taken(position, net_btc_profit)
            self._inventory_manager.add_profit_base(cycle.pair, net_btc_profit)

            self._notifier.notify_profit_taken(position, net_btc_profit)
            logger.info(
                "Sell-side profit taken: %s BTC (received: %s, original: %s)",
                net_btc_profit,
                btc_received,
                position.quantity,
            )

    def _check_breakeven_closes(self, pair: str, current_price: Decimal) -> None:
        """Check if any positions awaiting breakeven have returned to POC"""
        positions = self._cycle_manager.get_positions_awaiting_breakeven(pair)

        for position in positions:
            if self._at_breakeven(position, current_price):
                self._close_breakeven(position)

    def _at_breakeven(self, position: Position, current_price: Decimal) -> bool:
        """Check if price returned to POC (breakeven point)"""
        entry_price = position.entry_price

        # Use small tolerance for price matching (0.1%)
        tolerance = entry_price * Decimal("0.001")

        return abs(current_price - entry_price) <= tolerance

    def _close_breakeven(self, position: Position) -> None:
        """Close position at breakeven (POC price)"""
        logger.info(
            "Closing position %s at breakeven (POC=%s)",
            position.id,
            position.entry_price,
        )

        cycle = self._cycle_manager.get_cycle(position.cycle_id)
        if cycle is None:
            logger.error("Cycle not found for position %s", position.id)
            return

        if position.side == PositionSide.BUY:
            # Buy side was underwater (price dropped), now back at POC
            # We need to sell the BTC we "held" at POC price
            # This is a wash - no profit, no loss (minus fees)
            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.SELL,
                quantity=position.quantity,
            )
            position.trades.append(trade)

            # Deduct fee as small loss
            if trade.fee > 0:
                self._inventory_manager.deduct_loss_quote(cycle.pair, trade.fee)

        else:
            # Sell side was underwater (price rose), now back at POC
            # Buy back the BTC we "sold" at POC price
            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.BUY,
                quantity=position.quantity,
            )
            position.trades.append(trade)

            # Deduct fee as small loss
            if trade.fee > 0 and trade.fee_asset == "BTC":
                self._inventory_manager.deduct_loss_base(cycle.pair, trade.fee)

        self._cycle_manager.record_breakeven_close(position)
        self._notifier.notify_breakeven_closed(position)

        # Release inventory reservation
        self._inventory_manager.release_reservation(
            cycle.pair,
            position.quantity,
            position.entry_price * position.quantity,
        )

        # Check if cycle is complete
        completed = self._cycle_manager.complete_cycle_if_done(cycle, self._clock.now())
        if completed:
            self._notifier.notify_cycle_completed(completed)
            logger.info("Cycle %s completed", cycle.id)
