# Dual-Inventory Cycle Strategy (DICS)

## Philosophy

DICS is a **low blow-up probability**, inventory-based crypto trading strategy designed to **harvest volatility** by growing two separate inventories (base asset + quote asset) over time.

The strategy does **not predict direction**. Instead, it:

- Maintains **two inventories** (e.g., BTC + USDT)
- Extracts profit from **price oscillations around Point of Control (POC)**
- Uses **bounded, pre-defined rules** to avoid liquidation-style risk
- Compounds gains into both inventories over time

**Goal:** Grow both USDT and BTC inventories. Long-term BTC appreciation converts BTC gains into additional USDT value.

---

## Parameters

| Parameter                 | Description                                     | Default      |
| ------------------------- | ----------------------------------------------- | ------------ |
| `volume_profile_lookback` | Period for POC calculation                      | 3 days       |
| `cycle_spacing_pct`       | Price move from last cycle to trigger new cycle | 5%           |
| `profit_target_pct`       | Price move from POC to take profit              | 5%           |
| `max_cycles`              | Maximum concurrent cycles per pair (N)          | 10           |
| `min_usdt_reserve`        | Minimum USDT to keep (never trade below this)   | Configurable |
| `min_btc_reserve`         | Minimum BTC to keep (never trade below this)    | Configurable |
| `pairs`                   | Trading pairs to run strategy on                | ["BTCUSDT"]  |

---

## Core Concept

For a trading pair (e.g., BTCUSDT):

1. Hold **50% USDT + 50% BTC** initially
2. Calculate **Point of Control (POC)** using volume profile
3. Open a **cycle** with two virtual positions at POC:
   - **Buy-side**: virtual long (profits in USDT)
   - **Sell-side**: virtual short (profits in BTC)
4. When price moves away, **one side takes profit** (real trade)
5. When price returns to POC, **other side (losing side) closes at breakeven** (real trade) - breakeven is default exit, could be +/-a%
6. Net result: one inventory grows, the other stays flat

### Virtual vs Real Trades

- **Cycle open**: Virtual trades only (accounting entries, no fees)
- **Profit taking**: Real trade executed
- **Losing side close**: Real trade executed
- **Stuck cycle close**: Real trade executed (manual)

---

## POC Calculation

Point of Control (POC) is determined using **volume profile analysis**.

- Lookback period: configurable (default: 3 days)
- POC = price level with highest traded volume in the lookback period
- Each cycle calculates its own POC at the time of creation
- POC represents the "fair value" price that price tends to revisit

---

## Cycle Lifecycle

### Step 1: Open Cycle (Virtual)

- Calculate POC from volume profile
- Create two virtual positions at POC:
  - Buy-side: virtual long
  - Sell-side: virtual short
- **No real trades executed** — internal accounting only
- No fees incurred

### Step 2: Price Moves Away from POC

**If price rises to POC + profit_target_pct:**

- Buy-side: execute real SELL order at target price
- Realize USDT profit (added to USDT inventory)
- Sell-side: shows unrealized loss, remains open

**If price falls to POC - profit_target_pct:**

- Sell-side: execute real BUY order at target price
- Realize BTC profit (added to BTC inventory)
- Buy-side: shows unrealized loss, remains open

### Step 3: Price Returns to POC

- Losing side executes real trade to close at POC (breakeven - default exit)
- No profit or loss on this side if use breakeven

### Step 4: Cycle Complete

- Both sides closed
- Inventories updated with realized profits
- Cycle removed from active list

### Example

```
POC = $100,000 (from volume profile)
profit_target_pct = 5%
Position size = 0.1 BTC

1. Open cycle:
   - Virtual long 0.1 BTC at $100K
   - Virtual short 0.1 BTC at $100K
   - No real trades

2. Price rises to $105K:
   - Execute real SELL: 0.1 BTC at $105K → receive 10,500 USDT
   - Buy-side profit: +500 USDT
   - Sell-side: -5% unrealized (virtual short underwater)

3. Price returns to $100K:
   - Execute real BUY: 0.1 BTC at $100K → spend 10,000 USDT
   - Sell-side closes at breakeven

4. Cycle complete:
   - USDT inventory: +500 USDT
   - BTC inventory: unchanged
```

