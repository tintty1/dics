# DICS - Dual-Inventory Cycle Strategy

A cryptocurrency trading bot that harvests volatility by maintaining two inventories (BTC + USDT) and profiting from price oscillations around Point of Control (POC).

## Core Strategy Concept

DICS exploits the mean-reverting nature of price oscillations:

1. **Calculate POC** - Find the price level with highest trading volume (configurable lookback, default 3 days)
2. **Open Cycle** - Create two virtual positions at POC (no real trade yet):
   - BUY side: profits when price rises (gains USDT)
   - SELL side: profits when price falls (gains BTC)
3. **Take Profit** - When price moves ±X% from POC (configurable, default 5%), the winning side executes a real trade
4. **Average In** (optional) - Losing side can add trades at better prices to improve avg entry
5. **Close Losing Side** - When price returns to target (breakeven, profit, or accept loss) or auto close after N days (configurable)

**Key Insight**: One side always wins. The strategy profits from volatility regardless of direction.

## Architecture

Hexagonal (Ports & Adapters) architecture for clean separation of concerns:

```
src/dics/
├── domain/           # Entities and value objects (no dependencies)
├── core/             # Business logic managers
├── ports/            # Abstract interfaces (contracts)
├── adapters/         # Concrete implementations
│   ├── binance/      # Live exchange adapter
│   ├── backtest/     # Simulated trading adapter
│   ├── postgres/     # Database adapter
│   ├── notifier/     # Console/Telegram notifications
│   └── policies/     # Strategy policies
├── config/           # Configuration loading and dataclasses
└── runners/          # Application entry points
```

### Design Principles

- **KISS** - Keep implementations simple and focused
- **SOLID** - Single responsibility, dependency inversion via ports
- **Testability** - All dependencies injectable, pure domain logic
- **Flexibility** - Policies are pluggable for backtesting different strategies

---

## Domain Model

### Entities (have identity, mutable state)

#### `Trade`

An executed trade on the exchange.

```python
@dataclass
class Trade:
    id: str
    position_id: str
    pair: str
    side: TradeSide          # BUY or SELL
    price: Decimal
    quantity: Decimal
    fee: Decimal
    fee_asset: str
    executed_at: datetime
    exchange_order_id: str | None
```

#### `Position`

One side of a cycle (buy or sell). Can have multiple trades (averaging).

```python
@dataclass
class Position:
    id: str
    cycle_id: str
    side: PositionSide       # BUY or SELL
    entry_price: Decimal     # Initial POC price
    quantity: Decimal        # Size in base asset
    status: PositionStatus   # VIRTUAL → OPEN → PROFIT_TAKEN/CLOSED_*
    trades: list[Trade]      # All trades for this position

    @property
    def avg_price(self) -> Decimal:
        """Weighted average price across all trades"""
```

**Position Lifecycle:**

```
VIRTUAL ──────────────────┬──────────────────────────────────────> PROFIT_TAKEN
   │                      │                                            (winner)
   │                      │ price hits profit target
   │                      │ (execute real trade to close)
   │                      │
   │  other side profits  │
   │  (this side loses)   │
   ▼                      │
 OPEN ────────────────────┴──────────────────────────────────────> CLOSED
   │                                                                   (loser)
   │ (can average in)                    price returns to target
   │                                     (execute real trade to close)
   ▼
 CLOSED_MANUAL (stuck cycles, manual intervention)
```

#### `Cycle`

A complete trading cycle with two opposing positions.

```python
@dataclass
class Cycle:
    id: str
    pair: str
    poc: Decimal             # Point of Control price
    created_at: datetime
    status: CycleStatus      # OPEN → COMPLETED
    buy_side: Position
    sell_side: Position
    completed_at: datetime | None
```

#### `Inventory`

Tracks the **real balance** (actual exchange balance).

