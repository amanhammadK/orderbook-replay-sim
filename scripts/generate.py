import json, random, os, math
from pathlib import Path
from datetime import datetime, timedelta

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

def gen_crypto(n=2000):
    random.seed(42)
    cryptos = [
        {"symbol": "BTC", "name": "Bitcoin", "base_price": 42000, "vol": 0.03},
        {"symbol": "ETH", "name": "Ethereum", "base_price": 2500, "vol": 0.04},
        {"symbol": "SOL", "name": "Solana", "base_price": 100, "vol": 0.06},
        {"symbol": "ADA", "name": "Cardano", "base_price": 0.55, "vol": 0.05},
        {"symbol": "DOGE", "name": "Dogecoin", "base_price": 0.08, "vol": 0.08},
        {"symbol": "XRP", "name": "Ripple", "base_price": 0.62, "vol": 0.05},
        {"symbol": "DOT", "name": "Polkadot", "base_price": 7.5, "vol": 0.05},
        {"symbol": "AVAX", "name": "Avalanche", "base_price": 35, "vol": 0.06},
    ]
    out = []
    base_time = datetime(2024, 1, 1, 0, 0, 0)
    for crypto in cryptos:
        price = crypto["base_price"]
        vol = crypto["vol"]
        for hour in range(n // len(cryptos)):
            t = base_time + timedelta(hours=hour)
            hourly_return = random.gauss(0.0001, vol)
            price *= (1 + hourly_return)
            price = max(price * 0.1, price)
            open_p = round(price * (1 + random.gauss(0, 0.005)), 2)
            high = round(max(open_p, price) * (1 + abs(random.gauss(0, 0.01))), 2)
            low = round(min(open_p, price) * (1 - abs(random.gauss(0, 0.01))), 2)
            close = round(price, 2)
            volume = round(random.lognormvariate(18, 1.5), 2)
            market_cap = round(close * random.uniform(1e7, 1e12), 0)
            fear_greed = max(0, min(100, int(50 + random.gauss(0, 25))))
            out.append({
                "id": f"{crypto['symbol']}_{t.strftime('%Y%m%d_%H')}",
                "symbol": crypto["symbol"],
                "name": crypto["name"],
                "timestamp": t.isoformat(),
                "open": open_p,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "market_cap": market_cap,
                "price_change_24h": round(random.gauss(0, vol * 100), 2),
                "price_change_7d": round(random.gauss(0, vol * 200), 2),
                "circulating_supply": round(random.uniform(1e6, 1e10), 0),
                "max_supply": round(random.uniform(1e8, 1e11), 0) if random.random() < 0.7 else None,
                "ath": round(close * random.uniform(1.5, 5.0), 2),
                "fear_greed_index": fear_greed,
            })
    return out[:n]

def main():
    data = gen_crypto()
    DATA_DIR.mkdir(exist_ok=True)
    out = DATA_DIR / "dataset.json"
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(f"Generated {len(data)} crypto price records")
    print(f"Saved to {out}")

if __name__ == "__main__":
    main()
