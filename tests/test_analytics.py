"""Tests for book microstructure metrics, trade VWAP, and market-impact slippage."""

from __future__ import annotations

from decimal import Decimal

import pytest

from orderbook_sim.analytics import (
    compute_book_metrics,
    compute_trade_summary,
    simulate_impact,
    simulate_impact_curve,
)
from orderbook_sim.engine import OrderBook
from orderbook_sim.models import OrderEvent, OrderType, OrderValidationError, Side


def _seeded_book() -> OrderBook:
    book = OrderBook("BTC-USD")
    orders = [
        ("b1", Side.BUY, "100.00", "2"),
        ("b2", Side.BUY, "99.00", "3"),
        ("b3", Side.BUY, "98.00", "5"),
        ("a1", Side.SELL, "102.00", "4"),
        ("a2", Side.SELL, "104.00", "6"),
    ]
    for oid, side, price, qty in orders:
        book.process_event(
            OrderEvent(
                event_type=OrderType.LIMIT,
                order_id=oid,
                side=side,
                price=Decimal(price),
                qty=Decimal(qty),
                symbol="BTC-USD",
            )
        )
    return book


def test_book_metrics_spread_mid_microprice_and_imbalance() -> None:
    book = _seeded_book()
    metrics = compute_book_metrics(book, imbalance_levels=2)

    assert metrics.best_bid == Decimal("100.00")
    assert metrics.best_ask == Decimal("102.00")
    assert metrics.spread == Decimal("2.00")
    assert metrics.mid_price == Decimal("101.00")
    # spread_bps = (2 / 101) * 10000
    assert metrics.spread_bps == (Decimal("2") / Decimal("101")) * Decimal("10000")
    # microprice = (100*4 + 102*2) / (2 + 4) = 604 / 6
    assert metrics.microprice == Decimal("604") / Decimal("6")
    # Top 2 levels: bid_depth = 2 + 3 = 5, ask_depth = 4 + 6 = 10 -> imbalance = (5-10)/15 = -1/3
    assert metrics.bid_depth_qty == Decimal("5")
    assert metrics.ask_depth_qty == Decimal("10")
    assert metrics.imbalance == Decimal("-5") / Decimal("15")


def test_empty_and_one_sided_book_metrics() -> None:
    empty = OrderBook("EMPTY")
    empty_metrics = compute_book_metrics(empty)
    assert empty_metrics.best_bid is None
    assert empty_metrics.spread is None
    assert empty_metrics.mid_price is None
    assert empty_metrics.imbalance is None

    empty.process_event(
        OrderEvent(
            event_type=OrderType.LIMIT,
            order_id="b1",
            side=Side.BUY,
            price=Decimal("50"),
            qty=Decimal("10"),
        )
    )
    one_sided = compute_book_metrics(empty)
    assert one_sided.best_bid == Decimal("50")
    assert one_sided.best_ask is None
    assert one_sided.spread is None
    assert one_sided.imbalance == Decimal("1")


def test_simulate_impact_buy_and_sell_non_mutating() -> None:
    book = _seeded_book()
    before = book.snapshot(depth=10)

    # Buy 7: takes 4 @ 102 (=408) + 3 @ 104 (=312) => notional 720, VWAP = 720 / 7
    buy_est = simulate_impact(book, Side.BUY, Decimal("7"))
    assert buy_est.fully_filled is True
    assert buy_est.levels_consumed == 2
    assert buy_est.best_price == Decimal("102.00")
    assert buy_est.worst_price == Decimal("104.00")
    assert buy_est.total_notional == Decimal("720.00")
    expected_vwap = Decimal("720") / Decimal("7")
    assert buy_est.vwap == expected_vwap
    assert buy_est.slippage_vs_best_bps == (
        (expected_vwap - Decimal("102")) / Decimal("102")
    ) * Decimal("10000")
    assert buy_est.slippage_vs_mid_bps == (
        (expected_vwap - Decimal("101")) / Decimal("101")
    ) * Decimal("10000")
    assert buy_est.price_impact_bps == (Decimal("2") / Decimal("102")) * Decimal("10000")

    # Sell 5: takes 2 @ 100 (=200) + 3 @ 99 (=297) => notional 497, VWAP = 99.4
    sell_est = simulate_impact(book, Side.SELL, Decimal("5"))
    assert sell_est.fully_filled is True
    assert sell_est.vwap == Decimal("99.4")
    assert sell_est.slippage_vs_best_bps == Decimal("60")  # (100 - 99.4)/100 * 10000 = 60 bps
    assert sell_est.price_impact_bps == Decimal("100")  # (100 - 99)/100 * 10000 = 100 bps

    # Book must remain completely untouched after impact simulation.
    assert book.snapshot(depth=10) == before


def test_simulate_impact_partial_and_empty_book() -> None:
    book = _seeded_book()
    # Total ask liquidity is 10; requesting 15 gives partial fill of 10.
    partial = simulate_impact(book, Side.BUY, Decimal("15"))
    assert partial.fully_filled is False
    assert partial.filled_qty == Decimal("10")
    assert partial.unfilled_qty == Decimal("5")
    assert partial.levels_consumed == 2

    empty = OrderBook("NONE")
    est = simulate_impact(empty, Side.SELL, Decimal("1"))
    assert est.fully_filled is False
    assert est.filled_qty == Decimal("0")
    assert est.vwap is None
    assert est.slippage_vs_best_bps is None


def test_simulate_impact_curve_and_validation() -> None:
    book = _seeded_book()
    curve = simulate_impact_curve(book, Side.BUY, [Decimal("1"), Decimal("4"), Decimal("8")])
    assert [e.levels_consumed for e in curve] == [1, 1, 2]
    assert curve[0].slippage_vs_best_bps == Decimal("0")
    assert curve[2].slippage_vs_best_bps is not None
    assert curve[2].slippage_vs_best_bps > Decimal("0")

    with pytest.raises(OrderValidationError):
        simulate_impact(book, Side.BUY, Decimal("0"))


def test_compute_trade_summary() -> None:
    book = _seeded_book()
    book.process_event(
        OrderEvent(event_type=OrderType.MARKET, order_id="m1", side=Side.BUY, qty=Decimal("5"))
    )
    summary = compute_trade_summary(book.trades)
    assert summary.trade_count == 2
    assert summary.total_volume == Decimal("5")
    # 4*102 + 1*104 = 512 -> VWAP = 102.4
    assert summary.total_notional == Decimal("512")
    assert summary.vwap == Decimal("102.4")
    assert summary.low_price == Decimal("102.00")
    assert summary.high_price == Decimal("104.00")
    assert summary.last_price == Decimal("104.00")