```python
@dataclass
class Inventory:
    id: str
    pair: str
    base_asset: str          # e.g., "BTC"
    quote_asset: str         # e.g., "USDT"
    base_real: Decimal      # Real balance (actual BTC owned)
    quote_real: Decimal     # Real balance (actual USDT owned)
    sell_side_base_virtual: Decimal
    buy_side_base_virtual: Decimal
    sell_side_quote_virtual: Decimal
    buy_side_quote_virtual: Decimal

```

### Inventory Accounting Model

The strategy uses a **real + virtual inventory** model:

- **Real balance**: Actual assets owned (changes only on executed trades)
- **Virtual inventory**: Virtual assets each side "holds"

#### Example: Complete Cycle Walkthrough

**Initial state:**

```
Real Balance: 100,000 USDT, 1.0 BTC
BUY: (100,000 USDT, 0 BTC)
SELL: (0 USDT, 1 BTC)
```

**Step 1: Cycle opens at POC = $100,000**

No trades execute yet. Both sides are VIRTUAL. We reserve assets for both outcomes:

- Buy-side reserves: 0.1 BTC (will sell if price rises)
- Sell-side reserves: 10,000 USDT (will spend if price drops)

```
Real Balance: 100,000 USDT, 1.0 BTC (unchanged - no trades yet)

Virtual Inventories (what each side "holds"):
  Buy-side:  90,000 USDT, 0.1 BTC  (reserved 10k USDT worth of BTC to sell)
  Sell-side: 10,000 USDT, 0.9 BTC  (reserved 10k USDT to buy BTC)

Available for new cycles: 90,000 USDT, 0.9 BTC
```

**Step 2: Price rises to $105,000 → Buy-side takes profit**

Buy-side wins! Execute real trade: Sell 0.1 BTC at $105,000 → receive 10,500 USDT (minus fees)

```
Real Balance: 110,500 USDT, 0.9 BTC  ← actual trade executed!

Buy-side: (100,500 USDT, 0 BTC) PROFIT_TAKEN (closed with +500 USDT profit)
Sell-side: (10,000 USDT, 0.9 BTC) now OPEN (waiting to close, still has 10k USDT reserved)

Available for new cycles: 100,500 USDT, 0.9 BTC
```

**Step 3: Price returns to $100,000 → Sell-side closes at breakeven**

Sell-side closes. Execute real trade: Buy 0.1 BTC at $100,000 → spend 10,000 USDT

```
Real Balance: 100,500 USDT, 1.0 BTC  ← profit locked in!

BUY: (100,500USDT, 0 BTC)
SELL: (0USDT, 1 BTC) CLOSED

Cycle COMPLETED. Net profit: +500 USDT
Both sides closed, no more reservations.

Available for new cycles: 100,500 USDT, 1.0 BTC
```

### Value Objects (immutable, no identity)

```python
class CycleStatus(Enum):
    OPEN = "open"
    COMPLETED = "completed"
    CLOSED_MANUAL = "closed_manual"

class PositionStatus(Enum):
    VIRTUAL = "virtual"           # No real trade yet
    OPEN = "open"                 # Has trades, at loss
    PROFIT_TAKEN = "profit_taken" # Winner closed
    CLOSED = "closed"
    CLOSED_MANUAL = "closed_manual"

class PositionSide(Enum):
    BUY = "buy"   # Profits in quote (USDT)
    SELL = "sell" # Profits in base (BTC)

class TradeSide(Enum):
    BUY = "buy"
    SELL = "sell"

@dataclass(frozen=True)
class POC:
    price: Decimal
    calculated_at: datetime
    lookback_start: datetime
    lookback_end: datetime
    volume: Decimal

@dataclass(frozen=True)
class PriceUpdate:
    pair: str
    price: Decimal
    open: Decimal
    high: Decimal
    low: Decimal
    open_timestamp: datetime
    timestamp: datetime
```

---

## Ports (Interfaces)

Ports define contracts that adapters must implement.

### `Exchange`

Trade execution abstraction.

