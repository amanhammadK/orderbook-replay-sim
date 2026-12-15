"""Core matching engine tests for exact-Decimal price-time priority semantics."""

from __future__ import annotations

from decimal import Decimal

import pytest

from orderbook_sim.engine import OrderBook, replay_events
from orderbook_sim.models import (
    OrderEvent,
    OrderStatus,
    OrderType,
    OrderValidationError,
    Side,
)


def _ev(
    event_type: OrderType,
    order_id: str,
    *,
    side: Side | None = None,
    price: str | None = None,
    qty: str | None = None,
    ts: str = "",
    symbol: str = "BTC-USD",
) -> OrderEvent:
    return OrderEvent(
        event_type=event_type,
        order_id=order_id,
        timestamp=ts,
        side=side,
        price=Decimal(price) if price is not None else None,
        qty=Decimal(qty) if qty is not None else None,
        symbol=symbol,
    )


def test_price_time_fifo_priority_and_maker_price_execution() -> None:
    book = OrderBook("BTC-USD")
    book.process_event(_ev(OrderType.LIMIT, "a1", side=Side.SELL, price="100.50", qty="1.0"))
    book.process_event(_ev(OrderType.LIMIT, "a2", side=Side.SELL, price="100.50", qty="2.0"))
    book.process_event(_ev(OrderType.LIMIT, "a3", side=Side.SELL, price="100.00", qty="1.5"))

    # Aggressive buy at 101.00 must sweep 100.00 first, then a1 before a2 at 100.50.
    report = book.process_event(
        _ev(OrderType.LIMIT, "b1", side=Side.BUY, price="101.00", qty="3.0", ts="t1")
    )

    assert report.status is OrderStatus.FILLED
    assert report.filled_qty == Decimal("3.0")
    assert report.remaining_qty == Decimal("0")
    assert [(t.maker_order_id, t.price, t.qty) for t in report.trades] == [
        ("a3", Decimal("100.00"), Decimal("1.5")),
        ("a1", Decimal("100.50"), Decimal("1.0")),
        ("a2", Decimal("100.50"), Decimal("0.5")),
    ]
    assert book.best_ask() == Decimal("100.50")
    assert book.best_ask_qty() == Decimal("1.5")
    assert book.open_order_count == 1


def test_limit_order_partial_fill_rests_remainder_on_book() -> None:
    book = OrderBook("ETH-USD")
    book.process_event(_ev(OrderType.LIMIT, "s1", side=Side.SELL, price="2500.00", qty="2.0"))

    report = book.process_event(
        _ev(OrderType.LIMIT, "b1", side=Side.BUY, price="2505.00", qty="5.0")
    )

    assert report.status is OrderStatus.PARTIALLY_FILLED
    assert report.filled_qty == Decimal("2.0")
    assert report.remaining_qty == Decimal("3.0")
    assert report.trades[0].price == Decimal("2500.00")
    assert book.best_ask() is None
    assert book.best_bid() == Decimal("2505.00")
    assert book.best_bid_qty() == Decimal("3.0")


def test_market_order_sweeps_levels_and_cancels_unfilled_remainder() -> None:
    book = OrderBook("SOL-USD")
    book.process_event(_ev(OrderType.LIMIT, "b1", side=Side.BUY, price="150.00", qty="2.0"))
    book.process_event(_ev(OrderType.LIMIT, "b2", side=Side.BUY, price="149.50", qty="3.0"))

    report = book.process_event(_ev(OrderType.MARKET, "m1", side=Side.SELL, qty="7.0"))

    assert report.status is OrderStatus.PARTIALLY_FILLED_CANCELLED
    assert report.filled_qty == Decimal("5.0")
    assert report.cancelled_qty == Decimal("2.0")
    assert report.remaining_qty == Decimal("0")
    assert report.reason == "book_exhausted"
    assert book.open_order_count == 0
    assert book.best_bid() is None


def test_market_order_on_empty_book_cancels_cleanly() -> None:
    book = OrderBook("SOL-USD")
    report = book.process_event(_ev(OrderType.MARKET, "m1", side=Side.BUY, qty="1.0"))

    assert report.status is OrderStatus.CANCELLED
    assert report.filled_qty == Decimal("0")
    assert report.cancelled_qty == Decimal("1.0")
    assert report.reason == "empty_contra_book"


def test_ioc_order_fills_within_limit_and_never_rests() -> None:
    book = OrderBook("BTC-USD")
    book.process_event(_ev(OrderType.LIMIT, "a1", side=Side.SELL, price="100.00", qty="1.5"))
    book.process_event(_ev(OrderType.LIMIT, "a2", side=Side.SELL, price="102.00", qty="3.0"))

    report = book.process_event(_ev(OrderType.IOC, "i1", side=Side.BUY, price="101.00", qty="4.0"))

    assert report.status is OrderStatus.PARTIALLY_FILLED_CANCELLED
    assert report.filled_qty == Decimal("1.5")
    assert report.cancelled_qty == Decimal("2.5")
    assert report.remaining_qty == Decimal("0")
    assert book.best_bid() is None
    assert book.best_ask() == Decimal("102.00")
    assert book.get_order("i1") is None


