# crypto-prices-dataset

2,000 crypto OHLCV data points with realistic volatility patterns

## Quick Start

```bash
npm install && python scripts/generate.py
cp .env.example .env
# Edit .env with your credentials
npm run dev
```


## Tools

- **query** — Query crypto data by symbol, date, or price
- **stats** — Get price statistics and volatility metrics

## Docker

```bash
docker build -t crypto-prices-dataset .
docker run -p 8080:8080 --env-file .env crypto-prices-dataset
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
