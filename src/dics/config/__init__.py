"""Configuration module."""

from dics.config.models import Config, PairConfig
from dics.config.loader import load_config

__all__ = ["Config", "PairConfig", "load_config"]
