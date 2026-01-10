"""Configuration loader."""

from decimal import Decimal
from pathlib import Path

import yaml

from dics.config.models import BacktestConfig, Config, PairConfig


def load_config(path: str | Path) -> Config:
    """Load configuration from a YAML file."""
    path = Path(path)

    with open(path) as f:
        raw = yaml.safe_load(f)

    # Parse pairs
    pairs_raw = raw.pop("pairs", {})
    pairs: dict[str, PairConfig] = {}

    for pair_symbol, settings in pairs_raw.items():
        # Convert string numbers to Decimal
        decimal_fields = [
            "profit_target_pct",
            "min_cycle_spacing_pct",
            "close_target_pct",
            "averaging_threshold_pct",
            "initial_base",
            "initial_quote",
        ]

        for field in decimal_fields:
            if field in settings:
                settings[field] = Decimal(str(settings[field]))

        pairs[pair_symbol] = PairConfig(pair=pair_symbol, **settings)

    # Parse backtest config if present
    backtest_raw = raw.pop("backtest", {})
    if "data_dir" in backtest_raw:
        backtest_raw["data_dir"] = Path(backtest_raw["data_dir"])
    if "fee_rate" in backtest_raw:
        backtest_raw["fee_rate"] = Decimal(str(backtest_raw["fee_rate"]))
    backtest = BacktestConfig(**backtest_raw) if backtest_raw else BacktestConfig()

    return Config(pairs=pairs, backtest=backtest, **raw)
