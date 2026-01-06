# DICS - Dual-Inventory Cycle Strategy

A cryptocurrency trading bot that harvests volatility by maintaining two inventories (BTC + USDT) and profiting from price oscillations around Point of Control (POC).

## Core Strategy Concept

DICS exploits the mean-reverting nature of price oscillations:

1. **Calculate POC** - Find the price level with highest trading volume (3-day lookback)
2. **Open Cycle** - Create two virtual positions at POC (no real trade yet):
   - BUY side: profits when price rises (gains USDT)
   - SELL side: profits when price falls (gains BTC)
3. **Take Profit** - When price moves ±5% from POC, the winning side executes a real trade
4. **Average In** (optional) - Losing side can add trades at better prices to improve avg entry
5. **Close Losing Side** - When price returns to target (breakeven, profit, or accept loss)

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

Tracks the **real balance** (actual exchange balance). Available amounts are derived from open cycle reservations.

```python
@dataclass
class Inventory:
    id: str
    pair: str
    base_asset: str          # e.g., "BTC"
    quote_asset: str         # e.g., "USDT"
    base_total: Decimal      # Real balance (actual BTC owned)
    quote_total: Decimal     # Real balance (actual USDT owned)
    base_reserve: Decimal    # Never trade below this
    quote_reserve: Decimal

```

### Inventory Accounting Model

The strategy uses a **real + virtual inventory** model:

- **Real balance**: Actual assets owned (changes only on executed trades)
- **Virtual inventory**: Per-cycle simulated positions (what each side "holds")

#### Example: Complete Cycle Walkthrough

**Initial state:**

```
Real Balance: 100,000 USDT, 1.0 BTC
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

Buy-side: PROFIT_TAKEN (closed with +500 USDT profit)
Sell-side: now OPEN (waiting to close, still has 10k USDT reserved)

Available for new cycles: 100,500 USDT, 0.9 BTC
```

**Step 3: Price returns to $100,000 → Sell-side closes at breakeven**

Sell-side closes. Execute real trade: Buy 0.1 BTC at $100,000 → spend 10,000 USDT

```
Real Balance: 100,500 USDT, 1.0 BTC  ← profit locked in!

Cycle COMPLETED. Net profit: +500 USDT
Both sides closed, no more reservations.

Available for new cycles: 100,500 USDT, 1.0 BTC
```

#### Key Principles

1. **Real balance only changes on executed trades** - not on cycle open/close
2. **Reservations track "locked" assets** - assets committed to open cycles
3. **Available = Real - Reserved** - computed dynamically from open cycles
4. **Each cycle side has virtual inventory** - simulates the outcome if that side wins
5. **Winner executes trade, loser releases reservation** - only one side ever trades to close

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
    timestamp: datetime
```

---

## Ports (Interfaces)

Ports define contracts that adapters must implement.

### `Exchange`

Trade execution abstraction.

```python
class Exchange(ABC):
    def place_market_order(pair, side, quantity) -> Trade
    def get_balance(asset) -> Decimal
    def get_min_quantity(pair) -> Decimal
    def get_quantity_precision(pair) -> int
    def get_price_precision(pair) -> int
```

### `DataFeed`

Price and trade data abstraction.

```python
class DataFeed(ABC):
    def subscribe_price(pair, callback) -> None
    def unsubscribe_price(pair) -> None
    def get_current_price(pair) -> Decimal
    def get_trades(pair, start, end) -> list[TradeData]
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

Policies encapsulate strategy decisions that can vary between backtest configurations.

### `CycleOpenPolicy`

Decides when to open a new cycle.

```python
class CycleOpenPolicy(ABC):
    def should_open(pair, current_price, last_cycle) -> bool
```

**Default: `SpacingCycleOpenPolicy`** - Opens when price moves X% from last cycle POC.

### `AveragingPolicy`

Decides when to average into a losing position.

```python
class AveragingPolicy(ABC):
    def should_average_in(position, current_price, update) -> bool
    def get_quantity(position, current_price) -> Decimal
```

**Implementations:**

- `NoAveragingPolicy` - Never averages (simplest)
- `FixedQuantityAveragingPolicy` - Averages with same qty when price moves X%

**Future:** `SupertrendAveragingPolicy` - Only average when indicator confirms

### `CloseLosingSidePolicy`

Decides when to close the losing side.

```python
class CloseLosingSidePolicy(ABC):
    def should_close(position, current_price) -> bool
    def get_target_price(position) -> Decimal
```

**Default: `TargetCloseLosingSidePolicy`** - Configurable target:

- `target_pct=0` → Breakeven (return to avg_price)
- `target_pct=1` → 1% profit
- `target_pct=-1` → Accept 1% loss to free capital

---

## Core Managers

### `StrategyEngine`

Main orchestrator. Subscribes to price updates and coordinates all managers.

**Flow on each price update:**

1. Check if should open new cycle → `CycleOpenPolicy`
2. Check profit targets for virtual positions
3. Check averaging for open (losing) positions → `AveragingPolicy`
4. Check if losing side should close → `CloseLosingSidePolicy`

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

Tracks real balance and computes available amounts from open cycle reservations.

```python
class InventoryManager:
    def get_real_balance(pair) -> tuple[Decimal, Decimal]  # (base, quote)
    def get_available(pair) -> tuple[Decimal, Decimal]     # real - reserved
    def add_base(pair, amount) -> None      # From trade (bought BTC)
    def add_quote(pair, amount) -> None     # From trade (sold BTC for USDT)
    def deduct_base(pair, amount) -> None   # From trade (sold BTC)
    def deduct_quote(pair, amount) -> None  # From trade (spent USDT)
```

**Note:** Reservations are computed by summing `reserved_base` and `reserved_quote` from all open cycles via `CycleManager.get_total_reserved(pair)`.

### `POCCalculator`

Calculates Point of Control from volume profile.

```python
class POCCalculator:
    def calculate(pair) -> POC
```

### `PositionSizer`

Determines position sizes based on available inventory.

```python
class PositionSizer:
    def can_open_cycle(pair) -> bool
    def calculate_size(pair) -> tuple[Decimal, Decimal]  # (base_qty, quote_qty)
```

---

## Configuration

```yaml
# config/settings.yaml
strategy:
  pairs: ["BTCUSDT"]
  volume_profile_lookback_days: 3
  cycle_spacing_pct: "5.0" # New cycle when price moves 5% from last
  profit_target_pct: "5.0" # Take profit at 5% move
  lose_side_target_pct: "0.0" # 0=breakeven, 1=1% profit, -1=accept loss
  lose_side_tolerance_pct: "0.1"
  max_cycles: 10

inventory:
  BTCUSDT:
    initial_base: "1.0" # 1 BTC
    initial_quote: "100000" # 100k USDT
    min_base_reserve: "0.1" # Keep 0.1 BTC minimum
    min_quote_reserve: "10000" # Keep 10k USDT minimum

exchange:
  name: "binance"
  api_key: ""
  api_secret: ""
  testnet: true

database:
  url: "postgresql://localhost:5432/dics"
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

2. **Multi-pair Support**
   - Already designed for it, just needs testing

3. **Telegram Notifications**
   - `TelegramNotifier` adapter

4. **Web Dashboard**
   - View cycles, positions, P&L

5. **Risk Management**
   - Max drawdown limits
   - Daily loss limits
