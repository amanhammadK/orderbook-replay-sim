"""End-to-end CLI tests for replay, book, impact, and validate subcommands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from orderbook_sim.cli import main

SAMPLE_TAPE = Path(__file__).resolve().parents[1] / "examples" / "btc_usd.jsonl"


def test_cli_replay_json_and_export_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    trades_out = tmp_path / "trades.csv"
    snaps_out = tmp_path / "snapshots.jsonl"

    code = main(
        [
            "replay",
            str(SAMPLE_TAPE),
            "--snapshot-every",
            "5",
            "--trades",
            "--trades-out",
            str(trades_out),
            "--snapshots-out",
            str(snaps_out),
            "--json",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["symbol"] == "BTC-USD"
    assert payload["events_processed"] == 15
    assert payload["trade_summary"]["trade_count"] > 0
    assert len(payload["trades"]) == payload["trade_summary"]["trade_count"]
    assert len(payload["snapshots"]) == 3
    assert trades_out.exists()
    assert snaps_out.exists()


def test_cli_replay_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["replay", str(SAMPLE_TAPE), "--trades"])
    assert code == 0
    out = capsys.readouterr().out
    assert "Replay Summary" in out
    assert "L2 Order Book [BTC-USD]" in out
    assert "Trade Tape:" in out


def test_cli_book_at_event_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["book", str(SAMPLE_TAPE), "--at-event", "8", "--depth", "3", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["l2_snapshot"]["sequence"] == 8
    assert payload["metrics"]["best_bid"] == "60000"
    assert payload["metrics"]["best_ask"] == "60010"
    assert payload["metrics"]["spread"] == "10"


def test_cli_impact_both_sides_with_breakdown(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "impact",
            str(SAMPLE_TAPE),
            "--side",
            "both",
            "--sizes",
            "1,3,10",
            "--breakdown",
            "--json",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["estimates"]) == 6
    assert all("fills" in est for est in payload["estimates"])

    # Also verify text output path
    code_text = main(["impact", str(SAMPLE_TAPE), "--side", "buy", "--sizes", "1,5", "--breakdown"])
    assert code_text == 0
    out = capsys.readouterr().out
    assert "SLIP_BEST_BPS" in out
    assert "Breakdown: BUY 5" in out


def test_cli_validate_and_error_exit_codes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["validate", str(SAMPLE_TAPE), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is True
    assert payload["event_count"] == 15
    assert payload["symbols"] == ["BTC-USD"]

    # Missing file returns exit code 2
    missing_code = main(["validate", str(tmp_path / "does_not_exist.jsonl")])
    assert missing_code == 2
    assert "file not found" in capsys.readouterr().err.lower()

    # Malformed tape returns exit code 1
    bad_file = tmp_path / "broken.jsonl"
    bad_file.write_text('{"event_type":"unknown","order_id":"x"}\n', encoding="utf-8")
    bad_code = main(["validate", str(bad_file)])
    assert bad_code == 1
    assert "Line 1" in capsys.readouterr().err