```python
class Exchange(ABC):
    def place_market_order(pair, side, quantity)
    def place_limit_order(pair, side, quantity, price)
    def get_balance(asset) -> Decimal
    def get_min_quantity(pair) -> Decimal
    def get_quantity_precision(pair) -> int
    def get_price_precision(pair) -> int
```

### `DataFeed`

Price and trade data abstraction.

```python
class DataFeed(ABC):
    async def subscribe_price(pair, callback) -> None
    async def unsubscribe_price(pair) -> None
    async def get_current_price(pair) -> Decimal
    async def get_trades(pair, start, end) -> list[TradeData]
```

### `Clock`

Time abstraction (real or simulated for backtest).

```python
class Clock(ABC):
    def now() -> datetime
    def sleep(seconds) -> None
```

### `Notifier`

Notification abstraction.

```python
class Notifier(ABC):
    def notify_cycle_opened(cycle) -> None
    def notify_profit_taken(position, profit) -> None
    def notify_position_closed(position) -> None
    def notify_cycle_completed(cycle) -> None
    def notify_error(error, context) -> None
```

### Repositories

Persistence abstractions.

```python
class CycleRepository(ABC):
    def save(cycle) -> None
    def get(cycle_id) -> Cycle | None
    def get_open_by_pair(pair) -> list[Cycle]
    def get_last_by_pair(pair) -> Cycle | None
    def update(cycle) -> None

class PositionRepository(ABC):
    def save(position) -> None
    def get(position_id) -> Position | None
    def get_by_status(pair, status) -> list[Position]
    def get_virtual_by_pair(pair) -> list[Position]
    def update(position) -> None

class TradeRepository(ABC):
    def save(trade) -> None
    def get_by_position(position_id) -> list[Trade]

class InventoryRepository(ABC):
    def save(inventory) -> None
    def get(pair) -> Inventory | None
    def update(inventory) -> None
```

---

## Pluggable Policies

Policies encapsulate strategy decisions that can vary between backtest configurations. All policies receive `Config` to access pair-specific settings.

### `CycleOpenPolicy`

Decides when to open a new cycle.

```python
class CycleOpenPolicy(ABC):
    def __init__(self, config: Config):
        self.config = config

    def should_open(self, pair: str, current_price: Decimal, last_cycle: Cycle | None) -> bool:
        pair_config = self.config.get_pair(pair)
        # Use pair_config.min_cycle_spacing_pct
```

**Default: `SpacingCycleOpenPolicy`** - Opens when price moves X% from last cycle POC.

### `AveragingPolicy`

Decides when to average into a losing position.

```python
class AveragingPolicy(ABC):
    def __init__(self, config: Config):
        self.config = config

    def should_average_in(self, position: Position, current_price: Decimal, update: PriceUpdate) -> bool:
        pair_config = self.config.get_pair(position.pair)
        # Use pair_config.averaging_enabled, pair_config.averaging_threshold_pct

    def get_quantity(self, position: Position, current_price: Decimal) -> Decimal:
        ...
```

**Implementations:**

- `NoAveragingPolicy` - Never averages (simplest)
- `FixedQuantityAveragingPolicy` - Averages with same qty when price moves X%

**Future:** `SupertrendAveragingPolicy` - Only average when indicator confirms

### `CloseLosingSidePolicy`

Decides when to close the losing side.

```python
class CloseLosingSidePolicy(ABC):
    def __init__(self, config: Config):
        self.config = config

    def should_close(self, position: Position, current_price: Decimal) -> bool:
        pair_config = self.config.get_pair(position.pair)
        # Use pair_config.close_target_pct, pair_config.max_cycle_age_days

    def get_target_price(self, position: Position) -> Decimal:
        ...
```

**Default: `TargetCloseLosingSidePolicy`** - Configurable target:

- `close_target_pct=0` → Breakeven (return to avg_price)
- `close_target_pct=1` → 1% profit
- `close_target_pct=-1` → Accept 1% loss to free capital

---

## Core Managers