---

## Buy-Side Logic (USDT-Oriented)

**Goal:** Grow USDT inventory over time

Mechanism:

1. Virtual long opens at POC (no real trade)
2. Price rises to POC + profit_target_pct
3. Execute real SELL at target price
4. USDT inventory grows by the profit amount
5. If price drops first, wait for return to POC to close at configurable profit (breakeven as default)

Profit is realized as **USDT**.

---

## Sell-Side Logic (BTC-Oriented)

**Goal:** Grow BTC inventory over time

Mechanism:

1. Virtual short opens at POC (no real trade)
2. Price falls to POC - profit_target_pct
3. Execute real BUY at target price (acquire BTC cheaper than POC)
4. BTC inventory grows (you bought more BTC with same USDT value)
5. If price rises first, wait for return to POC to close at configured profit (0 for breakeven)

Profit is realized as **additional BTC**, not USDT.

**Long-term:** As BTC appreciates, BTC inventory gains convert to USDT value.

### Sell-Side Profit Example

```
POC = $100,000
profit_target_pct = 5%
Notional = 10,000 USDT

Price falls to $95,000:
- Execute real BUY: spend 10,000 USDT → receive 0.1053 BTC
- At POC, 10,000 USDT would have bought 0.1 BTC
- BTC profit: +0.0053 BTC

Price returns to $100,000:
- Virtual long closes at breakeven (no trade needed, was virtual)
- Or if real: SELL 0.1 BTC at $100K → receive 10,000 USDT (breakeven)
```

---

## Position Sizing

Trade size is determined by **available inventory** and **max cycles (N)**.

### Formula

```
Trade size = Available inventory / (N - open_cycles + 1)
```

Where:

- `N` = max_cycles (e.g., 10)
- `open_cycles` = number of currently open cycles
- `Available inventory` = total inventory - inventory used by open cycles

### Initial Split

At start, inventory is conceptually split into N equal slices.

### Example (N = 10, starting with 1 BTC)

```
Cycle 1: 1.0 BTC available / 10 = 0.10 BTC per side
Cycle 2: 0.9 BTC available / 9  = 0.10 BTC per side
Cycle 3: 0.8 BTC available / 8  = 0.10 BTC per side
...
```

### Inventory Growth Effect

As profits accumulate, inventory grows, and trade sizes grow proportionally:

```
After profits: 1.1 BTC inventory
Cycle 1: 1.1 BTC / 10 = 0.11 BTC per side
```

### Prohibited

- Martingale (doubling down on losses)
- Unlimited position sizing

---

## Inventory Accounting

Inventory is tracked **separately per asset**, independent of account balance.

| Asset          | Tracks                     | Grows From        |
| -------------- | -------------------------- | ----------------- |
| USDT Inventory | Available USDT for trading | Buy-side profits  |
| BTC Inventory  | Available BTC for trading  | Sell-side profits |

### Why Separate Tracking?

- Account balance fluctuates with BTC price
- Inventory reflects actual assets gained/lost from trading
- Allows accurate position sizing based on available capital
- Each side compounds independently

### Example

```
Start:
- USDT inventory: 10,000 USDT
- BTC inventory: 0.1 BTC

After 10 completed cycles:
- USDT inventory: 10,500 USDT (+5%)
- BTC inventory: 0.105 BTC (+5%)

Both inventories grew from their respective winning sides.
```

---

## Inventory Caps (Critical Risk Control)

Hard limits protect the account:

- `min_usdt_reserve`: Never trade below this USDT amount
- `min_btc_reserve`: Never trade below this BTC amount
- `max_cycles`: Maximum concurrent open cycles

If caps are hit:

- New cycles are blocked
- Existing cycles continue to completion
- No forced liquidation

