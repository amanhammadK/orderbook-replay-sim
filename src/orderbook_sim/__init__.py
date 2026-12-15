"""Deterministic exact-Decimal price-time priority limit order book and slippage simulator."""

from __future__ import annotations

__version__ = "0.1.0"

from orderbook_sim.analytics import (
    compute_book_metrics,
    compute_trade_summary,
    simulate_impact,
    simulate_impact_curve,
)
from orderbook_sim.engine import OrderBook, replay_events
from orderbook_sim.models import (
    BookMetrics,
    ExecutionReport,
    ImpactEstimate,
    ImpactSlice,
    L2Snapshot,
    OrderBookError,
    OrderEvent,
    OrderStatus,
    OrderType,
    OrderValidationError,
    PriceLevel,
    RestingOrder,
    Side,
    TapeParseError,
    Trade,
    TradeSummary,
)
from orderbook_sim.tape import load_events, parse_event_record

__all__ = [
    "__version__",
    "BookMetrics",
    "ExecutionReport",
    "ImpactEstimate",
    "ImpactSlice",
    "L2Snapshot",
    "OrderBook",
    "OrderBookError",
    "OrderEvent",
    "OrderStatus",
    "OrderType",
    "OrderValidationError",
    "PriceLevel",
    "RestingOrder",
    "Side",
    "TapeParseError",
    "Trade",
    "TradeSummary",
    "compute_book_metrics",
    "compute_trade_summary",
    "load_events",
    "parse_event_record",
    "replay_events",
    "simulate_impact",
    "simulate_impact_curve",
]