### `StrategyEngine`

Main orchestrator. Receives `Config` and coordinates all managers across multiple pairs.

```python
class StrategyEngine:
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
        # ... store dependencies

    async def run(self):
        """Subscribe to all configured pairs and process updates."""
        for pair in self.config.pair_symbols:
            await self.data_feed.subscribe_price(
                pair,
                lambda update: self._on_price_update(pair, update)
            )

    def _on_price_update(self, pair: str, update: PriceUpdate):
        """Handle price update for a specific pair."""
        pair_config = self.config.get_pair(pair)
        # 1. Check if should open new cycle → CycleOpenPolicy
        # 2. Check profit targets for virtual positions
        # 3. Check averaging for open (losing) positions → AveragingPolicy
        # 4. Check if losing side should close → CloseLosingSidePolicy
```

### `CycleManager`

Manages cycle lifecycle and position state.

```python
class CycleManager:
    def create_cycle(pair, poc, buy_qty, sell_qty, timestamp) -> Cycle
    def get_last_cycle(pair) -> Cycle | None
    def get_virtual_positions(pair) -> list[Position]
    def get_open_positions(pair) -> list[Position]
    def record_profit_taken(position, profit) -> None
    def update_position(position) -> None
    def complete_cycle_if_done(cycle, timestamp) -> Cycle | None
```

### `InventoryManager`

Tracks real and virtual balance

```python
class InventoryManager:
    def get_real_balance(pair) -> tuple[Decimal, Decimal]  # (base, quote)
    def get_virtual_balance(pair) # (base, quote) of buy side and sell side
    def add_base_virtual(pair, side, amount) -> None
    def add_base_real(pair, amount) -> None
    def add_quote_virtual(pair, side, amount) -> None
    def add_quote_real(pair, amount) -> None
    def deduct_base_virtual(pair, side, amount) -> None
    def deduct_base_real(pair, amount) -> None
    def deduct_quote_virtual(pair, side, amount) -> None
    def deduct_quote_real(pair, amount) -> None
```

### `POCCalculator`

Calculates Point of Control from volume profile.

```python
class POCCalculator:
    def calculate(pair) -> POC
```

### `PositionSizer`

Determines position sizes based on available inventory and pair configuration.

```python
class PositionSizer:
    def __init__(self, config: Config, inventory_manager: InventoryManager):
        self.config = config
        self.inventory_manager = inventory_manager

    def can_open_cycle(self, pair: str) -> bool:
        pair_config = self.config.get_pair(pair)
        # Check if inventory has enough for pair_config.base_position_size / quote_position_size

    def calculate_size(self, pair: str) -> tuple[Decimal, Decimal]:
        pair_config = self.config.get_pair(pair)
        return (pair_config.base_position_size, pair_config.quote_position_size)
```

---

## Configuration

The strategy uses a unified configuration system where all settings - including per-pair parameters - are accessible through a single `Config` object. Any component can access pair-specific settings using the pair key.

### Configuration Structure

```python
@dataclass
class PairConfig:
    """Per-pair strategy parameters."""
    pair: str

    # Position sizing
    base_position_size: Decimal  # Size in base asset per cycle
    quote_position_size: Decimal  # Size in quote asset per cycle

    # Profit taking
    profit_target_pct: Decimal = Decimal("5.0")  # Take profit at ±5%

    # Cycle spacing
    min_cycle_spacing_pct: Decimal = Decimal("2.0")  # Min distance between cycles

    # Losing side
    close_target_pct: Decimal = Decimal("0.0")  # 0 = breakeven, -1 = accept 1% loss
    max_cycle_age_days: int = 30  # Auto-close after N days

    # Averaging
    averaging_enabled: bool = True
    averaging_threshold_pct: Decimal = Decimal("3.0")  # Average when X% underwater
    max_averages: int = 2


@dataclass
class Config:
    """Global configuration with embedded pair configs."""

    # Per-pair settings (keyed by pair symbol)
    pairs: dict[str, PairConfig]  # e.g., {"BTCUSDT": PairConfig(...), "ETHUSDT": PairConfig(...)}

    # Risk settings
    max_open_cycles_per_pair: int = 5
    max_total_open_cycles: int = 20

    # Timing
    poc_lookback_days: int = 3
    price_update_interval_ms: int = 1000

    # Logging
    log_level: str = "INFO"

    # Environment
    dry_run: bool = False  # If True, no real trades executed

    def get_pair(self, pair: str) -> PairConfig:
        """Get configuration for a specific pair."""
        return self.pairs[pair]

    @property
    def pair_symbols(self) -> list[str]:
        """List of all configured pair symbols."""
        return list(self.pairs.keys())
```