This guarantees **bounded risk**.

---

## Stuck Cycle Handling

If price moves away from POC and never returns:

1. Winning side already closed with profit
2. Losing side remains open indefinitely
3. Manual intervention required to close

### Closing a Stuck Cycle

- Review open cycles periodically
- Decision to close is manual (update database directly)
- Execute real trade at current market price
- Accept realized loss as "cost of doing business"
- Inventory updated accordingly

### Expected Outcome

- Most cycles complete naturally (price oscillates around POC)
- Occasional stuck cycles are expected in strong trends
- Profits from completed cycles should exceed losses from stuck cycles over time

---

## Cycle Creation Rules

A new cycle is created when:

1. Price moves `cycle_spacing_pct` away from the last cycle's POC
2. Maximum cycles (`max_cycles`) not reached
3. Inventory caps not hit

### Example

```
cycle_spacing_pct = 5%
Cycle 1 POC = $100,000

Price rises to $105,000 (+5%):
- Open Cycle 2 with new POC (calculated from current volume profile)

Price rises to $110,250 (+5% from Cycle 2 POC):
- Open Cycle 3 with new POC
```

### Multiple Concurrent Cycles

- Each cycle is independent
- Each cycle has its own POC
- Cycles share the global inventory pool
- Inventory caps apply globally across all cycles

---

## Trend Filter (Optional)

A trend filter (e.g., Supertrend, EMA slope) may be used to:

- Allow **cycle creation only in trend direction**
- Existing cycles are **never force-closed**

Example:

- Uptrend detected → no new cycles (avoid selling into strength)
- Downtrend detected → no new cycles (avoid buying into weakness)

This is optional and disabled by default.

---

## Multi-Pair Extension

The strategy supports multiple trading pairs:

- BTCUSDT (default)
- ETHUSDT
- BNBUSDT
- Others as configured

Each pair:

- Has independent cycles
- Has independent inventory tracking
- Has independent POC calculations
- Shares global account exposure limits

### Configuration

```
pairs: ["BTCUSDT"]  # Default: BTC only
```

Add more pairs as needed. Each pair requires its own inventory allocation.

---

## Risk Assessment

### What Can Go Wrong

| Risk                      | Impact                                | Mitigation                        |
| ------------------------- | ------------------------------------- | --------------------------------- |
| Long unidirectional trend | Cycles stuck, capital locked          | Manual close, accept loss         |
| Low volatility            | Fewer completed cycles, lower returns | Strategy still works, just slower |
| Exchange issues           | Trades not executed                   | Use reliable exchange, monitor    |
| POC calculation error     | Poor entry points                     | Validate volume profile data      |

### What Cannot Happen (By Design)

- Liquidation (no leverage)
- Infinite drawdown (inventory caps)
- Runaway position sizing (max cycles limit)
- Account blow-up (bounded risk)

---

## Target Performance

Performance depends on **volatility**, not direction.

| Market Condition            | Expected Monthly Return                  |
| --------------------------- | ---------------------------------------- |
| High volatility, ranging    | 2-4%                                     |
| Medium volatility           | 1-2%                                     |
| Low volatility              | 0.5-1%                                   |
| Strong trend (cycles stuck) | Variable (depends on stuck cycle losses) |

### Realistic Annual Range

- Conservative: 10-15%
- Moderate: 15-25%
- Optimistic (high volatility): 25-40%

**Note:** These are estimates. Actual performance requires backtesting.

---

## Summary

DICS is a **cycle-based, dual-inventory strategy** designed to:

- Harvest volatility through price oscillations around POC
- Grow both USDT and BTC inventories over time
- Survive all market regimes without blow-up risk
- Compound gains into larger position sizes

**Core principle:** Open virtual trades at POC, take real profits when price moves, close at configured profit (breakeven as default) when price returns. Net result is inventory growth on the winning side +/- configured profit on losing side.

It is suitable for **long-running, systematic deployment**, not short-term speculation.
