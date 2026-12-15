# orderbook-replay-sim

Deterministic exact-Decimal price-time priority limit order book (LOB) matching engine and market-impact slippage simulator CLI, built on the Python 3.10+ standard library with zero runtime dependencies.

## Features

- Exact `decimal.Decimal` arithmetic across prices, quantities, notionals, spreads, mid-prices, microprices, VWAP, order-book imbalance, and slippage in basis points (no binary float drift).
- Strict price-time priority (FIFO) matching at resting maker prices for `limit` (GTC), `market`, `ioc` (Immediate-Or-Cancel), `fok` (atomic Fill-Or-Kill), and `cancel` events.
- Streaming JSONL and CSV event tape parser with line-numbered validation errors and stdin (`-`) support.
- Non-mutating market-impact simulator (`impact`) that walks contra-side liquidity across hypothetical order sizes and reports VWAP, slippage vs best quote, slippage vs mid-price, worst price touched, and per-level fill slices.
- Full trade tape export (`.jsonl` or `.csv`) and periodic L2 depth snapshots (`.jsonl`).

## Architecture

```text
+-----------------------+      +-----------------------------+      +-------------------------+
| Event Tape            |      | OrderBook Matching Engine   |      | Analytics & Formatters  |
| JSONL / CSV / stdin   | ---> | - Bids (desc) / Asks (asc)  | ---> | - Spread, Mid, Micro    |
| tape.py               |      | - FIFO queues per price     |      | - Top-k Imbalance       |
| (schema + Decimal)    |      | - limit/market/ioc/fok/cncl |      | - Trade VWAP & Range    |
+-----------------------+      +-----------------------------+      | - Non-mutating Impact   |
                                              |                     | - ASCII Tables / JSON   |
                                              v                     +-------------------------+
                                 Trade Tape + L2 Snapshots
                                 (.jsonl / .csv / stdout)
```

## Installation

Install directly from GitHub:

```bash
pip install git+https://github.com/amanhammadK/orderbook-replay-sim.git
```

Or install in editable mode for local development:

```bash
git clone https://github.com/amanhammadK/orderbook-replay-sim.git
cd orderbook-replay-sim
pip install -e ".[dev]"
```

The CLI installs as `orderbook-sim` and can also be invoked as `python -m orderbook_sim`.

## Quick Start

### Replay an event tape with trade tape and L2 book state

```bash
orderbook-sim replay examples/btc_usd.jsonl --trades
```

Sample output:

```text
Replay Summary
--------------
Events        : 15 (cancelled=1, filled=2, killed=1, open=10, partially_filled_cancelled=1)
Trades        : 6
Volume        : 8.5
Notional      : 510060
VWAP          : 60007.058824
Range (L / H) : 60000 / 60020
Last Price    : 60020

Book State
----------
Symbol        : BTC-USD
Best Bid      : 60005 x 3
Best Ask      : 60015 x 2.5
Spread        : 10 (1.67 bps)
Mid Price     : 60010
Microprice    : 60010.454545
Imbalance     : -0.0270 (top 5: bid=9, ask=9.5)
Open Orders   : 5 (2 bid levels / 3 ask levels)

L2 Order Book [BTC-USD] (seq=15, ts=2026-06-30T12:00:00.040Z)
SIDE      PRICE        QTY  CUM_QTY  ORDERS
----  ---------  ---------  -------  ------
ASK       60050          5      9.5       1
ASK       60020          2      4.5       1
ASK       60015        2.5      2.5       1
---   spread=10  mid=60010      ---     ---
BID       60005          3        3       1
BID       59980          6        9       1

Trade Tape:
ID  TIMESTAMP                 SIDE  PRICE  QTY  NOTIONAL  TAKER  MAKER
--  ------------------------  ----  -----  ---  --------  -----  -----
 1  2026-06-30T12:00:00.010Z  BUY   60010    2    120020  m1     a1
 2  2026-06-30T12:00:00.010Z  BUY   60010  0.5     30005  m1     a4
 3  2026-06-30T12:00:00.015Z  SELL  60000  2.5    150000  i1     b1
 4  2026-06-30T12:00:00.015Z  SELL  60000  1.5     90000  i1     b4
 5  2026-06-30T12:00:00.030Z  BUY   60010  0.5     30005  f2     a4
 6  2026-06-30T12:00:00.030Z  BUY   60020  1.5     90030  f2     a2
```

### Estimate market impact and slippage in basis points

```bash
orderbook-sim impact examples/btc_usd.jsonl --side both --sizes 1,3,5,10
```

Sample output:

```text
Market Impact Simulation [BTC-USD] (seq=15)
Top of Book: bid=60005 / ask=60015 / mid=60010

SIDE  REQ_QTY  FILLED  STATUS   LVLS   BEST  WORST          VWAP  SLIP_BEST_BPS  SLIP_MID_BPS  IMPACT_BPS
----  -------  ------  -------  ----  -----  -----  ------------  -------------  ------------  ----------
BUY         1       1  FULL        1  60015  60015  60015.000000           0.00          0.83        0.00
BUY         3       3  FULL        2  60015  60020  60015.833333           0.14          0.97        0.83
BUY         5       5  FULL        3  60015  60050  60020.500000           0.92          1.75        5.83
BUY        10     9.5  PARTIAL     3  60015  60050  60034.473684           3.24          4.08        5.83
SELL        1       1  FULL        1  60005  60005  60005.000000           0.00          0.83        0.00
SELL        3       3  FULL        1  60005  60005  60005.000000           0.00          0.83        0.00
SELL        5       5  FULL        2  60005  59980  59995.000000           1.67          2.50        4.17
SELL       10       9  PARTIAL     2  60005  59980  59988.333333           2.78          3.61        4.17
```

### Inspect historical book state and export JSON

```bash
orderbook-sim book examples/btc_usd.jsonl --at-event 8 --depth 5 --json
orderbook-sim replay examples/btc_usd.jsonl --snapshot-every 5 --trades-out trades.csv --snapshots-out snaps.jsonl
orderbook-sim validate examples/btc_usd.jsonl
```

## Event Tape Format

Both JSONL and CSV tapes are supported (auto-detected by file extension or content, or forced via `--format jsonl|csv`).

JSONL example:

```json
{"timestamp": "2026-06-30T12:00:00.001Z", "symbol": "BTC-USD", "event_type": "limit", "order_id": "b1", "side": "buy", "price": "60000.00", "qty": "2.5"}
{"timestamp": "2026-06-30T12:00:00.010Z", "symbol": "BTC-USD", "event_type": "market", "order_id": "m1", "side": "buy", "qty": "1.0"}
{"timestamp": "2026-06-30T12:00:00.020Z", "symbol": "BTC-USD", "event_type": "cancel", "order_id": "b1"}
```

CSV example:

```csv
timestamp,symbol,event_type,order_id,side,price,qty
2026-06-30T12:00:00.001Z,BTC-USD,limit,b1,buy,60000.00,2.5
2026-06-30T12:00:00.010Z,BTC-USD,market,m1,buy,,1.0
2026-06-30T12:00:00.020Z,BTC-USD,cancel,b1,,,
```

Field rules:

- `event_type` (alias `type`): `limit`, `market`, `ioc`, `fok`, or `cancel`.
- `order_id` (alias `id`): non-empty string identifying the order.
- `side`: `buy` (`bid`/`b`) or `sell` (`ask`/`s`). Required for all non-cancel events.
- `price`: positive decimal string. Required for `limit`, optional for `ioc`/`fok`, omitted for `market`/`cancel`.
- `qty` (aliases `quantity`, `size`): positive decimal string. Required for all non-cancel events.
- `timestamp` (aliases `ts`, `time`) and `symbol`: optional strings.

## CLI Reference

| Subcommand | Description | Key Flags |
| --- | --- | --- |
| `replay <tape>` | Replay event tape and print summary, book metrics, and L2 depth | `--format`, `--symbol`, `--depth`, `--imbalance-levels`, `--snapshot-every`, `--at-event`, `--trades`, `--trades-out`, `--snapshots-out`, `--json` |
| `book <tape>` | Display L2 depth ladder and top-of-book microstructure metrics | `--format`, `--symbol`, `--depth`, `--imbalance-levels`, `--at-event`, `--json` |
| `impact <tape>` | Estimate VWAP fill price and slippage (bps) for hypothetical order sizes | `--side {buy,sell,both}`, `--sizes S1,S2,...`, `--at-event`, `--breakdown`, `--format`, `--symbol`, `--json` |
| `validate <tape>` | Validate event tape schema without executing matches | `--format`, `--symbol`, `--json` |

Exit codes: `0` on success, `1` on tape validation or runtime error, `2` on CLI argument error or missing file.

## Python API

```python
from decimal import Decimal
from orderbook_sim import OrderBook, OrderEvent, OrderType, Side, compute_book_metrics, simulate_impact

book = OrderBook("BTC-USD")
book.process_event(
    OrderEvent(OrderType.LIMIT, "a1", side=Side.SELL, price=Decimal("60010"), qty=Decimal("2.0"))
)
book.process_event(
    OrderEvent(OrderType.LIMIT, "b1", side=Side.BUY, price=Decimal("60000"), qty=Decimal("3.0"))
)

metrics = compute_book_metrics(book)
impact = simulate_impact(book, Side.BUY, Decimal("1.5"))
print(metrics.spread, impact.vwap, impact.slippage_vs_mid_bps)
```

## Development

```bash
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. See [LICENSE](LICENSE).
