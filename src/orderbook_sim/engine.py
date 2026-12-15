"""Deterministic exact-Decimal price-time priority Limit Order Book engine."""

from __future__ import annotations

from bisect import bisect_left, insort
from collections import deque
from collections.abc import Iterable
from decimal import Decimal

from orderbook_sim.models import (
    ZERO,
    ExecutionReport,
    L2Snapshot,
    OrderEvent,
    OrderStatus,
    OrderType,
    PriceLevel,
    RestingOrder,
    Side,
    Trade,
)


class OrderBook:
    """Single-instrument exact-Decimal price-time priority limit order book.

    Matching rules:
    - Price priority: bids match highest price first; asks match lowest price first.
    - Time priority: within each price level, orders rest and match strictly FIFO.
    - Execution price: crossing orders always execute at the resting maker's price.
    - Supported order types: limit (GTC), market, ioc, fok, and cancel.
    """

    def __init__(self, symbol: str = "DEFAULT") -> None:
        self.symbol = symbol
        # Sorted ascending price lists: best bid is _bid_prices[-1], best ask is _ask_prices[0].
        self._bid_prices: list[Decimal] = []
        self._ask_prices: list[Decimal] = []
        self._bids: dict[Decimal, deque[RestingOrder]] = {}
        self._asks: dict[Decimal, deque[RestingOrder]] = {}
        self._orders: dict[str, RestingOrder] = {}
        self._sequence: int = 0
        self._trade_seq: int = 0
        self._last_timestamp: str = ""
        self._trades: list[Trade] = []

    @property
    def sequence(self) -> int:
        return self._sequence

    @property
    def last_timestamp(self) -> str:
        return self._last_timestamp

    @property
    def trades(self) -> list[Trade]:
        return list(self._trades)

    @property
    def open_order_count(self) -> int:
        return len(self._orders)

    @property
    def bid_level_count(self) -> int:
        return len(self._bid_prices)

    @property
    def ask_level_count(self) -> int:
        return len(self._ask_prices)

    def best_bid(self) -> Decimal | None:
        return self._bid_prices[-1] if self._bid_prices else None

    def best_ask(self) -> Decimal | None:
        return self._ask_prices[0] if self._ask_prices else None

    def best_bid_qty(self) -> Decimal | None:
        price = self.best_bid()
        if price is None:
            return None
        return sum((order.remaining_qty for order in self._bids[price]), ZERO)

    def best_ask_qty(self) -> Decimal | None:
        price = self.best_ask()
        if price is None:
            return None
        return sum((order.remaining_qty for order in self._asks[price]), ZERO)

    def get_order(self, order_id: str) -> RestingOrder | None:
        return self._orders.get(order_id)

    def iter_levels(self, side: Side, depth: int | None = None) -> list[PriceLevel]:
        """Return aggregated L2 price levels ordered from best price outward."""
        if depth is not None and depth <= 0:
            return []
        if side is Side.BUY:
            prices = reversed(self._bid_prices)
            levels_map = self._bids
        else:
            prices = iter(self._ask_prices)
            levels_map = self._asks

        levels: list[PriceLevel] = []
        for price in prices:
            queue = levels_map[price]
            total_qty = sum((order.remaining_qty for order in queue), ZERO)
            levels.append(PriceLevel(price=price, qty=total_qty, order_count=len(queue)))
            if depth is not None and len(levels) >= depth:
                break
        return levels

    def snapshot(self, depth: int | None = 10) -> L2Snapshot:
        """Capture an immutable point-in-time L2 depth snapshot."""
        return L2Snapshot(
            symbol=self.symbol,
            sequence=self._sequence,
            timestamp=self._last_timestamp,
            bids=tuple(self.iter_levels(Side.BUY, depth=depth)),
            asks=tuple(self.iter_levels(Side.SELL, depth=depth)),
        )

    def process_event(self, event: OrderEvent) -> ExecutionReport:
        """Process a single normalized OrderEvent deterministically."""
        self._sequence += 1
        seq = self._sequence
        if event.timestamp:
            self._last_timestamp = event.timestamp

        if event.event_type is OrderType.CANCEL:
            return self._process_cancel(event, seq)

        assert event.side is not None
        assert event.qty is not None

        if event.order_id in self._orders:
            return ExecutionReport(
                sequence=seq,
                timestamp=event.timestamp,
                symbol=self.symbol,
                order_id=event.order_id,
                event_type=event.event_type,
                status=OrderStatus.REJECTED,
                side=event.side,
                price=event.price,
                requested_qty=event.qty,
                filled_qty=ZERO,
                remaining_qty=ZERO,
                cancelled_qty=ZERO,
                avg_fill_price=None,
                trades=(),
                reason="duplicate_order_id",
            )

        if event.event_type is OrderType.FOK:
            return self._process_fok(event, seq)
        if event.event_type is OrderType.IOC:
            return self._process_ioc(event, seq)
        if event.event_type is OrderType.MARKET:
            return self._process_market(event, seq)
        return self._process_limit(event, seq)

    def _process_cancel(self, event: OrderEvent, seq: int) -> ExecutionReport:
        existing = self._orders.pop(event.order_id, None)
        if existing is None:
            return ExecutionReport(
                sequence=seq,
                timestamp=event.timestamp,
                symbol=self.symbol,
                order_id=event.order_id,
                event_type=OrderType.CANCEL,
                status=OrderStatus.REJECTED,
                side=None,
                price=None,
                requested_qty=ZERO,
                filled_qty=ZERO,
                remaining_qty=ZERO,
                cancelled_qty=ZERO,
                avg_fill_price=None,
                trades=(),
                reason="order_not_found",
            )

        self._remove_from_level(existing)
        cancelled_qty = existing.remaining_qty
        existing.remaining_qty = ZERO
        return ExecutionReport(
            sequence=seq,
            timestamp=event.timestamp,
            symbol=self.symbol,
            order_id=existing.order_id,
            event_type=OrderType.CANCEL,
            status=OrderStatus.CANCELLED,
            side=existing.side,
            price=existing.price,
            requested_qty=existing.original_qty,
            filled_qty=existing.original_qty - cancelled_qty,
            remaining_qty=ZERO,
            cancelled_qty=cancelled_qty,
            avg_fill_price=None,
            trades=(),
            reason="cancelled_by_user",
        )

    def _process_limit(self, event: OrderEvent, seq: int) -> ExecutionReport:
        assert event.side is not None
        assert event.qty is not None
        assert event.price is not None

        trades, remaining = self._match_against_contra(
            side=event.side,
            qty=event.qty,
            limit_price=event.price,
            taker_order_id=event.order_id,
            timestamp=event.timestamp,
        )
        filled_qty = event.qty - remaining

        if remaining > ZERO:
            resting = RestingOrder(
                order_id=event.order_id,
                side=event.side,
                price=event.price,
                original_qty=event.qty,
                remaining_qty=remaining,
                timestamp=event.timestamp,
                sequence=seq,
                symbol=self.symbol,
            )
            self._add_resting(resting)
            status = OrderStatus.PARTIALLY_FILLED if filled_qty > ZERO else OrderStatus.OPEN
        else:
            status = OrderStatus.FILLED

        return ExecutionReport(
            sequence=seq,
            timestamp=event.timestamp,
            symbol=self.symbol,
            order_id=event.order_id,
            event_type=OrderType.LIMIT,
            status=status,
            side=event.side,
            price=event.price,
            requested_qty=event.qty,
            filled_qty=filled_qty,
            remaining_qty=remaining,
            cancelled_qty=ZERO,
            avg_fill_price=self._avg_price(trades),
            trades=tuple(trades),
        )

    def _process_market(self, event: OrderEvent, seq: int) -> ExecutionReport:
        assert event.side is not None
        assert event.qty is not None

        trades, remaining = self._match_against_contra(
            side=event.side,
            qty=event.qty,
            limit_price=None,
            taker_order_id=event.order_id,
            timestamp=event.timestamp,
        )
        filled_qty = event.qty - remaining
        if remaining == ZERO:
            status = OrderStatus.FILLED
            reason = ""
        elif filled_qty > ZERO:
            status = OrderStatus.PARTIALLY_FILLED_CANCELLED
            reason = "book_exhausted"
        else:
            status = OrderStatus.CANCELLED
            reason = "empty_contra_book"

        return ExecutionReport(
            sequence=seq,
            timestamp=event.timestamp,
            symbol=self.symbol,
            order_id=event.order_id,
            event_type=OrderType.MARKET,
            status=status,
            side=event.side,
            price=None,
            requested_qty=event.qty,
            filled_qty=filled_qty,
            remaining_qty=ZERO,
            cancelled_qty=remaining,
            avg_fill_price=self._avg_price(trades),
            trades=tuple(trades),
            reason=reason,
        )

    def _process_ioc(self, event: OrderEvent, seq: int) -> ExecutionReport:
        assert event.side is not None
        assert event.qty is not None

        trades, remaining = self._match_against_contra(
            side=event.side,
            qty=event.qty,
            limit_price=event.price,
            taker_order_id=event.order_id,
            timestamp=event.timestamp,
        )
        filled_qty = event.qty - remaining
        if remaining == ZERO:
            status = OrderStatus.FILLED
            reason = ""
        elif filled_qty > ZERO:
            status = OrderStatus.PARTIALLY_FILLED_CANCELLED
            reason = "ioc_unfilled_remainder_cancelled"
        else:
            status = OrderStatus.CANCELLED
            reason = "ioc_no_liquidity_at_limit"

        return ExecutionReport(
            sequence=seq,
            timestamp=event.timestamp,
            symbol=self.symbol,
            order_id=event.order_id,
            event_type=OrderType.IOC,
            status=status,
            side=event.side,
            price=event.price,
            requested_qty=event.qty,
            filled_qty=filled_qty,
            remaining_qty=ZERO,
            cancelled_qty=remaining,
            avg_fill_price=self._avg_price(trades),
            trades=tuple(trades),
            reason=reason,
        )

    def _process_fok(self, event: OrderEvent, seq: int) -> ExecutionReport:
        assert event.side is not None
        assert event.qty is not None

        if not self._can_fill_completely(event.side, event.qty, event.price):
            return ExecutionReport(
                sequence=seq,
                timestamp=event.timestamp,
                symbol=self.symbol,
                order_id=event.order_id,
                event_type=OrderType.FOK,
                status=OrderStatus.KILLED,
                side=event.side,
                price=event.price,
                requested_qty=event.qty,
                filled_qty=ZERO,
                remaining_qty=ZERO,
                cancelled_qty=event.qty,
                avg_fill_price=None,
                trades=(),
                reason="insufficient_liquidity",
            )

        trades, remaining = self._match_against_contra(
            side=event.side,
            qty=event.qty,
            limit_price=event.price,
            taker_order_id=event.order_id,
            timestamp=event.timestamp,
        )
        assert remaining == ZERO
        return ExecutionReport(
            sequence=seq,
            timestamp=event.timestamp,
            symbol=self.symbol,
            order_id=event.order_id,
            event_type=OrderType.FOK,
            status=OrderStatus.FILLED,
            side=event.side,
            price=event.price,
            requested_qty=event.qty,
            filled_qty=event.qty,
            remaining_qty=ZERO,
            cancelled_qty=ZERO,
            avg_fill_price=self._avg_price(trades),
            trades=tuple(trades),
        )

    def _can_fill_completely(
        self,
        side: Side,
        qty: Decimal,
        limit_price: Decimal | None,
    ) -> bool:
        """Non-mutating pre-check for FOK orders."""
        available = ZERO
        if side is Side.BUY:
            for price in self._ask_prices:
                if limit_price is not None and price > limit_price:
                    break
                for order in self._asks[price]:
                    available += order.remaining_qty
                    if available >= qty:
                        return True
        else:
            for price in reversed(self._bid_prices):
                if limit_price is not None and price < limit_price:
                    break
                for order in self._bids[price]:
                    available += order.remaining_qty
                    if available >= qty:
                        return True
        return False

    def _match_against_contra(
        self,
        *,
        side: Side,
        qty: Decimal,
        limit_price: Decimal | None,
        taker_order_id: str,
        timestamp: str,
    ) -> tuple[list[Trade], Decimal]:
        """Match an incoming order against the opposite side in price-time priority."""
        trades: list[Trade] = []
        remaining = qty

        if side is Side.BUY:
            contra_prices = self._ask_prices
            contra_map = self._asks
            best_idx = 0
        else:
            contra_prices = self._bid_prices
            contra_map = self._bids
            best_idx = -1

        while remaining > ZERO and contra_prices:
            best_price = contra_prices[best_idx]
            if limit_price is not None:
                if side is Side.BUY and best_price > limit_price:
                    break
                if side is Side.SELL and best_price < limit_price:
                    break

            queue = contra_map[best_price]
            while remaining > ZERO and queue:
                maker = queue[0]
                fill_qty = remaining if remaining <= maker.remaining_qty else maker.remaining_qty
                maker.remaining_qty -= fill_qty
                remaining -= fill_qty

                self._trade_seq += 1
                trade = Trade(
                    trade_id=self._trade_seq,
                    timestamp=timestamp,
                    symbol=self.symbol,
                    price=maker.price,
                    qty=fill_qty,
                    notional=maker.price * fill_qty,
                    aggressor_side=side,
                    taker_order_id=taker_order_id,
                    maker_order_id=maker.order_id,
                )
                trades.append(trade)
                self._trades.append(trade)

                if maker.remaining_qty == ZERO:
                    queue.popleft()
                    self._orders.pop(maker.order_id, None)

            if not queue:
                del contra_map[best_price]
                contra_prices.pop(best_idx)

        return trades, remaining

    def _add_resting(self, order: RestingOrder) -> None:
        if order.side is Side.BUY:
            prices = self._bid_prices
            levels = self._bids
        else:
            prices = self._ask_prices
            levels = self._asks

        queue = levels.get(order.price)
        if queue is None:
            queue = deque()
            levels[order.price] = queue
            insort(prices, order.price)
        queue.append(order)
        self._orders[order.order_id] = order

    def _remove_from_level(self, order: RestingOrder) -> None:
        if order.side is Side.BUY:
            prices = self._bid_prices
            levels = self._bids
        else:
            prices = self._ask_prices
            levels = self._asks

        queue = levels[order.price]
        queue.remove(order)
        if not queue:
            del levels[order.price]
            idx = bisect_left(prices, order.price)
            if idx < len(prices) and prices[idx] == order.price:
                prices.pop(idx)

    @staticmethod
    def _avg_price(trades: list[Trade]) -> Decimal | None:
        if not trades:
            return None
        total_notional = sum((trade.notional for trade in trades), ZERO)
        total_qty = sum((trade.qty for trade in trades), ZERO)
        return total_notional / total_qty if total_qty > ZERO else None


def replay_events(
    events: Iterable[OrderEvent],
    *,
    symbol: str | None = None,
    depth: int = 10,
    imbalance_levels: int = 5,
    snapshot_every: int | None = None,
    max_events: int | None = None,
) -> tuple[OrderBook, list[ExecutionReport], list[L2Snapshot]]:
    """Replay an iterable of OrderEvent objects into a fresh OrderBook.

    Returns the resulting OrderBook, list of ExecutionReports, and periodic L2 snapshots.
    """
    book: OrderBook | None = OrderBook(symbol=symbol) if symbol else None
    reports: list[ExecutionReport] = []
    snapshots: list[L2Snapshot] = []

    for count, event in enumerate(events, start=1):
        if max_events is not None and count > max_events:
            break
        if book is None:
            book = OrderBook(symbol=event.symbol or "DEFAULT")
        report = book.process_event(event)
        reports.append(report)
        if snapshot_every is not None and snapshot_every > 0 and count % snapshot_every == 0:
            snapshots.append(book.snapshot(depth=depth))

    if book is None:
        book = OrderBook(symbol=symbol or "DEFAULT")

    # Ensure imbalance_levels validation happens cleanly via caller/analytics.
    _ = imbalance_levels
    return book, reports, snapshots
