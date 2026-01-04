"""Unit tests for POCCalculator"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest

from dics.config import StrategyConfig
from dics.core.poc_calculator import POCCalculator
from tests.conftest import make_trades


@pytest.fixture
def data_feed():
    return Mock()


@pytest.fixture
def clock():
    mock = Mock()
    mock.now.return_value = datetime.now(UTC)
    return mock


@pytest.fixture
def config():
    return StrategyConfig(volume_profile_lookback_days=3)


@pytest.fixture
def calculator(data_feed, clock, config):
    return POCCalculator(data_feed, clock, config)


class TestPOCCalculation:
    def test_poc_is_price_with_highest_volume(self, calculator, data_feed, clock):
        # More trades at 100000 than other prices
        trades = make_trades([
            Decimal("99000"),
            Decimal("100000"), Decimal("100000"), Decimal("100000"),
            Decimal("101000"),
        ])
        data_feed.get_trades.return_value = trades

        poc = calculator.calculate("BTCUSDT")

        # POC should be near 100000 (highest volume bin)
        assert poc.price > Decimal("99500")
        assert poc.price < Decimal("100500")

    def test_fallback_to_current_price_when_no_trades(self, calculator, data_feed):
        data_feed.get_trades.return_value = []
        data_feed.get_current_price.return_value = Decimal("95000")

        poc = calculator.calculate("BTCUSDT")

        assert poc.price == Decimal("95000")
        assert poc.volume == Decimal("0")

    def test_single_price_returns_that_price(self, calculator, data_feed):
        trades = make_trades([Decimal("100000"), Decimal("100000")])
        data_feed.get_trades.return_value = trades

        poc = calculator.calculate("BTCUSDT")

        assert poc.price == Decimal("100000")


class TestVolumeProfile:
    def test_build_volume_profile_groups_by_bins(self, calculator):
        trades = make_trades([
            Decimal("100"), Decimal("100"),  # 2 trades at 100
            Decimal("200"),  # 1 trade at 200
        ])

        profile = calculator._build_volume_profile(trades, num_bins=10)

        # Should have entries, with more volume at lower prices
        assert len(profile) > 0
        total_volume = sum(profile.values())
        assert total_volume == Decimal("3")

    def test_find_poc_returns_max_volume_price(self, calculator):
        profile = {
            Decimal("100"): Decimal("5"),
            Decimal("200"): Decimal("10"),  # Highest
            Decimal("300"): Decimal("3"),
        }

        price, volume = calculator._find_poc(profile)

        assert price == Decimal("200")
        assert volume == Decimal("10")