def test_fok_order_atomic_kill_does_not_mutate_book() -> None:
    book = OrderBook("BTC-USD")
    book.process_event(_ev(OrderType.LIMIT, "a1", side=Side.SELL, price="100.00", qty="2.0"))
    book.process_event(_ev(OrderType.LIMIT, "a2", side=Side.SELL, price="101.00", qty="2.0"))

    before = book.snapshot(depth=10)
    killed = book.process_event(_ev(OrderType.FOK, "f1", side=Side.BUY, price="101.00", qty="4.5"))

    assert killed.status is OrderStatus.KILLED
    assert killed.filled_qty == Decimal("0")
    assert killed.cancelled_qty == Decimal("4.5")
    assert killed.trades == ()
    assert book.trades == []
    after = book.snapshot(depth=10)
    assert after.asks == before.asks
    assert after.bids == before.bids

    # Exact available liquidity succeeds completely.
    filled = book.process_event(_ev(OrderType.FOK, "f2", side=Side.BUY, price="101.00", qty="4.0"))
    assert filled.status is OrderStatus.FILLED
    assert filled.filled_qty == Decimal("4.0")
    assert len(filled.trades) == 2
    assert book.best_ask() is None


def test_cancel_resting_order_and_missing_order() -> None:
    book = OrderBook("BTC-USD")
    book.process_event(_ev(OrderType.LIMIT, "b1", side=Side.BUY, price="50.00", qty="10.0"))
    book.process_event(_ev(OrderType.LIMIT, "s1", side=Side.SELL, price="50.00", qty="3.0"))

    # b1 now has 7.0 remaining
    cancel_ok = book.process_event(_ev(OrderType.CANCEL, "b1"))
    assert cancel_ok.status is OrderStatus.CANCELLED
    assert cancel_ok.filled_qty == Decimal("3.0")
    assert cancel_ok.cancelled_qty == Decimal("7.0")
    assert book.best_bid() is None
    assert book.open_order_count == 0

    # Cancelling again is cleanly rejected
    cancel_missing = book.process_event(_ev(OrderType.CANCEL, "b1"))
    assert cancel_missing.status is OrderStatus.REJECTED
    assert cancel_missing.reason == "order_not_found"


def test_duplicate_active_order_id_rejected() -> None:
    book = OrderBook("BTC-USD")
    book.process_event(_ev(OrderType.LIMIT, "dup1", side=Side.BUY, price="10.00", qty="1.0"))
    dup = book.process_event(_ev(OrderType.LIMIT, "dup1", side=Side.BUY, price="10.00", qty="2.0"))

    assert dup.status is OrderStatus.REJECTED
    assert dup.reason == "duplicate_order_id"
    assert book.best_bid_qty() == Decimal("1.0")


def test_exact_decimal_arithmetic_avoids_float_drift() -> None:
    book = OrderBook("MICRO-USD")
    book.process_event(_ev(OrderType.LIMIT, "a1", side=Side.SELL, price="0.1", qty="0.1"))
    book.process_event(_ev(OrderType.LIMIT, "a2", side=Side.SELL, price="0.1", qty="0.2"))

    assert book.best_ask_qty() == Decimal("0.3")

    report = book.process_event(_ev(OrderType.MARKET, "m1", side=Side.BUY, qty="0.3"))
    assert report.status is OrderStatus.FILLED
    assert sum((t.notional for t in report.trades), Decimal("0")) == Decimal("0.03")
    assert book.best_ask() is None


def test_order_event_validation_rejects_invalid_inputs() -> None:
    with pytest.raises(OrderValidationError):
        _ev(OrderType.LIMIT, "x1", side=Side.BUY, price=None, qty="1.0")
    with pytest.raises(OrderValidationError):
        _ev(OrderType.MARKET, "x2", side=Side.BUY, price="100.00", qty="1.0")
    with pytest.raises(OrderValidationError):
        _ev(OrderType.LIMIT, "x3", side=Side.BUY, price="-5.00", qty="1.0")
    with pytest.raises(OrderValidationError):
        _ev(OrderType.LIMIT, "x4", side=Side.BUY, price="10.00", qty="0")


def test_replay_events_captures_periodic_snapshots_and_respects_max_events() -> None:
    events = [
        _ev(OrderType.LIMIT, "b1", side=Side.BUY, price="100", qty="1", ts="t1"),
        _ev(OrderType.LIMIT, "a1", side=Side.SELL, price="101", qty="2", ts="t2"),
        _ev(OrderType.LIMIT, "b2", side=Side.BUY, price="99", qty="3", ts="t3"),
        _ev(OrderType.LIMIT, "a2", side=Side.SELL, price="102", qty="4", ts="t4"),
    ]
    book, reports, snaps = replay_events(events, snapshot_every=2, max_events=3)
    assert len(reports) == 3
    assert len(snaps) == 1
    assert snaps[0].sequence == 2
    assert book.sequence == 3
    assert book.ask_level_count == 1
