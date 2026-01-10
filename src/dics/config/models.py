"""Configuration dataclasses."""

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path


@dataclass
class PairConfig:
    """Per-pair strategy parameters."""

    pair: str

    # Initial inventory (equal value split recommended)
    initial_base: Decimal = Decimal("0")  # e.g., 1.0 BTC
    initial_quote: Decimal = Decimal("0")  # e.g., 100000 USDT

    # Profit taking
    profit_target_pct: Decimal = Decimal("5.0")  # Take profit at ±5%

    # Cycle spacing
    min_cycle_spacing_pct: Decimal = Decimal("2.0")  # Min distance between cycle POCs

    # Losing side
    close_target_pct: Decimal = Decimal("0.0")  # 0 = breakeven, -1 = accept 1% loss
    max_cycle_age_days: int = 30  # Auto-close after N days

    # Averaging
    averaging_enabled: bool = False
    averaging_threshold_pct: Decimal = Decimal("3.0")  # Average when X% underwater
    max_averages: int = 2


@dataclass
class BacktestConfig:
    """Backtest-specific configuration."""

    data_dir: Path = field(default_factory=lambda: Path("data/historical"))
    start_date: str | None = None
    end_date: str | None = None
    fee_rate: Decimal = Decimal("0.001")  # 0.1% fee


@dataclass
class Config:
    """Global configuration with embedded pair configs."""

    # Per-pair settings (keyed by pair symbol)
    pairs: dict[str, PairConfig]

    # Risk settings
    max_open_cycles_per_pair: int = 10  # Position size = available_assets / max_open_cycles
    max_total_open_cycles: int = 20

    # Timing
    poc_lookback_days: int = 3
    price_update_interval_ms: int = 1000

    # Logging
    log_level: str = "INFO"

    # Environment
    dry_run: bool = False  # If True, no real trades executed

    # Backtest settings
    backtest: BacktestConfig = field(default_factory=BacktestConfig)

    def get_pair(self, pair: str) -> PairConfig:
        """Get configuration for a specific pair."""
        if pair not in self.pairs:
            raise KeyError(f"No configuration found for pair: {pair}")
        return self.pairs[pair]

    @property
    def pair_symbols(self) -> list[str]:
        """List of all configured pair symbols."""
        return list(self.pairs.keys())
