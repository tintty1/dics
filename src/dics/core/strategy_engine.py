"""StrategyEngine - main orchestrator."""

import logging
from datetime import timedelta
from decimal import Decimal

from dics.config import Config
from dics.domain import (
    Cycle,
    Position,
    PositionSide,
    PositionStatus,
    PriceUpdate,
    TradeSide,
)
from dics.ports import (
    Clock,
    DataFeed,
    Exchange,
    Notifier,
    AveragingPolicy,
    CloseLosingSidePolicy,
    CycleOpenPolicy,
)
from dics.core.cycle_manager import CycleManager
from dics.core.inventory_manager import InventoryManager
from dics.core.poc_calculator import POCCalculator
from dics.core.position_sizer import PositionSizer

logger = logging.getLogger(__name__)


class StrategyEngine:
    """Main orchestrator. Coordinates all managers across multiple pairs."""

    def __init__(
        self,
        config: Config,
        exchange: Exchange,
        data_feed: DataFeed,
        cycle_manager: CycleManager,
        inventory_manager: InventoryManager,
        poc_calculator: POCCalculator,
        position_sizer: PositionSizer,
        cycle_open_policy: CycleOpenPolicy,
        averaging_policy: AveragingPolicy,
        close_losing_side_policy: CloseLosingSidePolicy,
        notifier: Notifier,
        clock: Clock,
    ):
        self.config = config
        self.exchange = exchange
        self.data_feed = data_feed
        self.cycle_manager = cycle_manager
        self.inventory_manager = inventory_manager
        self.poc_calculator = poc_calculator
        self.position_sizer = position_sizer
        self.cycle_open_policy = cycle_open_policy
        self.averaging_policy = averaging_policy
        self.close_losing_side_policy = close_losing_side_policy
        self.notifier = notifier
        self.clock = clock

        # Track current prices for each pair
        self._current_prices: dict[str, Decimal] = {}

    async def run(self) -> None:
        """Subscribe to all configured pairs and process updates."""
        for pair in self.config.pair_symbols:
            async for update in self.data_feed.subscribe_price(pair):
                try:
                    self._on_price_update(pair, update)
                except Exception as e:
                    logger.exception("Error processing price update for %s", pair)
                    self.notifier.notify_error(e, f"price_update:{pair}")

    def _on_price_update(self, pair: str, update: PriceUpdate) -> None:
        """Handle price update for a specific pair."""
        current_price = update.price
        self._current_prices[pair] = current_price

        pair_config = self.config.get_pair(pair)

        # 1. Check if should open new cycle
        self._check_open_cycle(pair, current_price, update)

        # 2. Check profit targets for virtual positions
        self._check_profit_targets(pair, current_price, update)

        # 3. Check averaging for open (losing) positions
        # (Disabled for now - using NoAveragingPolicy)

        # 4. Check if losing side should close
        self._check_close_losing_side(pair, current_price, update)

        # 5. Check for stale cycles that should be force-closed
        self._check_stale_cycles(pair, current_price, update)

    def _check_open_cycle(
        self,
        pair: str,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Check if a new cycle should be opened."""
        # Check max cycles limit
        open_cycles = self.cycle_manager.get_open_cycles(pair)
        if len(open_cycles) >= self.config.max_open_cycles_per_pair:
            return

        # Check position sizer
        if not self.position_sizer.can_open_cycle(pair):
            return

        # Get POC first so we can check spacing against it
        poc = self.poc_calculator.get_cached_poc(pair, update.timestamp)
        if poc is None:
            # Fallback to current price
            poc_price = current_price
        else:
            poc_price = poc.price

        # Check policy with POC-to-POC spacing
        last_cycle = self.cycle_manager.get_last_cycle(pair)
        if not self.cycle_open_policy.should_open(
            pair=pair,
            current_price=current_price,
            last_cycle=last_cycle,
            open_cycles=open_cycles,
            new_poc=poc_price,
        ):
            return

        # Calculate position sizes
        base_qty, quote_qty = self.position_sizer.calculate_size(pair)

        # Log inventory state BEFORE opening cycle
        real_base, real_quote = self.inventory_manager.get_real_balance(pair)
        avail_base, avail_quote = self.inventory_manager.get_available_balance(pair)
        inventory = self.inventory_manager.get_inventory(pair)
        assert inventory is not None
        logger.debug("############# Opening New Cycle #############")
        logger.debug(
            "[%s] BEFORE cycle open: #open_cycles=(%d), Real=(%.4f BTC, %.2f USDT), Available=(%.4f BTC, %.2f USDT), Balance=[(%.4f BTC, %.2f USDT) - (%.4f BTC, %.2f USDT)]",
            update.timestamp.strftime("%Y-%m-%d %H:%M"),
            len(open_cycles),
            real_base,
            real_quote,
            avail_base,
            avail_quote,
            inventory.sell_side_base_virtual,
            inventory.sell_side_quote_virtual,
            inventory.buy_side_base_virtual,
            inventory.buy_side_quote_virtual,
        )

        # Create cycle
        cycle = self.cycle_manager.create_cycle(
            pair=pair,
            poc=poc_price,
            buy_qty=base_qty,
            sell_qty=base_qty,  # Both sides use same base quantity
            timestamp=update.timestamp,
        )

        # Reserve inventory
        # Buy-side reserves base (will sell if price rises)
        # Sell-side reserves quote (will spend if price drops)
        self.inventory_manager.reserve_for_cycle(
            pair=pair,
            base_for_buy_side=base_qty,
            quote_for_sell_side=quote_qty,
        )

        # Log inventory state AFTER opening cycle
        real_base, real_quote = self.inventory_manager.get_real_balance(pair)
        avail_base, avail_quote = self.inventory_manager.get_available_balance(pair)
        inventory = self.inventory_manager.get_inventory(pair)
        assert inventory is not None
        logger.debug(
            "[%s] AFTER cycle open: Real=(%.4f BTC, %.2f USDT), Available=(%.4f BTC, %.2f USDT), Balance=[(%.4f BTC, %.2f USDT) - (%.4f BTC, %.2f USDT)]",
            update.timestamp.strftime("%Y-%m-%d %H:%M"),
            real_base,
            real_quote,
            avail_base,
            avail_quote,
            inventory.sell_side_base_virtual,
            inventory.sell_side_quote_virtual,
            inventory.buy_side_base_virtual,
            inventory.buy_side_quote_virtual,
        )

        logger.info(
            "Opened cycle %s at POC %.2f for %s (base: %s, quote: %s)",
            cycle.id[:8],
            poc_price,
            pair,
            base_qty,
            quote_qty,
        )
        self.notifier.notify_cycle_opened(cycle)

    def _check_profit_targets(
        self,
        pair: str,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Check if any virtual positions hit profit target."""
        pair_config = self.config.get_pair(pair)
        profit_target_pct = pair_config.profit_target_pct / Decimal("100")

        virtual_positions = self.cycle_manager.get_virtual_positions(pair)

        for position in virtual_positions:
            cycle = self._get_cycle_for_position(position)
            if cycle is None:
                continue

            poc = position.entry_price

            if position.side == PositionSide.BUY:
                # Buy-side profits when price rises above POC + target%
                target_price = poc * (1 + profit_target_pct)
                if current_price >= target_price:
                    # Execute at the target price, not the (possibly overshooting) current price
                    self._execute_buy_side_profit(position, cycle, target_price, update)

            else:  # SELL side
                # Sell-side profits when price falls below POC - target%
                target_price = poc * (1 - profit_target_pct)
                if current_price <= target_price:
                    # Execute at the target price, not the (possibly overshooting) current price
                    self._execute_sell_side_profit(position, cycle, target_price, update)

    def _execute_buy_side_profit(
        self,
        position: Position,
        cycle: Cycle,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Execute profit taking for buy-side (sell base at profit)."""
        pair = position.pair

        # Check we have enough base to sell
        real_base, _ = self.inventory_manager.get_real_balance(pair)
        if real_base < position.quantity:
            logger.warning(
                "(Cycle: %s) Insufficient base balance to execute buy-side profit: "
                "need %s, have %s",
                cycle.id[:8],
                position.quantity,
                real_base,
            )
            return

        # Execute trade: sell base asset
        trade = self.exchange.place_market_order(
            pair=pair,
            side=TradeSide.SELL,
            quantity=position.quantity,
            expected_price=current_price,
        )

        # Calculate profit
        quote_received = trade.price * trade.quantity - trade.fee
        quote_at_poc = position.entry_price * position.quantity
        profit = quote_received - quote_at_poc

        # Update inventory
        self.inventory_manager.execute_buy_side_profit(
            pair=pair,
            base_sold=trade.quantity,
            quote_received=quote_received,
        )

        # Update position
        self.cycle_manager.add_trade_to_position(position, trade)
        self.cycle_manager.mark_profit_taken(position, update.timestamp)

        # Mark the other side as OPEN (loser)
        if cycle.sell_side and cycle.sell_side.status == PositionStatus.VIRTUAL:
            self.cycle_manager.mark_position_open(cycle.sell_side)

        logger.info(
            "(Cycle: %s) Buy-side profit taken: sold %s %s at %.2f, profit: %.2f",
            cycle.id[:8],
            trade.quantity,
            pair,
            trade.price,
            profit,
        )

        # Log inventory state after buy-side profit
        real_base, real_quote = self.inventory_manager.get_real_balance(pair)
        avail_base, avail_quote = self.inventory_manager.get_available_balance(pair)
        inventory = self.inventory_manager.get_inventory(pair)
        assert inventory is not None
        logger.debug(
            "[%s] (%s) AFTER buy-side profit: Real=(%.4f BTC, %.2f USDT), Available=(%.4f BTC, %.2f USDT), Balance=[(%.4f BTC, %.2f USDT) - (%.4f BTC, %.2f USDT)]",
            update.timestamp.strftime("%Y-%m-%d %H:%M"),
            cycle.id[:8],
            real_base,
            real_quote,
            avail_base,
            avail_quote,
            inventory.sell_side_base_virtual,
            inventory.sell_side_quote_virtual,
            inventory.buy_side_base_virtual,
            inventory.buy_side_quote_virtual,
        )

        self.notifier.notify_profit_taken(position, profit)

        # Check if cycle is complete
        self.cycle_manager.complete_cycle_if_done(cycle, update.timestamp)

    def _execute_sell_side_profit(
        self,
        position: Position,
        cycle: Cycle,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Execute profit taking for sell-side (buy base at lower price)."""
        pair = position.pair

        # Check we have enough quote to buy
        _, real_quote = self.inventory_manager.get_real_balance(pair)
        quote_needed = position.quantity * current_price
        if real_quote < quote_needed:
            logger.warning(
                "(Cycle: %s) Insufficient quote balance to execute sell-side profit: "
                "need %s, have %s",
                cycle.id[:8],
                quote_needed,
                real_quote,
            )
            return

        # Execute trade: buy base asset
        trade = self.exchange.place_market_order(
            pair=pair,
            side=TradeSide.BUY,
            quantity=position.quantity,
            expected_price=current_price,
        )

        # Calculate profit (in quote terms)
        # For BUY: fee is in BASE, so quote_spent is just price * quantity
        # base_received is quantity MINUS fee (fee taken from what we received)
        quote_spent = trade.price * trade.quantity
        base_received = trade.quantity - trade.fee  # fee is in base
        quote_at_poc = position.entry_price * position.quantity
        profit = quote_at_poc - quote_spent  # Saved quote by buying cheaper

        # Update inventory
        self.inventory_manager.execute_sell_side_profit(
            pair=pair,
            quote_spent=quote_spent,
            base_received=base_received,
        )

        # Update position
        self.cycle_manager.add_trade_to_position(position, trade)
        self.cycle_manager.mark_profit_taken(position, update.timestamp)

        # Mark the other side as OPEN (loser)
        if cycle.buy_side and cycle.buy_side.status == PositionStatus.VIRTUAL:
            self.cycle_manager.mark_position_open(cycle.buy_side)

        logger.info(
            "(Cycle: %s) Sell-side profit taken: bought %s %s at %.2f, profit: %.2f",
            cycle.id[:8],
            trade.quantity,
            pair,
            trade.price,
            profit,
        )

        # Log inventory state after sell-side profit
        real_base, real_quote = self.inventory_manager.get_real_balance(pair)
        avail_base, avail_quote = self.inventory_manager.get_available_balance(pair)
        inventory = self.inventory_manager.get_inventory(pair)
        assert inventory is not None
        logger.debug(
            "[%s] (%s) AFTER sell-side profit: Real=(%.4f BTC, %.2f USDT), Available=(%.4f BTC, %.2f USDT), Balance=[(%.4f BTC, %.2f USDT) - (%.4f BTC, %.2f USDT)]",
            update.timestamp.strftime("%Y-%m-%d %H:%M"),
            cycle.id[:8],
            real_base,
            real_quote,
            avail_base,
            avail_quote,
            inventory.sell_side_base_virtual,
            inventory.sell_side_quote_virtual,
            inventory.buy_side_base_virtual,
            inventory.buy_side_quote_virtual,
        )

        self.notifier.notify_profit_taken(position, profit)

        # Check if cycle is complete
        self.cycle_manager.complete_cycle_if_done(cycle, update.timestamp)

    def _check_close_losing_side(
        self,
        pair: str,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Check if any open (losing) positions should be closed."""
        open_positions = self.cycle_manager.get_open_positions(pair)

        for position in open_positions:
            if self.close_losing_side_policy.should_close(position, current_price):
                cycle = self._get_cycle_for_position(position)
                if cycle is None:
                    continue
                # Execute at the target price (e.g., breakeven), not the current simulated price
                target_price = self.close_losing_side_policy.get_target_price(position)
                self._close_losing_position(position, cycle, target_price, update)

    def _close_losing_position(
        self,
        position: Position,
        cycle: Cycle,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Close a losing position at current price.

        When a position loses, it closes by executing the trade it was set up for:
        - Buy-side was set to sell base if price rose → closes by selling base
        - Sell-side was set to buy base if price dropped → closes by buying base
        """
        pair = position.pair

        # Check balance before placing order
        real_base, real_quote = self.inventory_manager.get_real_balance(pair)

        if position.side == PositionSide.BUY:
            # Buy-side closes by selling base - check we have enough
            if real_base < position.quantity:
                logger.warning(
                    "(Cycle: %s) Insufficient base balance to close buy-side: need %s, have %s",
                    cycle.id[:8],
                    position.quantity,
                    real_base,
                )
                return

            # Buy-side lost (price went down, sell-side won)
            # Buy-side closes by selling its reserved base at breakeven
            trade = self.exchange.place_market_order(
                pair=pair,
                side=TradeSide.SELL,
                quantity=position.quantity,
                expected_price=current_price,
            )

            quote_received = trade.price * trade.quantity - trade.fee
            self.inventory_manager.execute_buy_side_close(
                pair=pair,
                base_sold=trade.quantity,
                quote_received=quote_received,
            )

        else:  # SELL side
            # Sell-side closes by buying base - check we have enough quote
            quote_needed = position.quantity * current_price
            if real_quote < quote_needed:
                logger.warning(
                    "(Cycle: %s) Insufficient quote balance to close sell-side: need %s, have %s",
                    cycle.id[:8],
                    quote_needed,
                    real_quote,
                )
                return

            # Sell-side lost (price went up, buy-side won)
            # Sell-side closes by buying base with its reserved quote at breakeven
            trade = self.exchange.place_market_order(
                pair=pair,
                side=TradeSide.BUY,
                quantity=position.quantity,
                expected_price=current_price,
            )

            # For BUY: fee is in BASE, so quote_spent is just price * quantity
            # base_received is quantity MINUS fee
            quote_spent = trade.price * trade.quantity
            base_received = trade.quantity - trade.fee
            self.inventory_manager.execute_sell_side_close(
                pair=pair,
                quote_spent=quote_spent,
                base_received=base_received,
            )

        # Update position
        self.cycle_manager.add_trade_to_position(position, trade)
        self.cycle_manager.mark_position_closed(position, update.timestamp)

        # Log inventory state after closing losing position
        real_base, real_quote = self.inventory_manager.get_real_balance(pair)
        avail_base, avail_quote = self.inventory_manager.get_available_balance(pair)
        inventory = self.inventory_manager.get_inventory(pair)
        assert inventory is not None
        logger.debug(
            "[%s] (%s) AFTER %s-side close: Real=(%.4f BTC, %.2f USDT), Available=(%.4f BTC, %.2f USDT), Balance=[(%.4f BTC, %.2f USDT) - (%.4f BTC, %.2f USDT)]",
            update.timestamp.strftime("%Y-%m-%d %H:%M"),
            cycle.id[:8],
            position.side.value,
            real_base,
            real_quote,
            avail_base,
            avail_quote,
            inventory.sell_side_base_virtual,
            inventory.sell_side_quote_virtual,
            inventory.buy_side_base_virtual,
            inventory.buy_side_quote_virtual,
        )

        logger.info(
            "(Cycle: %s) Closed losing %s position at %.2f for %s",
            cycle.id[:8],
            position.side.value,
            current_price,
            pair,
        )
        self.notifier.notify_position_closed(position)

        # Check if cycle is complete
        if self.cycle_manager.complete_cycle_if_done(cycle, update.timestamp):
            # Release pending assets now that cycle is complete
            self._release_pending_for_cycle(cycle)

            # Log inventory state when cycle completes
            real_base, real_quote = self.inventory_manager.get_real_balance(pair)
            avail_base, avail_quote = self.inventory_manager.get_available_balance(pair)
            inventory = self.inventory_manager.get_inventory(pair)
            assert inventory is not None

            logger.debug(
                "[%s] CYCLE COMPLETE %s: Real=(%.4f BTC, %.2f USDT), Available=(%.4f BTC, %.2f USDT), Balance=[(%.4f BTC, %.2f USDT) - (%.4f BTC, %.2f USDT)]",
                update.timestamp.strftime("%Y-%m-%d %H:%M"),
                cycle.id[:8],
                real_base,
                real_quote,
                avail_base,
                avail_quote,
                inventory.sell_side_base_virtual,
                inventory.sell_side_quote_virtual,
                inventory.buy_side_base_virtual,
                inventory.buy_side_quote_virtual,
            )
            self.notifier.notify_cycle_completed(cycle)

    def _get_cycle_for_position(self, position: Position) -> Cycle | None:
        """Get the cycle containing this position."""
        open_cycles = self.cycle_manager.get_open_cycles(position.pair)
        for cycle in open_cycles:
            if cycle.buy_side and cycle.buy_side.id == position.id:
                return cycle
            if cycle.sell_side and cycle.sell_side.id == position.id:
                return cycle
        return None

    def _release_pending_for_cycle(self, cycle: Cycle) -> None:
        """Release pending assets when a cycle completes.

        When buy-side wins, the quote received from selling was marked pending.
        When sell-side wins, the base received from buying was marked pending.
        Now that cycle is complete, we release it to available.
        """
        pair = cycle.pair

        # Determine which side won (has PROFIT_TAKEN status)
        buy_side_won = (
            cycle.buy_side is not None and cycle.buy_side.status == PositionStatus.PROFIT_TAKEN
        )

        if buy_side_won and cycle.buy_side:
            # Buy-side won: release the quote received from selling
            # Sum quote received from all trades on buy-side
            pending_quote = Decimal("0")
            for trade in cycle.buy_side.trades:
                if trade.side == TradeSide.SELL:
                    # quote_received = trade.value - trade.fee (approximately)
                    pending_quote += trade.price * trade.quantity - trade.fee

            self.inventory_manager.release_pending_on_cycle_complete(
                pair=pair,
                buy_side_won=True,
                pending_quote=pending_quote,
            )
            logger.debug(
                "Released %.2f pending quote for completed cycle %s (buy-side won)",
                pending_quote,
                cycle.id[:8],
            )
        else:
            # Sell-side won: release the base received from buying
            # For BUY trades, fee is in base, so base_received = quantity - fee
            pending_base = Decimal("0")
            if cycle.sell_side:
                for trade in cycle.sell_side.trades:
                    if trade.side == TradeSide.BUY:
                        pending_base += trade.quantity - trade.fee

            self.inventory_manager.release_pending_on_cycle_complete(
                pair=pair,
                buy_side_won=False,
                pending_base=pending_base,
            )
            logger.debug(
                "Released %.4f pending base for completed cycle %s (sell-side won)",
                pending_base,
                cycle.id[:8],
            )

    def _check_stale_cycles(
        self,
        pair: str,
        current_price: Decimal,
        update: PriceUpdate,
    ) -> None:
        """Force-close cycles that have exceeded max_cycle_age_days."""
        pair_config = self.config.get_pair(pair)
        max_age_days = pair_config.max_cycle_age_days
        if max_age_days <= 0:
            return

        max_age = timedelta(days=max_age_days)
        open_cycles = self.cycle_manager.get_open_cycles(pair)

        for cycle in open_cycles:
            age = update.timestamp - cycle.created_at
            if age <= max_age:
                continue

            # Cycle is stale - force close all open positions
            logger.info(
                "Cycle %s is stale (age: %d days, max: %d days) - force closing",
                cycle.id[:8],
                age.days,
                max_age_days,
            )

            for position in [cycle.buy_side, cycle.sell_side]:
                if position is None:
                    continue
                if position.status == PositionStatus.OPEN:
                    self._close_losing_position(position, cycle, current_price, update)
                elif position.status == PositionStatus.VIRTUAL:
                    # Virtual position never traded - just mark it closed and release reservation
                    self.cycle_manager.mark_position_closed(position, update.timestamp)
                    if position.side == PositionSide.BUY:
                        self.inventory_manager.release_virtual(
                            pair=pair,
                            side=PositionSide.BUY,
                            base_amount=position.quantity,
                        )
                    else:
                        quote_amount = position.quantity * position.entry_price
                        self.inventory_manager.release_virtual(
                            pair=pair,
                            side=PositionSide.SELL,
                            quote_amount=quote_amount,
                        )

            # Complete the cycle
            self.cycle_manager.complete_cycle_if_done(cycle, update.timestamp)
