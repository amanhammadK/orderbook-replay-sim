"""JSONL and CSV event tape parsing and trade/snapshot serialization."""

from __future__ import annotations

import csv
import io
import json
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from orderbook_sim.models import (
    L2Snapshot,
    OrderEvent,
    OrderType,
    OrderValidationError,
    Side,
    TapeParseError,
    Trade,
    format_decimal,
    parse_decimal,
)

VALID_FORMATS = {"auto", "jsonl", "csv"}


def detect_format(path: str | Path | None, sample_line: str = "") -> str:
    """Infer tape format ('jsonl' or 'csv') from file suffix or first non-empty line."""
    if path is not None and str(path) != "-":
        suffix = Path(path).suffix.lower()
        if suffix in {".jsonl", ".ndjson", ".json"}:
            return "jsonl"
        if suffix == ".csv":
            return "csv"

    stripped = sample_line.lstrip()
    if stripped.startswith("{"):
        return "jsonl"
    if stripped:
        return "csv"
    return "jsonl"


def _first_present(record: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in record:
            value = record[key]
            if value is not None and (not isinstance(value, str) or value.strip() != ""):
                return value
    return None


def parse_event_record(
    record: Mapping[str, Any],
    *,
    line_number: int | None = None,
    default_symbol: str = "DEFAULT",
) -> OrderEvent:
    """Validate and convert a raw dict/CSV row into a normalized OrderEvent."""
    if not isinstance(record, Mapping):
        raise TapeParseError("Event record must be a JSON object or CSV row", line_number)

    # Normalize keys for case-insensitive matching.
    normalized = {str(k).strip().lower(): v for k, v in record.items() if k is not None}

    raw_type = _first_present(normalized, "event_type", "type", "action")
    if raw_type is None:
        raise TapeParseError("Missing required field 'event_type' (or 'type')", line_number)

    raw_order_id = _first_present(normalized, "order_id", "id")
    if raw_order_id is None:
        raise TapeParseError("Missing required field 'order_id' (or 'id')", line_number)
    order_id = str(raw_order_id).strip()

    raw_timestamp = _first_present(normalized, "timestamp", "ts", "time")
    timestamp = str(raw_timestamp).strip() if raw_timestamp is not None else ""

    raw_symbol = _first_present(normalized, "symbol", "instrument", "pair")
    symbol = str(raw_symbol).strip() if raw_symbol is not None else default_symbol

    try:
        event_type = OrderType.parse(str(raw_type))
        if event_type is OrderType.CANCEL:
            return OrderEvent(
                event_type=event_type,
                order_id=order_id,
                timestamp=timestamp,
                symbol=symbol,
            )

        raw_side = _first_present(normalized, "side")
        if raw_side is None:
            raise OrderValidationError(
                f"Missing required field 'side' for {event_type.value!r} order"
            )
        side = Side.parse(str(raw_side))

        raw_qty = _first_present(normalized, "qty", "quantity", "size")
        if raw_qty is None:
            raise OrderValidationError(
                f"Missing required field 'qty' for {event_type.value!r} order"
            )
        qty = parse_decimal(raw_qty, "qty")

        raw_price = _first_present(normalized, "price")
        price = parse_decimal(raw_price, "price") if raw_price is not None else None

        return OrderEvent(
            event_type=event_type,
            order_id=order_id,
            timestamp=timestamp,
            side=side,
            price=price,
            qty=qty,
            symbol=symbol,
        )
    except OrderValidationError as exc:
        raise TapeParseError(str(exc), line_number) from exc


def iter_events_from_stream(
    stream: TextIO,
    *,
    fmt: str = "auto",
    source_path: str | Path | None = None,
    symbol_filter: str | None = None,
    default_symbol: str = "DEFAULT",
) -> Iterator[OrderEvent]:
    """Stream normalized OrderEvent instances from an open text stream."""
    fmt_clean = fmt.strip().lower()
    if fmt_clean not in VALID_FORMATS:
        raise TapeParseError(f"Unsupported tape format {fmt!r} (expected one of: auto, jsonl, csv)")

    lines = stream.readlines()
    first_non_empty = next((line for line in lines if line.strip()), "")
    resolved_fmt = detect_format(source_path, first_non_empty) if fmt_clean == "auto" else fmt_clean

    if resolved_fmt == "jsonl":
        for line_no, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise TapeParseError(f"Malformed JSON: {exc.msg}", line_no) from exc
            if not isinstance(payload, dict):
                raise TapeParseError("Expected a JSON object per line", line_no)
            event = parse_event_record(
                payload,
                line_number=line_no,
                default_symbol=default_symbol,
            )
            if symbol_filter and event.symbol != symbol_filter:
                continue
            yield event
        return

    # CSV parsing
    if not first_non_empty:
        return

    reader = csv.DictReader(io.StringIO("".join(lines)))
    if not reader.fieldnames:
        raise TapeParseError("CSV tape is missing a header row", 1)

    for line_no, row in enumerate(reader, start=2):
        if None in row and row[None]:
            raise TapeParseError("CSV row has more columns than header", line_no)
        if not any(v is not None and v.strip() != "" for v in row.values()):
            continue
        event = parse_event_record(
            row,
            line_number=line_no,
            default_symbol=default_symbol,
        )
        if symbol_filter and event.symbol != symbol_filter:
            continue
        yield event


def load_events(
    path: str | Path,
    *,
    fmt: str = "auto",
    symbol_filter: str | None = None,
    default_symbol: str = "DEFAULT",
) -> list[OrderEvent]:
    """Load all normalized OrderEvents from a file path or '-' (stdin)."""
    if str(path) == "-":
        return list(
            iter_events_from_stream(
                sys.stdin,
                fmt=fmt,
                source_path=None,
                symbol_filter=symbol_filter,
                default_symbol=default_symbol,
            )
        )

    file_path = Path(path)
    with file_path.open("r", encoding="utf-8", newline="") as handle:
        return list(
            iter_events_from_stream(
                handle,
                fmt=fmt,
                source_path=file_path,
                symbol_filter=symbol_filter,
                default_symbol=default_symbol,
            )
        )


def write_trades(trades: Sequence[Trade], output_path: str | Path) -> None:
    """Write a trade tape to JSONL or CSV based on output file suffix."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".csv":
        fieldnames = [
            "trade_id",
            "timestamp",
            "symbol",
            "price",
            "qty",
            "notional",
            "aggressor_side",
            "taker_order_id",
            "maker_order_id",
        ]
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for trade in trades:
                writer.writerow(trade.to_dict())
        return

    with path.open("w", encoding="utf-8") as handle:
        for trade in trades:
            handle.write(json.dumps(trade.to_dict(), sort_keys=False) + "\n")


def write_snapshots(snapshots: Iterable[L2Snapshot], output_path: str | Path) -> None:
    """Write L2 order book snapshots as newline-delimited JSON."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for snap in snapshots:
            handle.write(json.dumps(snap.to_dict(), sort_keys=False) + "\n")


def summarize_tape_events(events: Sequence[OrderEvent]) -> dict[str, Any]:
    """Return structural statistics for a validated event tape."""
    type_counts: dict[str, int] = {}
    symbols: set[str] = set()
    first_ts = ""
    last_ts = ""

    for event in events:
        key = event.event_type.value
        type_counts[key] = type_counts.get(key, 0) + 1
        symbols.add(event.symbol)
        if event.timestamp:
            if not first_ts:
                first_ts = event.timestamp
            last_ts = event.timestamp

    return {
        "valid": True,
        "event_count": len(events),
        "symbols": sorted(symbols),
        "event_types": type_counts,
        "first_timestamp": first_ts or None,
        "last_timestamp": last_ts or None,
    }


__all__ = [
    "detect_format",
    "iter_events_from_stream",
    "load_events",
    "parse_event_record",
    "summarize_tape_events",
    "write_snapshots",
    "write_trades",
    "format_decimal",
]
