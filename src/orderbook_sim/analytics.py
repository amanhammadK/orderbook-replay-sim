"""Market microstructure metrics and non-mutating market-impact slippage analytics."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal

from orderbook_sim.engine import OrderBook
from orderbook_sim.models import (
    BPS_FACTOR,
    ZERO,
    BookMetrics,
    ImpactEstimate,
    ImpactSlice,
    OrderValidationError,
    Side,
    Trade,
    TradeSummary,
)

TWO = Decimal("2")


def compute_book_metrics(book: OrderBook, *, imbalance_levels: int = 5) -> BookMetrics:
    """Compute spread, mid-price, microprice, and order-book imbalance from live book state."""
    if imbalance_levels <= 0:
        raise OrderValidationError("imbalance_levels must be >= 1")

    best_bid = book.best_bid()
    best_ask = book.best_ask()
    best_bid_qty = book.best_bid_qty()
    best_ask_qty = book.best_ask_qty()

    spread: Decimal | None = None
    mid_price: Decimal | None = None
    spread_bps: Decimal | None = None
    microprice: Decimal | None = None

    if best_bid is not None and best_ask is not None:
        spread = best_ask - best_bid
        mid_price = (best_bid + best_ask) / TWO
        if mid_price > ZERO:
            spread_bps = (spread / mid_price) * BPS_FACTOR
        if (
            best_bid_qty is not None
            and best_ask_qty is not None
            and (best_bid_qty + best_ask_qty) > ZERO
        ):
            microprice = (best_bid * best_ask_qty + best_ask * best_bid_qty) / (
                best_bid_qty + best_ask_qty
            )

    bid_depth = sum((lvl.qty for lvl in book.iter_levels(Side.BUY, depth=imbalance_levels)), ZERO)
    ask_depth = sum((lvl.qty for lvl in book.iter_levels(Side.SELL, depth=imbalance_levels)), ZERO)
    total_depth = bid_depth + ask_depth
    imbalance = (bid_depth - ask_depth) / total_depth if total_depth > ZERO else None

    return BookMetrics(
        symbol=book.symbol,
        best_bid=best_bid,
        best_ask=best_ask,
        best_bid_qty=best_bid_qty,
        best_ask_qty=best_ask_qty,
        spread=spread,
        spread_bps=spread_bps,
        mid_price=mid_price,
        microprice=microprice,
        imbalance_levels=imbalance_levels,
        bid_depth_qty=bid_depth,
        ask_depth_qty=ask_depth,
        imbalance=imbalance,
        bid_levels=book.bid_level_count,
        ask_levels=book.ask_level_count,
        open_orders=book.open_order_count,
    )


def compute_trade_summary(trades: Sequence[Trade]) -> TradeSummary:
    """Compute volume, notional, VWAP, high, low, and last price across a trade tape."""
    if not trades:
        return TradeSummary(
            trade_count=0,
            total_volume=ZERO,
            total_notional=ZERO,
            vwap=None,
            high_price=None,
            low_price=None,
            last_price=None,
        )

    total_volume = ZERO
    total_notional = ZERO
    high_price = trades[0].price
    low_price = trades[0].price

    for trade in trades:
        total_volume += trade.qty
        total_notional += trade.notional
        if trade.price > high_price:
            high_price = trade.price
        if trade.price < low_price:
            low_price = trade.price

    vwap = total_notional / total_volume if total_volume > ZERO else None
    return TradeSummary(
        trade_count=len(trades),
        total_volume=total_volume,
        total_notional=total_notional,
        vwap=vwap,
        high_price=high_price,
        low_price=low_price,
        last_price=trades[-1].price,
    )


def simulate_impact(book: OrderBook, side: Side, qty: Decimal) -> ImpactEstimate:
    """Walk the contra book without mutating it to compute VWAP fill and slippage in bps.

    Slippage conventions (positive = adverse execution cost):
    - Buy vs best ask:  ((vwap - best_ask) / best_ask) * 10_000
    - Sell vs best bid: ((best_bid - vwap) / best_bid) * 10_000
    - Buy vs mid:       ((vwap - mid_price) / mid_price) * 10_000
    - Sell vs mid:      ((mid_price - vwap) / mid_price) * 10_000
    - Price impact bps: distance between best contra price and deepest price level touched.
    """
    if not qty.is_finite() or qty <= ZERO:
        raise OrderValidationError(f"Hypothetical order size must be > 0, got {qty}")

    contra_side = side.opposite
    levels = book.iter_levels(contra_side, depth=None)

    best_bid = book.best_bid()
    best_ask = book.best_ask()
    mid_price = (
        (best_bid + best_ask) / TWO if best_bid is not None and best_ask is not None else None
    )

    if not levels:
        return ImpactEstimate(
            symbol=book.symbol,
            side=side,
            requested_qty=qty,
            filled_qty=ZERO,
            unfilled_qty=qty,
            fully_filled=False,
            levels_consumed=0,
            best_price=None,
            worst_price=None,
            mid_price=mid_price,
            vwap=None,
            total_notional=ZERO,
            slippage_vs_best_bps=None,
            slippage_vs_mid_bps=None,
            price_impact_bps=None,
            fills=(),
        )

    best_price = levels[0].price
    remaining = qty
    cumulative_qty = ZERO
    total_notional = ZERO
    fills: list[ImpactSlice] = []

    for level in levels:
        if remaining <= ZERO:
            break
        take_qty = remaining if remaining <= level.qty else level.qty
        notional = level.price * take_qty
        remaining -= take_qty
        cumulative_qty += take_qty
        total_notional += notional
        fills.append(
            ImpactSlice(
                price=level.price,
                qty=take_qty,
                notional=notional,
                cumulative_qty=cumulative_qty,
            )
        )

    worst_price = fills[-1].price
    vwap = total_notional / cumulative_qty if cumulative_qty > ZERO else None

    slippage_vs_best_bps: Decimal | None = None
    slippage_vs_mid_bps: Decimal | None = None
    price_impact_bps: Decimal | None = None

    if vwap is not None and best_price > ZERO:
        if side is Side.BUY:
            slippage_vs_best_bps = ((vwap - best_price) / best_price) * BPS_FACTOR
            price_impact_bps = ((worst_price - best_price) / best_price) * BPS_FACTOR
        else:
            slippage_vs_best_bps = ((best_price - vwap) / best_price) * BPS_FACTOR
            price_impact_bps = ((best_price - worst_price) / best_price) * BPS_FACTOR

    if vwap is not None and mid_price is not None and mid_price > ZERO:
        if side is Side.BUY:
            slippage_vs_mid_bps = ((vwap - mid_price) / mid_price) * BPS_FACTOR
        else:
            slippage_vs_mid_bps = ((mid_price - vwap) / mid_price) * BPS_FACTOR

    return ImpactEstimate(
        symbol=book.symbol,
        side=side,
        requested_qty=qty,
        filled_qty=cumulative_qty,
        unfilled_qty=remaining,
        fully_filled=(remaining == ZERO),
        levels_consumed=len(fills),
        best_price=best_price,
        worst_price=worst_price,
        mid_price=mid_price,
        vwap=vwap,
        total_notional=total_notional,
        slippage_vs_best_bps=slippage_vs_best_bps,
        slippage_vs_mid_bps=slippage_vs_mid_bps,
        price_impact_bps=price_impact_bps,
        fills=tuple(fills),
    )


def simulate_impact_curve(
    book: OrderBook,
    side: Side,
    sizes: Iterable[Decimal],
) -> list[ImpactEstimate]:
    """Compute non-mutating market-impact estimates for a sequence of order sizes."""
    return [simulate_impact(book, side, size) for size in sizes]
