"""StrategyEngine - main orchestrator that coordinates all managers"""

import logging
from decimal import Decimal

from dics.config import StrategyConfig
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.poc_calculator import POCCalculator
from dics.core.position_sizer import PositionSizer
from dics.domain.entities import Cycle, Position
from dics.domain.value_objects import PositionSide, PositionStatus, PriceUpdate, TradeSide
from dics.ports.clock import Clock
from dics.ports.data_feed import DataFeed
from dics.ports.exchange import Exchange
from dics.ports.notifier import Notifier
from dics.ports.policies import AveragingPolicy, CloseLosingSidePolicy, CycleOpenPolicy

logger = logging.getLogger(__name__)


class StrategyEngine:
    """
    Main strategy orchestrator.

    Uses pluggable policies for:
    - When to open new cycles
    - When to average into losing positions
    - When to close losing side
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
        # Pluggable policies
        cycle_open_policy: CycleOpenPolicy,
        averaging_policy: AveragingPolicy,
        close_losing_side_policy: CloseLosingSidePolicy,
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

        # Policies
        self._cycle_open_policy = cycle_open_policy
        self._averaging_policy = averaging_policy
        self._close_losing_side_policy = close_losing_side_policy

        self._running = False

    async def start(self) -> None:
        """Start the strategy engine for all configured pairs"""
        self._running = True
        logger.info("Starting strategy engine for pairs: %s", self._config.pairs)

        for pair in self._config.pairs:
            self._data_feed.subscribe_price(pair, self._on_price_update)

        logger.info("Strategy engine started")

    async def stop(self) -> None:
        """Stop the strategy engine gracefully"""
        self._running = False
        logger.info("Stopping strategy engine")

        for pair in self._config.pairs:
            self._data_feed.unsubscribe_price(pair)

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

        # 1. Check if we should open a new cycle
        if self._should_open_cycle(pair, price):
            self._open_new_cycle(pair)

        # 2. Check profit targets for winning side (VIRTUAL positions)
        self._check_profit_targets(pair, price)

        # 3. Check if we should average into losing positions
        self._check_averaging(pair, price, update)

        # 4. Check if losing side should close
        self._check_losing_side_close(pair, price)

    # --- Cycle Opening ---

    def _should_open_cycle(self, pair: str, current_price: Decimal) -> bool:
        """Use policy to determine if new cycle should open"""
        if not self._position_sizer.can_open_cycle(pair):
            return False

        last_cycle = self._cycle_manager.get_last_cycle(pair)
        return self._cycle_open_policy.should_open(pair, current_price, last_cycle)

    def _open_new_cycle(self, pair: str) -> Cycle:
        """Open a new cycle at current POC.

        Reservations are stored in the Cycle entity itself.
        No inventory changes happen here - only when trades execute.
        """
        poc = self._poc_calculator.calculate(pair)
        logger.info("Opening new cycle for %s at POC %s", pair, poc.price)

        base_qty, quote_qty = self._position_sizer.calculate_size(pair)

        # Create cycle with reservation tracking
        # No inventory changes yet - trades happen on profit/loss
        cycle = self._cycle_manager.create_cycle(
            pair=pair,
            poc=poc,
            buy_quantity=base_qty,
            sell_quantity=base_qty,
            reserved_base=base_qty,
            reserved_quote=quote_qty,
            timestamp=self._clock.now(),
        )

        self._notifier.notify_cycle_opened(cycle)
        logger.info("Opened cycle %s for %s", cycle.id, pair)
        return cycle

    # --- Profit Taking (Winning Side) ---

    def _check_profit_targets(self, pair: str, current_price: Decimal) -> None:
        """Check if any VIRTUAL positions hit profit target"""
        positions = self._cycle_manager.get_virtual_positions(pair)

        for position in positions:
            if self._hit_profit_target(position, current_price):
                self._take_profit(position, current_price)

    def _hit_profit_target(self, position: Position, current_price: Decimal) -> bool:
        """Check if position hit its profit target"""
        entry_price = position.entry_price
        target_pct = self._config.profit_target_pct / 100

        if position.side == PositionSide.BUY:
            target_price = entry_price * (1 + target_pct)
            return current_price >= target_price
        else:
            target_price = entry_price * (1 - target_pct)
            return current_price <= target_price

    def _take_profit(self, position: Position, current_price: Decimal) -> None:
        """Execute trade to take profit on winning side"""
        logger.info(
            "Cycle (%s): Taking profit on %s position %s at %s",
            position.cycle_id,
            position.side.value,
            position.id,
            current_price,
        )

        cycle = self._cycle_manager.get_cycle(position.cycle_id)
        if cycle is None:
            logger.error("Cycle not found for position %s", position.id)
            return

        if position.side == PositionSide.BUY:
            # Buy-side wins: sell reserved BTC, get USDT
            # The BTC was reserved, now we sell it and get USDT back
            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.SELL,
                quantity=position.quantity,
            )
            sale_proceeds = trade.price * trade.quantity - trade.fee
            original_value = position.entry_price * position.quantity
            net_profit = sale_proceeds - original_value
            position.trades.append(trade)

            self._cycle_manager.record_profit_taken(position, net_profit)

            # Inventory accounting:
            # - Sold BTC, received USDT
            # - Real balance changes: BTC decreases, USDT increases
            self._inventory_manager.deduct_base(cycle.pair, position.quantity)
            self._inventory_manager.add_quote(cycle.pair, sale_proceeds)

            self._notifier.notify_profit_taken(position, net_profit)
            logger.info(
                "Buy-side profit: %s USDT (sold %s BTC for %s USDT)",
                net_profit,
                position.quantity,
                sale_proceeds,
            )
        else:
            # Sell-side wins: spend reserved USDT, get BTC
            # The USDT was reserved, now we spend it and get BTC back
            usdt_to_spend = position.entry_price * position.quantity
            btc_to_buy = usdt_to_spend / current_price

            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.BUY,
                quantity=btc_to_buy,
            )
            fee_in_btc = trade.fee if trade.fee_asset == "BTC" else Decimal("0")
            btc_received = trade.quantity - fee_in_btc
            net_btc_profit = btc_received - position.quantity
            position.trades.append(trade)

            self._cycle_manager.record_profit_taken(position, net_btc_profit)

            # Inventory accounting:
            # - Spent USDT, received BTC
            # - Real balance changes: USDT decreases, BTC increases
            self._inventory_manager.deduct_quote(cycle.pair, usdt_to_spend)
            self._inventory_manager.add_base(cycle.pair, btc_received)

            self._notifier.notify_profit_taken(position, net_btc_profit)
            logger.info(
                "Sell-side profit: %s BTC (spent %s USDT for %s BTC)",
                net_btc_profit,
                usdt_to_spend,
                btc_received,
            )

    # --- Averaging (Losing Side) ---

    def _check_averaging(self, pair: str, current_price: Decimal, update: PriceUpdate) -> None:
        """Check if we should average into any losing positions"""
        # Get positions that are OPEN (already have trades, at loss)
        positions = self._cycle_manager.get_open_positions(pair)

        for position in positions:
            if self._averaging_policy.should_average_in(position, current_price, update):
                self._average_in(position, current_price)

    def _average_in(self, position: Position, current_price: Decimal) -> None:
        """Add a trade to average into a losing position"""
        logger.info(
            "Averaging into %s position %s at %s (avg: %s)",
            position.side.value,
            position.id,
            current_price,
            position.avg_price,
        )

        cycle = self._cycle_manager.get_cycle(position.cycle_id)
        if cycle is None:
            logger.error("Cycle not found for position %s", position.id)
            return

        avg_qty = self._averaging_policy.get_quantity(position, current_price)
        if avg_qty <= 0:
            logger.warning("Averaging quantity is zero, skipping")
            return

        if position.side == PositionSide.BUY:
            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.BUY,
                quantity=avg_qty,
            )
        else:
            trade = self._exchange.place_market_order(
                pair=cycle.pair,
                side=TradeSide.SELL,
                quantity=avg_qty,
            )

        position.trades.append(trade)
        self._cycle_manager.update_position(position)
        logger.info("Averaged in, new avg_price: %s", position.avg_price)

    # --- Closing Losing Side ---

    def _check_losing_side_close(self, pair: str, current_price: Decimal) -> None:
        """Check if any losing positions should be closed"""
        # Get OPEN positions (have trades, waiting to close)
        positions = self._cycle_manager.get_open_positions(pair)
        current_time = self._clock.now()

        for position in positions:
            # Only fetch cycle if needed for auto-close check
            cycle = self._cycle_manager.get_cycle(position.cycle_id)
            if self._close_losing_side_policy.should_close(
                position, current_price, cycle, current_time
            ):
                self._close_losing_side(position, current_price)

    def _close_losing_side(self, position: Position, current_price: Decimal) -> None:
        """Close the losing side of a cycle"""
        target_price = self._close_losing_side_policy.get_target_price(position)
        logger.info(
            "Cycle (%s): Closing %s position %s at %s (target: %s, avg: %s)",
            position.cycle_id,
            position.side.value,
            position.id,
            current_price,
            target_price,
            position.avg_price,
        )

        cycle = self._cycle_manager.get_cycle(position.cycle_id)
        if cycle is None:
            logger.error("Cycle not found for position %s", position.id)
            return

        # Calculate total quantity from all trades (may be 0 if no averaging)
        total_qty = sum((t.quantity for t in position.trades), Decimal("0"))

        if total_qty > 0:
            # Has actual trades from averaging - need to close them
            if position.side == PositionSide.BUY:
                # Buy-side loser with trades: sell what we bought
                trade = self._exchange.place_market_order(
                    pair=cycle.pair,
                    side=TradeSide.SELL,
                    quantity=total_qty,
                )
                # Calculate P&L
                sell_value = trade.price * trade.quantity - trade.fee
                buy_cost = sum(t.price * t.quantity + t.fee for t in position.trades)
                pnl = sell_value - buy_cost

                # Real balance update: we sold BTC, got USDT
                # Net effect on real balance is the P&L in USDT
                if pnl >= 0:
                    self._inventory_manager.add_quote(cycle.pair, pnl)
                else:
                    self._inventory_manager.deduct_quote(cycle.pair, abs(pnl))

                position.trades.append(trade)
            else:
                # Sell-side loser with trades: buy back what we sold
                trade = self._exchange.place_market_order(
                    pair=cycle.pair,
                    side=TradeSide.BUY,
                    quantity=total_qty,
                )
                # Calculate P&L in BTC terms
                fee_in_btc = trade.fee if trade.fee_asset == "BTC" else Decimal("0")
                btc_received = trade.quantity - fee_in_btc
                btc_sold = sum(t.quantity for t in position.trades)
                pnl = btc_received - btc_sold  # Negative if loss

                # Real balance update: we bought BTC, spent USDT
                # Net effect on real balance is the P&L in BTC
                if pnl >= 0:
                    self._inventory_manager.add_base(cycle.pair, pnl)
                else:
                    self._inventory_manager.deduct_base(cycle.pair, abs(pnl))

                position.trades.append(trade)
        # If no trades (virtual position), just close without trading - no P&L
        # No real balance changes needed - reservation is automatically released
        # when cycle completes (available = real - open cycle reservations)

        position.status = PositionStatus.CLOSED_BREAKEVEN
        self._cycle_manager.update_position(position)
        self._notifier.notify_position_closed(position)

        # No explicit reservation release needed!
        # With the new model, available = real_balance - sum(open_cycle_reservations)
        # When the cycle completes, its reservations are no longer counted.

        # Check if cycle is complete
        completed = self._cycle_manager.complete_cycle_if_done(cycle, self._clock.now())
        if completed:
            self._notifier.notify_cycle_completed(completed)
            logger.info("Cycle %s completed", cycle.id)
