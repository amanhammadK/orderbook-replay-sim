import json, random, os, math
from pathlib import Path
from datetime import datetime, timedelta

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

def gen_crypto(n=2000):
    random.seed(42)
    cryptos = [
        {"symbol": "BTC", "name": "Bitcoin", "base_price": 42000, "vol": 0.03, "cap_base": 8e11},
        {"symbol": "ETH", "name": "Ethereum", "base_price": 2500, "vol": 0.04, "cap_base": 3e11},
        {"symbol": "SOL", "name": "Solana", "base_price": 100, "vol": 0.06, "cap_base": 4e10},
        {"symbol": "ADA", "name": "Cardano", "base_price": 0.55, "vol": 0.05, "cap_base": 2e10},
        {"symbol": "DOGE", "name": "Dogecoin", "base_price": 0.08, "vol": 0.08, "cap_base": 1e10},
        {"symbol": "XRP", "name": "Ripple", "base_price": 0.62, "vol": 0.05, "cap_base": 3e10},
        {"symbol": "DOT", "name": "Polkadot", "base_price": 7.5, "vol": 0.05, "cap_base": 1e10},
        {"symbol": "AVAX", "name": "Avalanche", "base_price": 35, "vol": 0.06, "cap_base": 1.2e10},
    ]
    btc_base = cryptos[0]["base_price"]
    out = []
    base_time = datetime(2024, 1, 1, 0, 0, 0)
    fear_greed = 50
    for hour_idx in range(n // len(cryptos)):
        t = base_time + timedelta(hours=hour_idx)
        btc_change = random.gauss(0.0001, 0.03)
        fear_greed = max(0, min(100, int(fear_greed + random.gauss(0, 3) + btc_change * 100)))
        is_weekend = t.weekday() >= 5
        hour = t.hour
        night_vol = 1.3 if hour < 6 or hour > 22 else 1.0
        weekend_vol = 1.2 if is_weekend else 1.0
        month = t.month
        seasonal = 0.001 * math.sin(2 * math.pi * (month - 1) / 12)
        for crypto in cryptos:
            price = crypto["base_price"]
            vol = crypto["vol"] * night_vol * weekend_vol
            hourly_return = random.gauss(0.0001 + seasonal, vol)
            if fear_greed > 70:
                hourly_return += 0.0005
            elif fear_greed < 30:
                hourly_return -= 0.0005
            price *= (1 + hourly_return)
            price = max(price * 0.1, price)
            open_p = round(price * (1 + random.gauss(0, 0.005)), 2)
            high = round(max(open_p, price) * (1 + abs(random.gauss(0, 0.01))), 2)
            low = round(min(open_p, price) * (1 - abs(random.gauss(0, 0.01))), 2)
            close = round(price, 2)
            avg_vol = crypto["cap_base"] * 0.001
            volume = round(random.lognormvariate(math.log(avg_vol), 1.0) * (1 + abs(hourly_return) * 50), 2)
            btc_corr = 0.8 if crypto["symbol"] != "BTC" else 1.0
            btc_price = cryptos[0]["base_price"]
            market_cap = round(close * random.uniform(crypto["cap_base"] / price * 0.9, crypto["cap_base"] / price * 1.1), 0)
            price_change_24h = round(random.gauss(0, crypto["vol"] * 100), 2)
            price_change_7d = round(random.gauss(0, crypto["vol"] * 200), 2)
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
                "price_change_24h": price_change_24h,
                "price_change_7d": price_change_7d,
                "circulating_supply": round(random.uniform(1e6, 1e10), 0),
                "max_supply": round(random.uniform(1e8, 1e11), 0) if random.random() < 0.7 else None,
                "ath": round(close * random.uniform(1.5, 5.0), 2),
                "fear_greed_index": fear_greed,
                "volatility": round(vol * 100, 4),
                "hour_of_day": t.hour,
                "day_of_week": t.strftime("%A"),
                "is_weekend": is_weekend,
                "btc_correlation": round(btc_corr * random.uniform(0.6, 1.0), 3),
                "volume_usd": round(volume * close, 2),
                "price_range": round(high - low, 4),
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
