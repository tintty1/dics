"""Configuration module using Pydantic Settings"""

from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class PairInventoryConfig(BaseModel):
    """Inventory configuration for a single pair"""

    initial_base: Decimal = Field(description="Initial base asset amount (e.g., BTC)")
    initial_quote: Decimal = Field(description="Initial quote asset amount (e.g., USDT)")
    min_base_reserve: Decimal = Field(
        default=Decimal("0"),
        description="Minimum base asset to keep (never trade below)",
    )
    min_quote_reserve: Decimal = Field(
        default=Decimal("0"),
        description="Minimum quote asset to keep (never trade below)",
    )


class StrategyConfig(BaseModel):
    """Strategy parameters"""

    pairs: list[str] = Field(default=["BTCUSDT"], description="Trading pairs")
    volume_profile_lookback_days: int = Field(
        default=3,
        description="Days of data for POC calculation",
    )
    cycle_spacing_pct: Decimal = Field(
        default=Decimal("5.0"),
        description="Price move from last cycle to trigger new cycle",
    )
    profit_target_pct: Decimal = Field(
        default=Decimal("5.0"),
        description="Price move from entry to take profit (winning side)",
    )
    lose_side_target_pct: Decimal = Field(
        default=Decimal("0.0"),
        description="Target % for losing side: 0=breakeven, 1=1% profit, -1=accept 1% loss",
    )
    lose_side_tolerance_pct: Decimal = Field(
        default=Decimal("0.1"),
        description="Price tolerance for matching target (0.1%)",
    )
    lose_side_auto_close_days: int | None = Field(
        default=None,
        description="Auto-close losing side after N days (None = disabled)",
    )
    max_cycles: int = Field(
        default=10,
        description="Maximum concurrent cycles per pair",
    )


class ExchangeConfig(BaseModel):
    """Exchange connection settings"""

    name: str = Field(default="binance", description="Exchange name")
    api_key: str = Field(default="", description="API key")
    api_secret: str = Field(default="", description="API secret")
    testnet: bool = Field(default=True, description="Use testnet")


class DatabaseConfig(BaseModel):
    """Database connection settings"""

    url: str = Field(
        default="postgresql://localhost:5432/dics",
        description="Database connection URL",
    )


class BacktestConfig(BaseModel):
    """Backtest settings"""

    data_dir: Path = Field(
        default=Path("./data/historical"),
        description="Directory for historical data files",
    )


class Settings(BaseSettings):
    """Main application settings"""

    model_config = SettingsConfigDict(
        env_prefix="DICS_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    strategy: StrategyConfig = Field(default_factory=StrategyConfig)
    inventory: dict[str, PairInventoryConfig] = Field(default_factory=dict)
    exchange: ExchangeConfig = Field(default_factory=ExchangeConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)

    @classmethod
    def from_yaml(cls, path: Path) -> "Settings":
        """Load settings from YAML file"""
        import yaml

        with open(path) as f:
            data = yaml.safe_load(f)
        return cls.model_validate(data)


def get_settings(config_path: Path | None = None) -> Settings:
    """Get settings from config file or environment"""
    if config_path and config_path.exists():
        return Settings.from_yaml(config_path)
    return Settings()
