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

The strategy uses a **real + virtual inventory** model with **dynamic position sizing**:

- **Real balance**: Actual assets owned (changes only on executed trades)
- **Virtual inventory**: Virtual assets each side "holds"
- **Pending assets**: Assets reserved for open cycles (can't be used for new cycles)
- **Available assets**: Assets that can be used for new cycles

#### Dynamic Position Sizing

Position sizes are calculated dynamically based on available assets and remaining cycle slots:

```
base_per_cycle = available_base / remaining_slots
quote_per_cycle = available_quote / remaining_slots

where:
  remaining_slots = max_open_cycles - open_cycles
  available_base = sell_side_base - pending_base (from open cycles)
  available_quote = buy_side_quote - pending_quote (from open cycles)
```

**Key principles:**
1. **Equal initial split**: Start with 50% in base, 50% in quote (equal value)
2. **Slot-based allocation**: Divide available assets by remaining cycle slots
3. **Pending assets locked**: Assets from open cycles can't be used until cycle completes
4. **Each side tracks separately**: Sell-side manages base, buy-side manages quote

#### Example: Multi-Cycle Walkthrough

**Initial state:**

```
Price: 100,000 USDT/BTC
Max cycles: 10
Real Balance: 100,000 USDT, 1.0 BTC (equal value: 50% each)

Virtual Inventories:
  Sell-side: (1.0 BTC, 0 USDT)     ← holds all base
  Buy-side:  (0 BTC, 100,000 USDT) ← holds all quote
```

**Cycle 0 opens at POC = 100,000:**

Position sizes: `1.0 BTC / 10 = 0.1 BTC`, `100k / 10 = 10k USDT`

```
Real Balance: 100,000 USDT, 1.0 BTC (unchanged - no trades yet)

Virtual Inventories (after transfer):
  Sell-side: (0.9 BTC, 10,000 USDT)  ← gave 0.1 BTC, received 10k USDT
  Buy-side:  (0.1 BTC, 90,000 USDT)  ← received 0.1 BTC, gave 10k USDT

Pending (cycle 0): 0.1 BTC (buy-side), 10k USDT (sell-side)
Available for new cycles: 0.9 BTC, 90,000 USDT
```

**Price rises to 103,000 → Cycle 1 opens:**

Remaining slots: `10 - 1 = 9`
Position sizes: `0.9 BTC / 9 = 0.1 BTC`, `90k / 9 = 10k USDT`

```
Real Balance: 100,000 USDT, 1.0 BTC (unchanged)

Virtual Inventories:
  Sell-side: (0.8 BTC, 20,000 USDT)
  Buy-side:  (0.2 BTC, 80,000 USDT)

Pending: 0.2 BTC (buy-side), 20k USDT (sell-side)
Available: 0.8 BTC, 80,000 USDT
```

**Price rises to 105,000 → Cycle 0 buy-side takes profit:**

Buy-side sells 0.1 BTC at 105k → receives 10,500 USDT (profit: +500 USDT)

```
Real Balance: 110,500 USDT, 0.9 BTC  ← trade executed!

Virtual Inventories:
  Sell-side: (0.8 BTC, 20,000 USDT)  ← unchanged, still waiting
  Buy-side:  (0.1 BTC, 90,500 USDT)  ← sold 0.1 BTC, +10.5k USDT

Cycle 0: Buy-side PROFIT_TAKEN, Sell-side OPEN (still has 10k pending)
Cycle 1: Both sides VIRTUAL

Pending: 0.1 BTC (cycle 1), 20k USDT (10k cycle 0 + 10k cycle 1)
Available: 0.8 BTC, 80,000 USDT (can't use cycle 0's 10.5k until complete)
```

**Price rises to 106,000 → Cycle 2 opens:**

Open cycles: 2 (cycle 0 incomplete, cycle 1 open)
Remaining slots: `10 - 2 = 8`
Position sizes: `0.8 BTC / 8 = 0.1 BTC`, `80k / 8 = 10k USDT`

```
Real Balance: 110,500 USDT, 0.9 BTC

Virtual Inventories:
  Sell-side: (0.7 BTC, 30,000 USDT)
  Buy-side:  (0.2 BTC, 80,500 USDT)

Pending: 0.2 BTC, 30k USDT
Available: 0.7 BTC, 70,000 USDT
```

**Price drops to 101,000 → Cycle 2 sell-side takes profit:**

Sell-side buys 0.1 BTC at 101k → spends ~10,100 USDT

```
Real Balance: 100,400 USDT, 1.0 BTC

Cycle 2: Sell-side PROFIT_TAKEN, Buy-side OPEN
```

**Price returns to 100,000 → Cycle 0 completes:**

Sell-side closes at breakeven: buys 0.1 BTC with 10k USDT (the pending amount)

```
Real Balance: 100,400 USDT, 1.0 BTC  ← back to 1 BTC, profit locked!

Cycle 0 COMPLETED. The 10.5k USDT from profit is now AVAILABLE.
Cycle 1: still OPEN
Cycle 2: Buy-side still OPEN

Next cycle will use: 
  Sell-side: (available_base) / (10 - 2) slots
  Buy-side: (available_quote including released 10.5k) / 8 slots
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

Calculates dynamic position sizes based on available inventory and remaining cycle slots.

```python
class PositionSizer:
    def __init__(self, config: Config, inventory_manager: InventoryManager, cycle_manager: CycleManager):
        self.config = config
        self.inventory_manager = inventory_manager
        self.cycle_manager = cycle_manager

    def can_open_cycle(self, pair: str) -> bool:
        """Check if we have capacity and inventory for a new cycle."""
        open_cycles = len(self.cycle_manager.get_open_cycles(pair))
        if open_cycles >= self.config.max_open_cycles_per_pair:
            return False
        base_size, quote_size = self.calculate_size(pair)
        return base_size > 0 and quote_size > 0

    def calculate_size(self, pair: str) -> tuple[Decimal, Decimal]:
        """Calculate position sizes for a new cycle.
        
        Returns (base_per_cycle, quote_per_cycle) where:
          base_per_cycle = available_base / remaining_slots
          quote_per_cycle = available_quote / remaining_slots
        """
        open_cycles = len(self.cycle_manager.get_open_cycles(pair))
        remaining_slots = self.config.max_open_cycles_per_pair - open_cycles
        
        if remaining_slots <= 0:
            return (Decimal("0"), Decimal("0"))
        
        available_base, available_quote = self.inventory_manager.get_available_balance(pair)
        
        base_per_cycle = available_base / remaining_slots
        quote_per_cycle = available_quote / remaining_slots
        
        return (base_per_cycle, quote_per_cycle)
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

    # Initial inventory (equal value split recommended)
    initial_base: Decimal    # Initial base asset (e.g., 1.0 BTC)
    initial_quote: Decimal   # Initial quote asset (e.g., 100000 USDT)

    # Profit taking
    profit_target_pct: Decimal = Decimal("5.0")  # Take profit at ±5%

    # Cycle spacing
    min_cycle_spacing_pct: Decimal = Decimal("2.0")  # Min distance between cycle POCs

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
    max_open_cycles_per_pair: int = 10  # Position size = available / max_open_cycles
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
max_open_cycles_per_pair: 10   # Position size = available_assets / 10
max_total_open_cycles: 20
poc_lookback_days: 3
price_update_interval_ms: 1000
log_level: "INFO"
dry_run: false

pairs:
  BTCUSDT:
    # Initial inventory (equal value recommended: 1 BTC @ 100k = 100k USDT)
    initial_base: "1.0"
    initial_quote: "100000"
    
    # Strategy parameters
    profit_target_pct: "5.0"
    min_cycle_spacing_pct: "3.0"
    close_target_pct: "0.0"      # Breakeven for losing side
    max_cycle_age_days: 30
    
    # Averaging (optional)
    averaging_enabled: false

  ETHUSDT:
    initial_base: "10.0"
    initial_quote: "35000"       # 10 ETH @ 3500 = 35k USDT
    profit_target_pct: "4.0"
    min_cycle_spacing_pct: "2.0"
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