### Adapter Configuration Injection

All adapters receive the global `Config` at instantiation. Any adapter can access pair-specific settings:

```python
# Example: Adapters receive config via constructor
class BinanceExchange(Exchange):
    def __init__(self, config: Config, credentials: BinanceCredentials):
        self.config = config
        self.credentials = credentials
        # Access pair config: self.config.get_pair("BTCUSDT").profit_target_pct

class PostgresRepository(CycleRepository):
    def __init__(self, config: Config, connection_string: str):
        self.config = config
        self.connection_string = connection_string

class TelegramNotifier(Notifier):
    def __init__(self, config: Config, bot_token: str, chat_id: str):
        self.config = config
        # Can use config.log_level to filter notifications
```

### Configuration Loading

```yaml
# config.yaml
max_open_cycles_per_pair: 5
max_total_open_cycles: 20
poc_lookback_days: 3
price_update_interval_ms: 1000
log_level: "INFO"
dry_run: false

pairs:
  BTCUSDT:
    base_position_size: "0.01"
    quote_position_size: "1000"
    profit_target_pct: "5.0"
    min_cycle_spacing_pct: "2.0"
    averaging_enabled: true
    averaging_threshold_pct: "3.0"
    max_averages: 2

  ETHUSDT:
    base_position_size: "0.1"
    quote_position_size: "500"
    profit_target_pct: "4.0"
    min_cycle_spacing_pct: "1.5"
    averaging_enabled: false
```

```python
def load_config(path: str) -> Config:
    with open(path) as f:
        raw = yaml.safe_load(f)

    pairs = {
        pair: PairConfig(pair=pair, **settings)
        for pair, settings in raw.pop("pairs").items()
    }

    return Config(pairs=pairs, **raw)
```

---

## Running

```bash
# Install dependencies
uv sync --extra dev

# Run tests
uv run pytest tests/unit -v

# Run backtest (TODO)
uv run python -m dics.runners.backtest

# Run live (TODO)
uv run python -m dics.runners.live
```

---

## Testing Strategy

- **Unit tests**: Test each manager/policy in isolation with mocks
- **Integration tests**: Test with real PostgreSQL (docker-compose)
- **Backtest**: Run strategy on historical data to validate profitability

```bash
# Run all unit tests
uv run pytest tests/unit -v

# Run with coverage
uv run pytest tests/unit --cov=dics --cov-report=term-missing
```

---

## Development Guidelines

1. **Domain First** - Start with entities/value objects, then ports, then adapters
2. **Test Policies** - Each policy should have dedicated tests
3. **Inject Dependencies** - Never instantiate adapters inside core logic
4. **Decimal Everywhere** - Use `Decimal` for all monetary values
5. **Manual Escape Hatch** - Stuck cycles can be closed via direct DB update

---

## Future Enhancements

1. **Indicator-based Policies**
   - `SupertrendAveragingPolicy` - Only average when Supertrend confirms
   - `RSIAveragingPolicy` - Average on oversold/overbought

2. **Telegram Notifications**
   - `TelegramNotifier` adapter

3. **Web Dashboard**
   - View cycles, positions, P&L

4. **Risk Management**
   - Max drawdown limits
   - Daily loss limits
