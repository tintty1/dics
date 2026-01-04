"""PostgreSQL repository implementations using SQLAlchemy"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Numeric,
    String,
    create_engine,
)
from sqlalchemy.orm import Session, declarative_base, relationship, sessionmaker

from dics.domain.entities import Cycle, Inventory, Position, Trade
from dics.domain.value_objects import (
    CycleStatus,
    PositionSide,
    PositionStatus,
    TradeSide,
)
from dics.ports.repository import (
    CycleRepository,
    InventoryRepository,
    PositionRepository,
    TradeRepository,
)

Base = declarative_base()


# SQLAlchemy Models


class TradeModel(Base):
    __tablename__ = "trades"

    id = Column(String, primary_key=True)
    position_id = Column(String, ForeignKey("positions.id"), nullable=False)
    pair = Column(String, nullable=False)
    side = Column(Enum(TradeSide), nullable=False)
    price = Column(Numeric(precision=20, scale=8), nullable=False)
    quantity = Column(Numeric(precision=20, scale=8), nullable=False)
    fee = Column(Numeric(precision=20, scale=8), nullable=False)
    fee_asset = Column(String, nullable=False)
    executed_at = Column(DateTime, nullable=False)
    exchange_order_id = Column(String, nullable=True)


class PositionModel(Base):
    __tablename__ = "positions"

    id = Column(String, primary_key=True)
    cycle_id = Column(String, ForeignKey("cycles.id"), nullable=False)
    side = Column(Enum(PositionSide), nullable=False)
    entry_price = Column(Numeric(precision=20, scale=8), nullable=False)
    quantity = Column(Numeric(precision=20, scale=8), nullable=False)
    status = Column(Enum(PositionStatus), nullable=False, default=PositionStatus.VIRTUAL)
    profit_quote = Column(Numeric(precision=20, scale=8), nullable=True)
    profit_base = Column(Numeric(precision=20, scale=8), nullable=True)

    trades = relationship("TradeModel", backref="position", lazy="joined")


class CycleModel(Base):
    __tablename__ = "cycles"

    id = Column(String, primary_key=True)
    pair = Column(String, nullable=False, index=True)
    poc = Column(Numeric(precision=20, scale=8), nullable=False)
    created_at = Column(DateTime, nullable=False)
    status = Column(Enum(CycleStatus), nullable=False, default=CycleStatus.OPEN)
    completed_at = Column(DateTime, nullable=True)

    positions = relationship("PositionModel", backref="cycle", lazy="joined")


class InventoryModel(Base):
    __tablename__ = "inventories"

    id = Column(String, primary_key=True)
    pair = Column(String, nullable=False, unique=True, index=True)
    base_asset = Column(String, nullable=False)
    quote_asset = Column(String, nullable=False)
    base_total = Column(Numeric(precision=20, scale=8), nullable=False)
    quote_total = Column(Numeric(precision=20, scale=8), nullable=False)
    base_available = Column(Numeric(precision=20, scale=8), nullable=False)
    quote_available = Column(Numeric(precision=20, scale=8), nullable=False)
    base_reserve = Column(Numeric(precision=20, scale=8), nullable=False, default=0)
    quote_reserve = Column(Numeric(precision=20, scale=8), nullable=False, default=0)
    updated_at = Column(DateTime, nullable=False)


# Entity Mappers


def _trade_to_entity(model: TradeModel) -> Trade:
    return Trade(
        id=model.id,
        position_id=model.position_id,
        pair=model.pair,
        side=model.side,
        price=Decimal(str(model.price)),
        quantity=Decimal(str(model.quantity)),
        fee=Decimal(str(model.fee)),
        fee_asset=model.fee_asset,
        executed_at=model.executed_at,
        exchange_order_id=model.exchange_order_id,
    )


def _trade_to_model(entity: Trade) -> TradeModel:
    return TradeModel(
        id=entity.id,
        position_id=entity.position_id,
        pair=entity.pair,
        side=entity.side,
        price=entity.price,
        quantity=entity.quantity,
        fee=entity.fee,
        fee_asset=entity.fee_asset,
        executed_at=entity.executed_at,
        exchange_order_id=entity.exchange_order_id,
    )


def _position_to_entity(model: PositionModel, trades: list[TradeModel]) -> Position:
    return Position(
        id=model.id,
        cycle_id=model.cycle_id,
        side=model.side,
        entry_price=Decimal(str(model.entry_price)),
        quantity=Decimal(str(model.quantity)),
        status=model.status,
        trades=[_trade_to_entity(t) for t in trades],
        profit_quote=Decimal(str(model.profit_quote)) if model.profit_quote else None,
        profit_base=Decimal(str(model.profit_base)) if model.profit_base else None,
    )


def _cycle_to_entity(model: CycleModel) -> Cycle:
    buy_side = None
    sell_side = None

    for pos_model in model.positions:
        position = _position_to_entity(pos_model, pos_model.trades)
        if position.side == PositionSide.BUY:
            buy_side = position
        else:
            sell_side = position

    return Cycle(
        id=model.id,
        pair=model.pair,
        poc=Decimal(str(model.poc)),
        created_at=model.created_at,
        status=model.status,
        buy_side=buy_side,
        sell_side=sell_side,
        completed_at=model.completed_at,
    )


def _inventory_to_entity(model: InventoryModel) -> Inventory:
    return Inventory(
        id=model.id,
        pair=model.pair,
        base_asset=model.base_asset,
        quote_asset=model.quote_asset,
        base_total=Decimal(str(model.base_total)),
        quote_total=Decimal(str(model.quote_total)),
        base_available=Decimal(str(model.base_available)),
        quote_available=Decimal(str(model.quote_available)),
        base_reserve=Decimal(str(model.base_reserve)),
        quote_reserve=Decimal(str(model.quote_reserve)),
        updated_at=model.updated_at,
    )


# Repository Implementations


class PostgresCycleRepository(CycleRepository):
    """PostgreSQL implementation of CycleRepository"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, cycle: Cycle) -> None:
        model = CycleModel(
            id=cycle.id,
            pair=cycle.pair,
            poc=cycle.poc,
            created_at=cycle.created_at,
            status=cycle.status,
            completed_at=cycle.completed_at,
        )
        self._session.add(model)
        self._session.commit()

    def get(self, cycle_id: str) -> Cycle | None:
        model = self._session.query(CycleModel).filter_by(id=cycle_id).first()
        if model is None:
            return None
        return _cycle_to_entity(model)

    def get_open_by_pair(self, pair: str) -> list[Cycle]:
        models = (
            self._session.query(CycleModel)
            .filter_by(pair=pair, status=CycleStatus.OPEN)
            .order_by(CycleModel.created_at)
            .all()
        )
        return [_cycle_to_entity(m) for m in models]

    def get_last_by_pair(self, pair: str) -> Cycle | None:
        model = (
            self._session.query(CycleModel)
            .filter_by(pair=pair)
            .order_by(CycleModel.created_at.desc())
            .first()
        )
        if model is None:
            return None
        return _cycle_to_entity(model)

    def update(self, cycle: Cycle) -> None:
        model = self._session.query(CycleModel).filter_by(id=cycle.id).first()
        if model:
            model.status = cycle.status
            model.completed_at = cycle.completed_at
            self._session.commit()


