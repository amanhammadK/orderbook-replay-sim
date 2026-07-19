import json, random, os, math
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

        random.seed(13); out=[]; price=42000.0
        for i in range(n):
            ts=f"2024-03-{(i%28)+1:02d}T{(i%24):02d}:00:00Z"; price=round(price*(1+random.uniform(-0.05,0.05)),2)
            out.append({"symbol":"BTC","timestamp":ts,"price_usd":price,"market_cap":int(price*19700000),"volume_24h":random.randint(10000000000,40000000000)})
        return out

import json, random, os, math
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

GENERATORS = {"crypto-prices-dataset": gen_crypto}

def main():
    name = "crypto-prices-dataset"
    func = GENERATORS[name]
    data = func()
    DATA_DIR.mkdir(exist_ok=True)
    out = DATA_DIR / "dataset.json"
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(f"Wrote {len(data)} records to {out}")

if __name__ == "__main__":
    main()
