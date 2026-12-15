"""Data models, enums, exceptions, and exact-Decimal utilities for orderbook_sim."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

ZERO = Decimal("0")
BPS_FACTOR = Decimal("10000")


class OrderBookError(Exception):
    """Base exception for order book engine errors."""


class OrderValidationError(OrderBookError):
    """Raised when an order event fails schema or numerical validation."""


class TapeParseError(OrderBookError):
    """Raised when a JSONL or CSV event tape contains malformed data."""

    def __init__(self, message: str, line_number: int | None = None) -> None:
        self.line_number = line_number
        prefix = f"Line {line_number}: " if line_number is not None else ""
        super().__init__(f"{prefix}{message}")


class Side(str, Enum):
    """Order book side."""

    BUY = "buy"
    SELL = "sell"

    @classmethod
    def parse(cls, raw: str) -> Side:
        normalized = raw.strip().lower()
        if normalized in {"buy", "bid", "b"}:
            return cls.BUY
        if normalized in {"sell", "ask", "offer", "s", "a"}:
            return cls.SELL
        raise OrderValidationError(f"Invalid side: {raw!r} (expected buy/sell)")

    @property
    def opposite(self) -> Side:
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(str, Enum):
    """Supported order and event types."""

    LIMIT = "limit"
    MARKET = "market"
    IOC = "ioc"
    FOK = "fok"
    CANCEL = "cancel"

    @classmethod
    def parse(cls, raw: str) -> OrderType:
        normalized = raw.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            valid = ", ".join(item.value for item in cls)
            raise OrderValidationError(
                f"Invalid event_type: {raw!r} (expected one of: {valid})"
            ) from exc


class OrderStatus(str, Enum):
    """Execution outcome of a processed event."""

    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    PARTIALLY_FILLED_CANCELLED = "partially_filled_cancelled"
    CANCELLED = "cancelled"
    KILLED = "killed"
    REJECTED = "rejected"


def parse_decimal(value: Any, field_name: str, *, allow_zero: bool = False) -> Decimal:
    """Parse a finite Decimal from string, int, or Decimal without binary float drift."""
    if isinstance(value, bool):
        raise OrderValidationError(f"Field {field_name!r} must be a numeric value, not bool")
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, int):
        parsed = Decimal(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise OrderValidationError(f"Field {field_name!r} cannot be empty")
        try:
            parsed = Decimal(stripped)
        except InvalidOperation as exc:
            raise OrderValidationError(f"Invalid decimal for {field_name!r}: {value!r}") from exc
    elif isinstance(value, float):
        # Convert via str() so JSON float inputs still work cleanly while rejecting NaN/Inf.
        try:
            parsed = Decimal(str(value))
        except InvalidOperation as exc:
            raise OrderValidationError(f"Invalid decimal for {field_name!r}: {value!r}") from exc
    else:
        raise OrderValidationError(
            f"Field {field_name!r} has unsupported type {type(value).__name__}"
        )

    if not parsed.is_finite():
        raise OrderValidationError(f"Field {field_name!r} must be finite, got {value!r}")
    if allow_zero:
        if parsed < ZERO:
            raise OrderValidationError(f"Field {field_name!r} must be >= 0, got {parsed}")
    elif parsed <= ZERO:
        raise OrderValidationError(f"Field {field_name!r} must be > 0, got {parsed}")
    return parsed


def format_decimal(value: Decimal | None, places: int | None = None) -> str:
    """Format a Decimal cleanly without scientific notation."""
    if value is None:
        return "-"
    if places is not None:
        quant = Decimal("1") if places == 0 else Decimal(f"1e-{places}")
        return format(value.quantize(quant), "f")
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


@dataclass(frozen=True, slots=True)
class OrderEvent:
    """Immutable normalized event fed into the order book."""

    event_type: OrderType
    order_id: str
    timestamp: str = ""
    side: Side | None = None
    price: Decimal | None = None
    qty: Decimal | None = None
    symbol: str = "DEFAULT"

    def __post_init__(self) -> None:
        if not self.order_id or not self.order_id.strip():
            raise OrderValidationError("Field 'order_id' is required and cannot be empty")
        if self.event_type is OrderType.CANCEL:
            return
        if self.side is None:
            raise OrderValidationError(
                f"Field 'side' is required for {self.event_type.value!r} orders"
            )
        if self.qty is None or not self.qty.is_finite() or self.qty <= ZERO:
            raise OrderValidationError(
                f"Field 'qty' must be > 0 for {self.event_type.value!r} orders"
            )
        if self.event_type is OrderType.LIMIT:
            if self.price is None or not self.price.is_finite() or self.price <= ZERO:
                raise OrderValidationError("Field 'price' must be > 0 for 'limit' orders")
        elif self.event_type is OrderType.MARKET:
            if self.price is not None:
                raise OrderValidationError("Field 'price' must not be set for 'market' orders")
        elif self.price is not None and (not self.price.is_finite() or self.price <= ZERO):
            raise OrderValidationError(
                f"Field 'price' must be > 0 when provided for {self.event_type.value!r} orders"
            )


@dataclass(slots=True)
class RestingOrder:
    """Mutable resting limit order sitting in a price-level FIFO queue."""

    order_id: str
    side: Side
    price: Decimal
    original_qty: Decimal
    remaining_qty: Decimal
    timestamp: str
    sequence: int
    symbol: str


@dataclass(frozen=True, slots=True)
class Trade:
    """Single deterministic execution fill between a taker and a resting maker."""

    trade_id: int
    timestamp: str
    symbol: str
    price: Decimal
    qty: Decimal
    notional: Decimal
    aggressor_side: Side
    taker_order_id: str
    maker_order_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "timestamp": self.timestamp,
            "symbol": self.symbol,
            "price": format_decimal(self.price),
            "qty": format_decimal(self.qty),
            "notional": format_decimal(self.notional),
            "aggressor_side": self.aggressor_side.value,
            "taker_order_id": self.taker_order_id,
            "maker_order_id": self.maker_order_id,
        }


@dataclass(frozen=True, slots=True)
class ExecutionReport:
    """Result of processing a single order or cancel event."""

    sequence: int
    timestamp: str
    symbol: str
    order_id: str
    event_type: OrderType
    status: OrderStatus
    side: Side | None
    price: Decimal | None
    requested_qty: Decimal
    filled_qty: Decimal
    remaining_qty: Decimal
    cancelled_qty: Decimal
    avg_fill_price: Decimal | None
    trades: tuple[Trade, ...] = ()
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "symbol": self.symbol,
            "order_id": self.order_id,
            "event_type": self.event_type.value,
            "status": self.status.value,
            "side": self.side.value if self.side else None,
            "price": format_decimal(self.price) if self.price is not None else None,
            "requested_qty": format_decimal(self.requested_qty),
            "filled_qty": format_decimal(self.filled_qty),
            "remaining_qty": format_decimal(self.remaining_qty),
            "cancelled_qty": format_decimal(self.cancelled_qty),
            "avg_fill_price": (
                format_decimal(self.avg_fill_price) if self.avg_fill_price is not None else None
            ),
            "trade_count": len(self.trades),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class PriceLevel:
    """Aggregated L2 depth level at a single exact price."""

    price: Decimal
    qty: Decimal
    order_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "price": format_decimal(self.price),
            "qty": format_decimal(self.qty),
            "order_count": self.order_count,
        }


@dataclass(frozen=True, slots=True)
class L2Snapshot:
    """Point-in-time aggregated L2 order book snapshot."""

    symbol: str
    sequence: int
    timestamp: str
    bids: tuple[PriceLevel, ...]
    asks: tuple[PriceLevel, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "bids": [lvl.to_dict() for lvl in self.bids],
            "asks": [lvl.to_dict() for lvl in self.asks],
        }


@dataclass(frozen=True, slots=True)
class BookMetrics:
    """Top-of-book and multi-level order book microstructure metrics."""

    symbol: str
    best_bid: Decimal | None
    best_ask: Decimal | None
    best_bid_qty: Decimal | None
    best_ask_qty: Decimal | None
    spread: Decimal | None
    spread_bps: Decimal | None
    mid_price: Decimal | None
    microprice: Decimal | None
    imbalance_levels: int
    bid_depth_qty: Decimal
    ask_depth_qty: Decimal
    imbalance: Decimal | None
    bid_levels: int
    ask_levels: int
    open_orders: int

    def to_dict(self) -> dict[str, Any]:
        def _opt(val: Decimal | None, places: int | None = None) -> str | None:
            return format_decimal(val, places=places) if val is not None else None

        return {
            "symbol": self.symbol,
            "best_bid": _opt(self.best_bid),
            "best_ask": _opt(self.best_ask),
            "best_bid_qty": _opt(self.best_bid_qty),
            "best_ask_qty": _opt(self.best_ask_qty),
            "spread": _opt(self.spread),
            "spread_bps": _opt(self.spread_bps, places=4),
            "mid_price": _opt(self.mid_price),
            "microprice": _opt(self.microprice),
            "imbalance_levels": self.imbalance_levels,
            "bid_depth_qty": format_decimal(self.bid_depth_qty),
            "ask_depth_qty": format_decimal(self.ask_depth_qty),
            "imbalance": _opt(self.imbalance, places=6),
            "bid_levels": self.bid_levels,
            "ask_levels": self.ask_levels,
            "open_orders": self.open_orders,
        }


@dataclass(frozen=True, slots=True)
class TradeSummary:
    """Aggregate execution statistics computed over a trade tape."""

    trade_count: int
    total_volume: Decimal
    total_notional: Decimal
    vwap: Decimal | None
    high_price: Decimal | None
    low_price: Decimal | None
    last_price: Decimal | None

    def to_dict(self) -> dict[str, Any]:
        def _opt(val: Decimal | None) -> str | None:
            return format_decimal(val) if val is not None else None

        return {
            "trade_count": self.trade_count,
            "total_volume": format_decimal(self.total_volume),
            "total_notional": format_decimal(self.total_notional),
            "vwap": _opt(self.vwap),
            "high_price": _opt(self.high_price),
            "low_price": _opt(self.low_price),
            "last_price": _opt(self.last_price),
        }


@dataclass(frozen=True, slots=True)
class ImpactSlice:
    """Single price-level fill slice in a hypothetical market-impact walk."""

    price: Decimal
    qty: Decimal
    notional: Decimal
    cumulative_qty: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "price": format_decimal(self.price),
            "qty": format_decimal(self.qty),
            "notional": format_decimal(self.notional),
            "cumulative_qty": format_decimal(self.cumulative_qty),
        }


@dataclass(frozen=True, slots=True)
class ImpactEstimate:
    """Non-mutating market-impact and slippage estimate for a hypothetical order."""

    symbol: str
    side: Side
    requested_qty: Decimal
    filled_qty: Decimal
    unfilled_qty: Decimal
    fully_filled: bool
    levels_consumed: int
    best_price: Decimal | None
    worst_price: Decimal | None
    mid_price: Decimal | None
    vwap: Decimal | None
    total_notional: Decimal
    slippage_vs_best_bps: Decimal | None
    slippage_vs_mid_bps: Decimal | None
    price_impact_bps: Decimal | None
    fills: tuple[ImpactSlice, ...] = ()

    def to_dict(self, *, include_fills: bool = True) -> dict[str, Any]:
        def _opt(val: Decimal | None, places: int | None = None) -> str | None:
            return format_decimal(val, places=places) if val is not None else None

        data: dict[str, Any] = {
            "symbol": self.symbol,
            "side": self.side.value,
            "requested_qty": format_decimal(self.requested_qty),
            "filled_qty": format_decimal(self.filled_qty),
            "unfilled_qty": format_decimal(self.unfilled_qty),
            "fully_filled": self.fully_filled,
            "levels_consumed": self.levels_consumed,
            "best_price": _opt(self.best_price),
            "worst_price": _opt(self.worst_price),
            "mid_price": _opt(self.mid_price),
            "vwap": _opt(self.vwap),
            "total_notional": format_decimal(self.total_notional),
            "slippage_vs_best_bps": _opt(self.slippage_vs_best_bps, places=4),
            "slippage_vs_mid_bps": _opt(self.slippage_vs_mid_bps, places=4),
            "price_impact_bps": _opt(self.price_impact_bps, places=4),
        }
        if include_fills:
            data["fills"] = [item.to_dict() for item in self.fills]
        return data


@dataclass(slots=True)
class ReplayResult:
    """Complete output of replaying an event stream through an OrderBook."""

    symbol: str
    events_processed: int
    status_counts: dict[str, int] = field(default_factory=dict)
    reports: list[ExecutionReport] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    snapshots: list[L2Snapshot] = field(default_factory=list)
    final_snapshot: L2Snapshot | None = None
    metrics: BookMetrics | None = None
    trade_summary: TradeSummary | None = None
