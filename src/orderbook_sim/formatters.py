"""Text table and deterministic JSON formatters for orderbook_sim CLI output."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from orderbook_sim.models import (
    ZERO,
    BookMetrics,
    ImpactEstimate,
    L2Snapshot,
    Trade,
    TradeSummary,
    format_decimal,
)


def to_json(payload: Any, *, indent: int = 2) -> str:
    """Serialize a structured report payload to formatted JSON."""
    return json.dumps(payload, indent=indent, sort_keys=False)


def _render_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    right_align: set[int] | None = None,
) -> str:
    align_right = right_align or set()
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def _fmt_row(values: Sequence[str]) -> str:
        parts: list[str] = []
        for idx, val in enumerate(values):
            width = widths[idx]
            parts.append(val.rjust(width) if idx in align_right else val.ljust(width))
        return "  ".join(parts)

    lines = [_fmt_row(headers), "  ".join("-" * w for w in widths)]
    lines.extend(_fmt_row(row) for row in rows)
    return "\n".join(lines)


def format_metrics_block(metrics: BookMetrics) -> str:
    """Format top-of-book and microstructure metrics as a clean key-value block."""
    spread_text = "-"
    if metrics.spread is not None:
        bps = (
            f" ({format_decimal(metrics.spread_bps, places=2)} bps)"
            if metrics.spread_bps is not None
            else ""
        )
        spread_text = f"{format_decimal(metrics.spread)}{bps}"

    bid_text = (
        f"{format_decimal(metrics.best_bid)} x {format_decimal(metrics.best_bid_qty)}"
        if metrics.best_bid is not None
        else "-"
    )
    ask_text = (
        f"{format_decimal(metrics.best_ask)} x {format_decimal(metrics.best_ask_qty)}"
        if metrics.best_ask is not None
        else "-"
    )
    imb_text = (
        f"{format_decimal(metrics.imbalance, places=4)} "
        f"(top {metrics.imbalance_levels}: bid={format_decimal(metrics.bid_depth_qty)}, "
        f"ask={format_decimal(metrics.ask_depth_qty)})"
        if metrics.imbalance is not None
        else "-"
    )

    lines = [
        f"Symbol        : {metrics.symbol}",
        f"Best Bid      : {bid_text}",
        f"Best Ask      : {ask_text}",
        f"Spread        : {spread_text}",
        f"Mid Price     : {format_decimal(metrics.mid_price)}",
        f"Microprice    : {format_decimal(metrics.microprice, places=6)}"
        if metrics.microprice is not None
        else "Microprice    : -",
        f"Imbalance     : {imb_text}",
        f"Open Orders   : {metrics.open_orders} "
        f"({metrics.bid_levels} bid levels / {metrics.ask_levels} ask levels)",
    ]
    return "\n".join(lines)


def format_l2_ladder(snapshot: L2Snapshot, metrics: BookMetrics | None = None) -> str:
    """Format an L2 depth snapshot as a vertical ask-over-bid price ladder."""
    lines = [
        f"L2 Order Book [{snapshot.symbol}] (seq={snapshot.sequence}"
        + (f", ts={snapshot.timestamp}" if snapshot.timestamp else "")
        + ")"
    ]

    ask_rows: list[list[str]] = []
    cum_ask = ZERO
    ask_cum_values = []
    for lvl in snapshot.asks:
        cum_ask += lvl.qty
        ask_cum_values.append(cum_ask)
    for lvl, cum in reversed(list(zip(snapshot.asks, ask_cum_values, strict=True))):
        ask_rows.append(
            [
                "ASK",
                format_decimal(lvl.price),
                format_decimal(lvl.qty),
                format_decimal(cum),
                str(lvl.order_count),
            ]
        )

    bid_rows: list[list[str]] = []
    cum_bid = ZERO
    for lvl in snapshot.bids:
        cum_bid += lvl.qty
        bid_rows.append(
            [
                "BID",
                format_decimal(lvl.price),
                format_decimal(lvl.qty),
                format_decimal(cum_bid),
                str(lvl.order_count),
            ]
        )

    headers = ["SIDE", "PRICE", "QTY", "CUM_QTY", "ORDERS"]
    rows: list[list[str]] = []
    rows.extend(ask_rows)
    if metrics is not None and metrics.spread is not None:
        spread_str = format_decimal(metrics.spread)
        mid_str = format_decimal(metrics.mid_price)
        rows.append(["---", f"spread={spread_str}", f"mid={mid_str}", "---", "---"])
    elif ask_rows or bid_rows:
        rows.append(["---", "---", "---", "---", "---"])
    rows.extend(bid_rows)

    if not ask_rows and not bid_rows:
        lines.append("(empty book)")
    else:
        lines.append(_render_table(headers, rows, right_align={1, 2, 3, 4}))
    return "\n".join(lines)


def format_trades_table(trades: Sequence[Trade]) -> str:
    """Format a trade tape as a monospace ASCII table."""
    if not trades:
        return "Trade Tape: (no trades executed)"
    headers = ["ID", "TIMESTAMP", "SIDE", "PRICE", "QTY", "NOTIONAL", "TAKER", "MAKER"]
    rows = [
        [
            str(t.trade_id),
            t.timestamp or "-",
            t.aggressor_side.value.upper(),
            format_decimal(t.price),
            format_decimal(t.qty),
            format_decimal(t.notional),
            t.taker_order_id,
            t.maker_order_id,
        ]
        for t in trades
    ]
    return "Trade Tape:\n" + _render_table(headers, rows, right_align={0, 3, 4, 5})


def format_replay_text(
    *,
    events_processed: int,
    status_counts: dict[str, int],
    metrics: BookMetrics,
    trade_summary: TradeSummary,
    snapshot: L2Snapshot,
    trades: Sequence[Trade] | None = None,
    periodic_snapshot_count: int = 0,
) -> str:
    """Format full replay summary, trade stats, book metrics, and L2 depth."""
    status_str = ", ".join(f"{k}={v}" for k, v in sorted(status_counts.items())) or "none"
    sections = [
        "Replay Summary",
        "--------------",
        f"Events        : {events_processed} ({status_str})",
        f"Trades        : {trade_summary.trade_count}",
        f"Volume        : {format_decimal(trade_summary.total_volume)}",
        f"Notional      : {format_decimal(trade_summary.total_notional)}",
        f"VWAP          : {format_decimal(trade_summary.vwap, places=6)}"
        if trade_summary.vwap is not None
        else "VWAP          : -",
        f"Range (L / H) : {format_decimal(trade_summary.low_price)} / "
        f"{format_decimal(trade_summary.high_price)}",
        f"Last Price    : {format_decimal(trade_summary.last_price)}",
    ]
    if periodic_snapshot_count > 0:
        sections.append(f"Snapshots     : {periodic_snapshot_count}")

    blocks = [
        "\n".join(sections),
        "",
        "Book State",
        "----------",
        format_metrics_block(metrics),
        "",
        format_l2_ladder(snapshot, metrics=metrics),
    ]
    if trades is not None:
        blocks.extend(["", format_trades_table(trades)])
    return "\n".join(blocks)


def format_impact_table(
    estimates: Sequence[ImpactEstimate],
    *,
    show_breakdown: bool = False,
) -> str:
    """Format hypothetical market-impact and slippage estimates as a table."""
    if not estimates:
        return "(no impact estimates)"

    headers = [
        "SIDE",
        "REQ_QTY",
        "FILLED",
        "STATUS",
        "LVLS",
        "BEST",
        "WORST",
        "VWAP",
        "SLIP_BEST_BPS",
        "SLIP_MID_BPS",
        "IMPACT_BPS",
    ]
    rows: list[list[str]] = []
    for est in estimates:
        if est.fully_filled:
            status = "FULL"
        elif est.filled_qty > ZERO:
            status = "PARTIAL"
        else:
            status = "EMPTY"

        rows.append(
            [
                est.side.value.upper(),
                format_decimal(est.requested_qty),
                format_decimal(est.filled_qty),
                status,
                str(est.levels_consumed),
                format_decimal(est.best_price),
                format_decimal(est.worst_price),
                format_decimal(est.vwap, places=6) if est.vwap is not None else "-",
                format_decimal(est.slippage_vs_best_bps, places=2)
                if est.slippage_vs_best_bps is not None
                else "-",
                format_decimal(est.slippage_vs_mid_bps, places=2)
                if est.slippage_vs_mid_bps is not None
                else "-",
                format_decimal(est.price_impact_bps, places=2)
                if est.price_impact_bps is not None
                else "-",
            ]
        )

    parts = [_render_table(headers, rows, right_align={1, 2, 4, 5, 6, 7, 8, 9, 10})]
    if show_breakdown:
        for est in estimates:
            parts.append(
                f"\nBreakdown: {est.side.value.upper()} {format_decimal(est.requested_qty)} "
                f"(filled={format_decimal(est.filled_qty)}, "
                f"unfilled={format_decimal(est.unfilled_qty)})"
            )
            if not est.fills:
                parts.append("  (no contra liquidity)")
                continue
            slice_rows = [
                [
                    format_decimal(item.price),
                    format_decimal(item.qty),
                    format_decimal(item.notional),
                    format_decimal(item.cumulative_qty),
                ]
                for item in est.fills
            ]
            parts.append(
                _render_table(
                    ["PRICE", "QTY", "NOTIONAL", "CUM_QTY"],
                    slice_rows,
                    right_align={0, 1, 2, 3},
                )
            )
    return "\n".join(parts)
