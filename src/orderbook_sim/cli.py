"""Command-line interface for orderbook-sim."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from orderbook_sim import __version__
from orderbook_sim.analytics import (
    compute_book_metrics,
    compute_trade_summary,
    simulate_impact_curve,
)
from orderbook_sim.engine import replay_events
from orderbook_sim.formatters import (
    format_impact_table,
    format_l2_ladder,
    format_metrics_block,
    format_replay_text,
    to_json,
)
from orderbook_sim.models import (
    OrderBookError,
    OrderValidationError,
    Side,
    parse_decimal,
)
from orderbook_sim.tape import (
    load_events,
    summarize_tape_events,
    write_snapshots,
    write_trades,
)


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer, got {raw!r}") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError(f"Expected positive integer, got {value}")
    return value


def _parse_sizes(raw: str) -> list[Decimal]:
    parts = [chunk.strip() for chunk in raw.split(",") if chunk.strip()]
    if not parts:
        raise OrderValidationError("--sizes must contain at least one positive quantity")
    return [parse_decimal(part, "size") for part in parts]


def _add_common_tape_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "tape",
        help="Path to JSONL or CSV event tape, or '-' to read from stdin.",
    )
    parser.add_argument(
        "--format",
        choices=("auto", "jsonl", "csv"),
        default="auto",
        help="Input tape format (default: auto).",
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="Filter tape events to a specific symbol and label the book.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit deterministic JSON output instead of text tables.",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argparse parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="orderbook-sim",
        description=(
            "Deterministic exact-Decimal price-time priority limit order book "
            "matching engine and market-impact slippage simulator."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # replay
    replay_cmd = subparsers.add_parser(
        "replay",
        help="Replay an event tape and report trades, microstructure metrics, and L2 depth.",
    )
    _add_common_tape_args(replay_cmd)
    replay_cmd.add_argument(
        "--depth",
        type=_positive_int,
        default=10,
        help="Number of L2 price levels per side in snapshots (default: 10).",
    )
    replay_cmd.add_argument(
        "--imbalance-levels",
        type=_positive_int,
        default=5,
        help="Number of top levels per side used for order-book imbalance (default: 5).",
    )
    replay_cmd.add_argument(
        "--snapshot-every",
        type=_positive_int,
        default=None,
        help="Capture periodic L2 snapshots every N processed events.",
    )
    replay_cmd.add_argument(
        "--at-event",
        type=_positive_int,
        default=None,
        help="Stop replay after processing N events.",
    )
    replay_cmd.add_argument(
        "--trades",
        action="store_true",
        help="Include full trade tape in stdout output.",
    )
    replay_cmd.add_argument(
        "--trades-out",
        default=None,
        help="Write executed trade tape to a .jsonl or .csv file.",
    )
    replay_cmd.add_argument(
        "--snapshots-out",
        default=None,
        help="Write periodic (or final) L2 depth snapshots to a .jsonl file.",
    )

    # book
    book_cmd = subparsers.add_parser(
        "book",
        help="Inspect the L2 depth ladder and top-of-book metrics after replaying a tape.",
    )
    _add_common_tape_args(book_cmd)
    book_cmd.add_argument(
        "--depth",
        type=_positive_int,
        default=10,
        help="Number of L2 price levels per side to display (default: 10).",
    )
    book_cmd.add_argument(
        "--imbalance-levels",
        type=_positive_int,
        default=5,
        help="Number of top levels per side used for order-book imbalance (default: 5).",
    )
    book_cmd.add_argument(
        "--at-event",
        type=_positive_int,
        default=None,
        help="Inspect book state after exactly N events.",
    )

    # impact
    impact_cmd = subparsers.add_parser(
        "impact",
        help="Simulate VWAP fill price and slippage in basis points for hypothetical order sizes.",
    )
    _add_common_tape_args(impact_cmd)
    impact_cmd.add_argument(
        "--side",
        choices=("buy", "sell", "both"),
        default="buy",
        help="Aggressor side to simulate (default: buy).",
    )
    impact_cmd.add_argument(
        "--sizes",
        required=True,
        help="Comma-separated positive Decimal quantities to evaluate (e.g. 1,5,10,25).",
    )
    impact_cmd.add_argument(
        "--at-event",
        type=_positive_int,
        default=None,
        help="Replay up to N events before evaluating market impact.",
    )
    impact_cmd.add_argument(
        "--breakdown",
        action="store_true",
        help="Show per-level price slices consumed for each simulated order size.",
    )

    # validate
    validate_cmd = subparsers.add_parser(
        "validate",
        help="Validate a JSONL or CSV event tape schema without executing matches.",
    )
    _add_common_tape_args(validate_cmd)

    return parser


def _cmd_replay(args: argparse.Namespace) -> int:
    events = load_events(
        args.tape,
        fmt=args.format,
        symbol_filter=args.symbol,
        default_symbol=args.symbol or "DEFAULT",
    )
    book, reports, periodic_snapshots = replay_events(
        events,
        symbol=args.symbol,
        depth=args.depth,
        imbalance_levels=args.imbalance_levels,
        snapshot_every=args.snapshot_every,
        max_events=args.at_event,
    )
    metrics = compute_book_metrics(book, imbalance_levels=args.imbalance_levels)
    trade_summary = compute_trade_summary(book.trades)
    final_snapshot = book.snapshot(depth=args.depth)

    status_counts: dict[str, int] = {}
    for report in reports:
        key = report.status.value
        status_counts[key] = status_counts.get(key, 0) + 1

    if args.trades_out:
        write_trades(book.trades, args.trades_out)
    if args.snapshots_out:
        to_write = periodic_snapshots if periodic_snapshots else [final_snapshot]
        write_snapshots(to_write, args.snapshots_out)

    if args.json:
        payload: dict[str, Any] = {
            "symbol": book.symbol,
            "events_processed": len(reports),
            "status_counts": status_counts,
            "trade_summary": trade_summary.to_dict(),
            "metrics": metrics.to_dict(),
            "l2_snapshot": final_snapshot.to_dict(),
        }
        if args.trades:
            payload["trades"] = [t.to_dict() for t in book.trades]
        if periodic_snapshots:
            payload["snapshots"] = [snap.to_dict() for snap in periodic_snapshots]
        print(to_json(payload))
    else:
        print(
            format_replay_text(
                events_processed=len(reports),
                status_counts=status_counts,
                metrics=metrics,
                trade_summary=trade_summary,
                snapshot=final_snapshot,
                trades=book.trades if args.trades else None,
                periodic_snapshot_count=len(periodic_snapshots),
            )
        )
    return 0


def _cmd_book(args: argparse.Namespace) -> int:
    events = load_events(
        args.tape,
        fmt=args.format,
        symbol_filter=args.symbol,
        default_symbol=args.symbol or "DEFAULT",
    )
    book, _, _ = replay_events(
        events,
        symbol=args.symbol,
        depth=args.depth,
        imbalance_levels=args.imbalance_levels,
        max_events=args.at_event,
    )
    metrics = compute_book_metrics(book, imbalance_levels=args.imbalance_levels)
    snapshot = book.snapshot(depth=args.depth)

    if args.json:
        payload = {
            "metrics": metrics.to_dict(),
            "l2_snapshot": snapshot.to_dict(),
        }
        print(to_json(payload))
    else:
        print(format_metrics_block(metrics))
        print()
        print(format_l2_ladder(snapshot, metrics=metrics))
    return 0


def _cmd_impact(args: argparse.Namespace) -> int:
    sizes = _parse_sizes(args.sizes)
    events = load_events(
        args.tape,
        fmt=args.format,
        symbol_filter=args.symbol,
        default_symbol=args.symbol or "DEFAULT",
    )
    book, _, _ = replay_events(
        events,
        symbol=args.symbol,
        max_events=args.at_event,
    )
    metrics = compute_book_metrics(book)

    sides = [Side.BUY, Side.SELL] if args.side == "both" else [Side.parse(args.side)]
    estimates = []
    for side in sides:
        estimates.extend(simulate_impact_curve(book, side, sizes))

    if args.json:
        payload = {
            "symbol": book.symbol,
            "sequence": book.sequence,
            "metrics": metrics.to_dict(),
            "estimates": [est.to_dict(include_fills=args.breakdown) for est in estimates],
        }
        print(to_json(payload))
    else:
        print(f"Market Impact Simulation [{book.symbol}] (seq={book.sequence})")
        print(
            f"Top of Book: bid={metrics.to_dict()['best_bid'] or '-'} / "
            f"ask={metrics.to_dict()['best_ask'] or '-'} / "
            f"mid={metrics.to_dict()['mid_price'] or '-'}"
        )
        print()
        print(format_impact_table(estimates, show_breakdown=args.breakdown))
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    events = load_events(
        args.tape,
        fmt=args.format,
        symbol_filter=args.symbol,
        default_symbol=args.symbol or "DEFAULT",
    )
    summary = summarize_tape_events(events)
    if args.json:
        print(to_json(summary))
    else:
        counts = ", ".join(f"{k}={v}" for k, v in sorted(summary["event_types"].items())) or "none"
        symbols = ", ".join(summary["symbols"]) if summary["symbols"] else "-"
        print(f"Valid tape: {summary['event_count']} events ({counts})")
        print(f"Symbols   : {symbols}")
        if summary["first_timestamp"] or summary["last_timestamp"]:
            print(f"Time span : {summary['first_timestamp']} -> {summary['last_timestamp']}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit status."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "replay":
            return _cmd_replay(args)
        if args.command == "book":
            return _cmd_book(args)
        if args.command == "impact":
            return _cmd_impact(args)
        if args.command == "validate":
            return _cmd_validate(args)
        parser.error(f"Unknown command: {args.command}")
    except FileNotFoundError as exc:
        print(f"Error: file not found: {exc.filename or args.tape}", file=sys.stderr)
        return 2
    except (OrderBookError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
