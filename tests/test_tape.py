"""Tests for JSONL and CSV tape parsing, error reporting, and output writers."""

from __future__ import annotations

import io
import json
from decimal import Decimal
from pathlib import Path

import pytest

from orderbook_sim.engine import OrderBook
from orderbook_sim.models import OrderType, Side, TapeParseError
from orderbook_sim.tape import (
    detect_format,
    iter_events_from_stream,
    load_events,
    write_snapshots,
    write_trades,
)


def test_load_jsonl_tape_and_symbol_filtering(tmp_path: Path) -> None:
    tape = tmp_path / "events.jsonl"
    tape.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "ts": "2026-01-01T00:00:01Z",
                        "symbol": "BTC-USD",
                        "type": "limit",
                        "id": "o1",
                        "side": "bid",
                        "price": "50000.25",
                        "size": "1.5",
                    }
                ),
                json.dumps(
                    {
                        "timestamp": "2026-01-01T00:00:02Z",
                        "symbol": "ETH-USD",
                        "event_type": "limit",
                        "order_id": "o2",
                        "side": "sell",
                        "price": "3000",
                        "qty": "2",
                    }
                ),
                json.dumps(
                    {
                        "timestamp": "2026-01-01T00:00:03Z",
                        "symbol": "BTC-USD",
                        "event_type": "cancel",
                        "order_id": "o1",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    all_events = load_events(tape)
    assert len(all_events) == 3
    assert all_events[0].side is Side.BUY
    assert all_events[0].price == Decimal("50000.25")
    assert all_events[2].event_type is OrderType.CANCEL

    btc_only = load_events(tape, symbol_filter="BTC-USD")
    assert [e.order_id for e in btc_only] == ["o1", "o1"]


def test_load_csv_tape_auto_detection(tmp_path: Path) -> None:
    tape = tmp_path / "orders.csv"
    tape.write_text(
        "timestamp,symbol,event_type,order_id,side,price,qty\n"
        "t1,BTC-USD,limit,b1,buy,100.10,2.5\n"
        "t2,BTC-USD,market,m1,sell,,1.0\n"
        "t3,BTC-USD,cancel,b1,,,\n",
        encoding="utf-8",
    )

    events = load_events(tape)
    assert len(events) == 3
    assert events[0].event_type is OrderType.LIMIT
    assert events[1].event_type is OrderType.MARKET
    assert events[1].price is None
    assert events[2].event_type is OrderType.CANCEL


def test_stream_auto_detects_format_without_filename() -> None:
    jsonl_stream = io.StringIO(
        '{"event_type":"limit","order_id":"1","side":"buy","price":"10","qty":"1"}\n'
    )
    events = list(iter_events_from_stream(jsonl_stream, fmt="auto"))
    assert len(events) == 1
    assert detect_format(None, "timestamp,event_type,order_id") == "csv"


def test_malformed_jsonl_reports_line_number(tmp_path: Path) -> None:
    tape = tmp_path / "bad.jsonl"
    tape.write_text(
        '{"event_type":"limit","order_id":"1","side":"buy","price":"10","qty":"1"}\n'
        "{not valid json}\n",
        encoding="utf-8",
    )
    with pytest.raises(TapeParseError) as exc_info:
        load_events(tape)
    assert exc_info.value.line_number == 2
    assert "Line 2" in str(exc_info.value)


def test_invalid_schema_in_csv_reports_line_number(tmp_path: Path) -> None:
    tape = tmp_path / "bad.csv"
    tape.write_text(
        "event_type,order_id,side,price,qty\nlimit,o1,buy,100,1\nlimit,o2,buy,-5,1\n",
        encoding="utf-8",
    )
    with pytest.raises(TapeParseError) as exc_info:
        load_events(tape)
    assert exc_info.value.line_number == 3


def test_write_trades_and_snapshots(tmp_path: Path) -> None:
    book = OrderBook("BTC-USD")
    events = list(
        iter_events_from_stream(
            io.StringIO(
                '{"timestamp":"t1","event_type":"limit","order_id":"a1","side":"sell","price":"100","qty":"2"}\n'
                '{"timestamp":"t2","event_type":"market","order_id":"m1","side":"buy","qty":"1.5"}\n'
            ),
            fmt="jsonl",
        )
    )
    for ev in events:
        book.process_event(ev)

    trades_jsonl = tmp_path / "trades.jsonl"
    trades_csv = tmp_path / "trades.csv"
    snaps_jsonl = tmp_path / "snaps.jsonl"

    write_trades(book.trades, trades_jsonl)
    write_trades(book.trades, trades_csv)
    write_snapshots([book.snapshot(depth=5)], snaps_jsonl)

    t_obj = json.loads(trades_jsonl.read_text(encoding="utf-8").strip())
    assert t_obj["price"] == "100"
    assert t_obj["qty"] == "1.5"
    assert "trade_id,timestamp,symbol" in trades_csv.read_text(encoding="utf-8")

    s_obj = json.loads(snaps_jsonl.read_text(encoding="utf-8").strip())
    assert s_obj["asks"] == [{"price": "100", "qty": "0.5", "order_count": 1}]