class PostgresPositionRepository(PositionRepository):
    """PostgreSQL implementation of PositionRepository"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, position: Position) -> None:
        model = PositionModel(
            id=position.id,
            cycle_id=position.cycle_id,
            side=position.side,
            entry_price=position.entry_price,
            quantity=position.quantity,
            status=position.status,
            profit_quote=position.profit_quote,
            profit_base=position.profit_base,
        )
        self._session.add(model)
        self._session.commit()

    def get(self, position_id: str) -> Position | None:
        model = self._session.query(PositionModel).filter_by(id=position_id).first()
        if model is None:
            return None
        return _position_to_entity(model, model.trades)

    def get_by_cycle(self, cycle_id: str) -> list[Position]:
        models = self._session.query(PositionModel).filter_by(cycle_id=cycle_id).all()
        return [_position_to_entity(m, m.trades) for m in models]

    def get_by_status(self, pair: str, status: PositionStatus) -> list[Position]:
        models = (
            self._session.query(PositionModel)
            .join(CycleModel)
            .filter(CycleModel.pair == pair, PositionModel.status == status)
            .all()
        )
        return [_position_to_entity(m, m.trades) for m in models]

    def get_virtual_by_pair(self, pair: str) -> list[Position]:
        return self.get_by_status(pair, PositionStatus.VIRTUAL)

    def get_awaiting_breakeven_by_pair(self, pair: str) -> list[Position]:
        return self.get_by_status(pair, PositionStatus.PROFIT_TAKEN)

    def update(self, position: Position) -> None:
        model = self._session.query(PositionModel).filter_by(id=position.id).first()
        if model:
            model.status = position.status
            model.profit_quote = position.profit_quote
            model.profit_base = position.profit_base
            self._session.commit()


class PostgresTradeRepository(TradeRepository):
    """PostgreSQL implementation of TradeRepository"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, trade: Trade) -> None:
        model = _trade_to_model(trade)
        self._session.add(model)
        self._session.commit()

    def get(self, trade_id: str) -> Trade | None:
        model = self._session.query(TradeModel).filter_by(id=trade_id).first()
        if model is None:
            return None
        return _trade_to_entity(model)

    def get_by_position(self, position_id: str) -> list[Trade]:
        models = self._session.query(TradeModel).filter_by(position_id=position_id).all()
        return [_trade_to_entity(m) for m in models]


class PostgresInventoryRepository(InventoryRepository):
    """PostgreSQL implementation of InventoryRepository"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, inventory: Inventory) -> None:
        model = InventoryModel(
            id=inventory.id,
            pair=inventory.pair,
            base_asset=inventory.base_asset,
            quote_asset=inventory.quote_asset,
            base_total=inventory.base_total,
            quote_total=inventory.quote_total,
            base_available=inventory.base_available,
            quote_available=inventory.quote_available,
            base_reserve=inventory.base_reserve,
            quote_reserve=inventory.quote_reserve,
            updated_at=inventory.updated_at,
        )
        self._session.add(model)
        self._session.commit()

    def get(self, pair: str) -> Inventory | None:
        model = self._session.query(InventoryModel).filter_by(pair=pair).first()
        if model is None:
            return None
        return _inventory_to_entity(model)

    def update(self, inventory: Inventory) -> None:
        model = self._session.query(InventoryModel).filter_by(pair=inventory.pair).first()
        if model:
            model.base_total = inventory.base_total
            model.quote_total = inventory.quote_total
            model.base_available = inventory.base_available
            model.quote_available = inventory.quote_available
            model.base_reserve = inventory.base_reserve
            model.quote_reserve = inventory.quote_reserve
            model.updated_at = inventory.updated_at
            self._session.commit()


def create_session(database_url: str) -> Session:
    """Create a new database session"""
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    return SessionLocal()
