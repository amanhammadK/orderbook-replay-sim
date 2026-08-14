import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import { dirname, join } from "path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_PATH = join(__dirname, "..", "data", "dataset.json");

export interface DataRecord { [key: string]: any; }

function load(): DataRecord[] {
  try {
    return JSON.parse(readFileSync(DATA_PATH, "utf-8"));
  } catch {
    return [];
  }
}

function numericValues(rows: DataRecord[], field: string): number[] {
  return rows.map((r) => r[field]).filter((v) => typeof v === "number" && !isNaN(v));
}

function mean(vals: number[]): number { return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0; }
function stddev(vals: number[]): number {
  if (vals.length < 2) return 0;
  const m = mean(vals);
  return Math.sqrt(vals.reduce((s, v) => s + (v - m) ** 2, 0) / (vals.length - 1));
}
function percentile(vals: number[], p: number): number {
  if (!vals.length) return 0;
  const s = [...vals].sort((a, b) => a - b);
  const idx = (p / 100) * (s.length - 1);
  const lo = Math.floor(idx), hi = Math.ceil(idx);
  return lo === hi ? s[lo] : s[lo] + (s[hi] - s[lo]) * (idx - lo);
}
function median(vals: number[]): number { return percentile(vals, 50); }
function round(n: number | null | undefined, dp = 4): number | null {
  if (n == null || isNaN(n)) return null;
  return Math.round(n * 10 ** dp) / 10 ** dp;
}
function pearson(x: number[], y: number[]): number {
  const n = Math.min(x.length, y.length);
  if (n < 2) return 0;
  const xs = x.slice(0, n), ys = y.slice(0, n);
  const mx = mean(xs), my = mean(ys);
  let num = 0, dx = 0, dy = 0;
  for (let i = 0; i < n; i++) { num += (xs[i] - mx) * (ys[i] - my); dx += (xs[i] - mx) ** 2; dy += (ys[i] - my) ** 2; }
  return dx && dy ? num / Math.sqrt(dx * dy) : 0;
}
function coinRows(symbol?: string): DataRecord[] {
  const rows = load();
  const filtered = symbol ? rows.filter((r) => r.symbol === symbol) : rows;
  return [...filtered].sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
}
function returns(rows: DataRecord[]): number[] {
  const out: number[] = [];
  for (let i = 1; i < rows.length; i++) {
    const prev = Number(rows[i - 1].close), cur = Number(rows[i].close);
    if (prev > 0 && isFinite(prev) && isFinite(cur)) out.push(cur / prev - 1);
  }
  return out;
}

export interface QueryResult {
  total: number;
  returned: number;
  offset: number;
  records: DataRecord[];
}

export async function query(
  filters: DataRecord = {},
  limit = 25,
  offset = 0,
  sortBy?: string,
  sortDir: "asc" | "desc" = "asc"
): Promise<QueryResult> {
  let rows = load();
  for (const [key, value] of Object.entries(filters)) {
    rows = rows.filter((r) => String(r[key]) === String(value));
  }
  if (sortBy) {
    rows.sort((a, b) => {
      const va = a[sortBy], vb = b[sortBy];
      if (va === vb) return 0;
      const cmp = va < vb ? -1 : 1;
      return sortDir === "asc" ? cmp : -cmp;
    });
  }
  const total = rows.length;
  const records = rows.slice(offset, offset + limit);
  return { total, returned: records.length, offset, records };
}

export async function getRecord(idValue: string, idField = "id"): Promise<DataRecord | null> {
  const rows = load();
  return rows.find((r) => String(r[idField]) === String(idValue)) ?? null;
}

export async function stats(fields?: string[]): Promise<DataRecord> {
  const rows = load();
  const numeric: Record<string, number[]> = {};
  const categorical: Record<string, Record<string, number>> = {};
  for (const r of rows) {
    for (const [k, v] of Object.entries(r)) {
      if (fields && !fields.includes(k)) continue;
      if (typeof v === "number" && !isNaN(v)) {
        (numeric[k] = numeric[k] || []).push(v);
      } else if (typeof v === "string" || typeof v === "boolean") {
        const key = String(v);
        if (!categorical[k]) categorical[k] = {};
        categorical[k][key] = (categorical[k][key] || 0) + 1;
      }
    }
  }
  const numericFields: Record<string, any> = {};
  for (const [k, vals] of Object.entries(numeric)) {
    numericFields[k] = {
      min: round(Math.min(...vals)), max: round(Math.max(...vals)),
      mean: round(mean(vals)), median: round(median(vals)),
      stddev: round(stddev(vals)), p25: round(percentile(vals, 25)),
      p75: round(percentile(vals, 75)), p95: round(percentile(vals, 95)),
    };
  }
  return { count: rows.length, numericFields, categoricalFields: categorical };
}

/* ------------------------- Crypto Analytics ------------------------- */

export async function crossCoinCorrelation(): Promise<DataRecord> {
  const all = load();
  const coins = [...new Set(all.map((r) => r.symbol))].sort();
  const byDate: Record<string, Record<string, number>> = {};
  for (const r of all) {
    (byDate[String(r.timestamp)] = byDate[String(r.timestamp)] || {})[String(r.symbol)] = Number(r.close);
  }
  const dates = Object.keys(byDate).sort();
  const series: Record<string, number[]> = {};
  for (const c of coins) {
    const rets: number[] = [];
    for (let i = 1; i < dates.length; i++) {
      const prev = byDate[dates[i - 1]]?.[c], cur = byDate[dates[i]]?.[c];
      if (typeof prev === "number" && typeof cur === "number" && prev > 0) rets.push(cur / prev - 1);
    }
    series[c] = rets;
  }
  const len = Math.min(...coins.map((c) => series[c].length));
  const matrix: Record<string, Record<string, number | null>> = {};
  const avgCorr: Record<string, number | null> = {};
  for (const a of coins) {
    matrix[a] = {};
    let sum = 0, n = 0;
    for (const b of coins) {
      const c = round(pearson(series[a].slice(-len), series[b].slice(-len)), 3);
      matrix[a][b] = c;
      if (a !== b && c !== null) { sum += c; n++; }
    }
    avgCorr[a] = n ? round(sum / n, 3) : null;
  }
  return {
    coins,
    observations: len,
    matrix,
    averageCorrelationByCoin: avgCorr,
    mostAlignedWithMarket: [...coins].sort((a, b) => (avgCorr[b] ?? 0) - (avgCorr[a] ?? 0)).slice(0, 3),
    leastCorrelated: [...coins].sort((a, b) => (avgCorr[a] ?? 0) - (avgCorr[b] ?? 0)).slice(0, 3),
  };
}

export async function volatilityClustering(symbol?: string, window = 24): Promise<DataRecord> {
  const rows = coinRows(symbol);
  const r = returns(rows);
  if (r.length < window + 5) return { symbol: symbol || "ALL", records: rows.length, note: "insufficient data" };
  const rolling: DataRecord[] = [];
  for (let i = window; i <= r.length; i++) {
    const w = r.slice(i - window, i);
    rolling.push({ timestamp: rows[i]?.timestamp, realizedVolPct: round(stddev(w) * 100, 3) });
  }
  const allVols = rolling.map((x) => Number(x.realizedVolPct));
  const volOfVol = stddev(allVols);
  const squared = r.map((v) => v * v);
  const acf = pearson(squared.slice(0, -1), squared.slice(1));
  const ewmaLambda = 0.94;
  let ewmaVar = r[0] * r[0];
  for (let i = 1; i < r.length; i++) ewmaVar = ewmaLambda * ewmaVar + (1 - ewmaLambda) * r[i] * r[i];
  const highVolThreshold = percentile(allVols, 90);
  const clusters: DataRecord[] = [];
  let current: DataRecord | null = null;
  for (let i = 0; i < allVols.length; i++) {
    const isHigh = allVols[i] >= highVolThreshold;
    if (isHigh && !current) current = { start: rolling[i].timestamp, end: rolling[i].timestamp, length: 1, avgVolPct: allVols[i] };
    else if (isHigh && current) { current.end = rolling[i].timestamp; current.length++; current.avgVolPct = round(Number(current.avgVolPct) + allVols[i], 3); }
    else if (!isHigh && current) { current.avgVolPct = round(Number(current.avgVolPct) / current.length, 3); clusters.push(current); current = null; }
  }
  if (current) { current.avgVolPct = round(Number(current.avgVolPct) / current.length, 3); clusters.push(current); }
  return {
    symbol: symbol || "ALL",
    records: rows.length,
    overallVolPct: round(stddev(r) * 100, 3),
    rollingVolatilityWindow: window,
    volatilityOfVolatilityPct: round(volOfVol, 3),
    volatilityPersistence: round(acf, 3),
    garchEwmaVolPct: round(Math.sqrt(ewmaVar) * 100, 3),
    highVolatilityRegimes: clusters.sort((a, b) => (b.length ?? 0) - (a.length ?? 0)).slice(0, 5),
    highVolRegimeCount: clusters.length,
  };
}

export async function volumeAnalysis(symbol?: string): Promise<DataRecord> {
  const rows = coinRows(symbol);
  const volumes = numericValues(rows, "volume");
  if (!volumes.length) return { symbol: symbol || "ALL", records: rows.length };
  const m = mean(volumes), s = stddev(volumes);
  const spikes = rows.map((r, i) => {
    const v = Number(r.volume);
    const z = s > 0 ? (v - m) / s : 0;
    return { timestamp: r.timestamp, volume: v, zscore: round(z, 2), isSpike: z > 2 };
  });
  const byCoin: Record<string, number[]> = {};
  for (const r of load()) (byCoin[String(r.symbol)] = byCoin[String(r.symbol)] || []).push(Number(r.volume));
  const coinStats: DataRecord = {};
  for (const [c, vals] of Object.entries(byCoin)) {
    coinStats[c] = { meanVolume: round(mean(vals), 0), medianVolume: round(median(vals), 0), p95Volume: round(percentile(vals, 95), 0) };
  }
  const hourProfile: Record<string, number[]> = {};
  for (const r of rows) {
    const h = new Date(r.timestamp).getHours();
    (hourProfile[`${h}`] = hourProfile[`${h}`] || []).push(Number(r.volume));
  }
  const volPriceCorr = pearson(rows.map((r) => Number(r.volume)), rows.map((r) => Number(r.close)));
  const volumeUsd = numericValues(rows, "volume_usd");
  return {
    symbol: symbol || "ALL",
    records: rows.length,
    volumeDistribution: { mean: round(m, 0), median: round(median(volumes), 0), p90: round(percentile(volumes, 90), 0), max: round(Math.max(...volumes), 0) },
    volumeSpikes: spikes.filter((x) => x.isSpike),
    volumeSpikeCount: spikes.filter((x) => x.isSpike).length,
    volumePriceCorrelation: round(volPriceCorr, 3),
    volumeUsdMean: volumeUsd.length ? round(mean(volumeUsd), 0) : null,
    byCoin: coinStats,
    hourlyVolumeProfile: Object.entries(hourProfile).sort((a, b) => Number(a[0]) - Number(b[0])).map(([h, vals]) => ({ hour: Number(h), meanVolume: round(mean(vals), 0) })),
  };
}

export async function whaleMovementDetection(symbol?: string, zThreshold = 2.5): Promise<DataRecord> {
  const rows = coinRows(symbol);
  const volumes = numericValues(rows, "volume");
  const closes = numericValues(rows, "close");
  const vMean = mean(volumes), vSd = stddev(volumes);
  const returnRows = returns(rows);
  const retMean = mean(returnRows), retSd = stddev(returnRows);
  const events: DataRecord[] = [];
  for (let i = 0; i < rows.length; i++) {
    const v = Number(rows[i].volume);
    const vZ = vSd > 0 ? (v - vMean) / vSd : 0;
    const rt = i > 0 ? Number(closes[i]) / Number(closes[i - 1]) - 1 : 0;
    const rZ = retSd > 0 ? (rt - retMean) / retSd : 0;
    if (vZ > zThreshold || Math.abs(rZ) > 3) {
      events.push({
        timestamp: rows[i].timestamp,
        symbol: rows[i].symbol,
        volume: round(v, 0),
        volumeZscore: round(vZ, 2),
        close: round(Number(rows[i].close), 4),
        returnPct: round(rt * 100, 3),
        returnZscore: round(rZ, 2),
        eventType: vZ > zThreshold && Math.abs(rZ) > 3 ? "whale_accumulation_or_dump" : vZ > zThreshold ? "large_volume_move" : "price_shock",
        direction: rt > 0 ? "buy_pressure" : "sell_pressure",
      });
    }
  }
  const byCoin: Record<string, number> = {};
  for (const e of events) byCoin[String(e.symbol)] = (byCoin[String(e.symbol)] || 0) + 1;
  const cumulative: DataRecord[] = [];
  let idx = 0;
  for (const e of events) {
    idx++;
    cumulative.push({ timestamp: e.timestamp, eventIndex: idx, cumulative: idx });
  }
  return {
    symbol: symbol || "ALL",
    threshold: zThreshold,
    totalRecords: rows.length,
    whaleEventCount: events.length,
    eventsByCoin: Object.entries(byCoin).sort((a, b) => b[1] - a[1]),
    recentWhaleEvents: events.slice(-10).reverse(),
    cumulativeWhaleIndex: cumulative,
    whaleIntensityScore: round((events.length / Math.max(rows.length, 1)) * 100, 3),
  };
}

export async function sentimentProxy(): Promise<DataRecord> {
  const rows = load();
  const fgi = numericValues(rows, "fear_greed_index");
  if (!fgi.length) return { records: rows.length };
  const recent = fgi.slice(-96);
  const byCoin: Record<string, number[]> = {};
  for (const r of rows) (byCoin[String(r.symbol)] = byCoin[String(r.symbol)] || []).push(Number(r.fear_greed_index));
  const coinMood: DataRecord = {};
  for (const [c, vals] of Object.entries(byCoin)) coinMood[c] = { meanIndex: round(mean(vals), 2), regime: mean(vals) >= 50 ? "greed" : "fear" };
  const regime = (v: number) => (v >= 80 ? "extreme_greed" : v >= 60 ? "greed" : v > 40 ? "neutral" : v > 20 ? "fear" : "extreme_fear");
  const regimeDistribution: Record<string, number> = {};
  for (const v of fgi) regimeDistribution[regime(v)] = (regimeDistribution[regime(v)] || 0) + 1;
  const byHour: Record<string, number[]> = {};
  for (const r of rows) {
    const h = new Date(r.timestamp).getHours();
    (byHour[`${h}`] = byHour[`${h}`] || []).push(Number(r.fear_greed_index));
  }
  const hourly = Object.entries(byHour).sort((a, b) => Number(a[0]) - Number(b[0])).map(([h, vals]) => ({ hour: Number(h), meanIndex: round(mean(vals), 2) }));
  const byDate: Record<string, number[]> = {};
  for (const r of rows) {
    const d = String(r.timestamp).slice(0, 13);
    (byDate[d] = byDate[d] || []).push(Number(r.fear_greed_index));
  }
  const series = Object.entries(byDate).sort((a, b) => a[0].localeCompare(b[0])).map(([d, vals]) => ({ period: d, meanIndex: round(mean(vals), 2), regime: regime(mean(vals)) }));
  const shifts: DataRecord[] = [];
  for (let i = 1; i < series.length; i++) {
    if (Math.abs(series[i].meanIndex! - series[i - 1].meanIndex!) >= 8) {
      shifts.push({ period: series[i].period, index: series[i].meanIndex, change: round(series[i].meanIndex! - series[i - 1].meanIndex!, 2) });
    }
  }
  return {
    records: rows.length,
    fearGreedIndex: {
      mean: round(mean(fgi), 2), median: round(median(fgi), 2),
      min: round(Math.min(...fgi), 2), max: round(Math.max(...fgi), 2),
      recentMean: round(mean(recent), 2),
      currentRegime: regime(fgi[fgi.length - 1]),
    },
    regimeDistribution,
    byCoin: coinMood,
    hourlyCycle: hourly,
    sentimentTrend: series,
    sentimentShifts: shifts.slice(-8),
  };
}

/* ------------------------- processItem dispatcher ------------------------- */

export async function processItem(input: string, params: any = {}): Promise<any> {
  const action = (params.action || "query") as string;
  const timestamp = new Date().toISOString();
  try {
    switch (action) {
      case "query":
        return { status: "completed", input, result: await query(params.filters || {}, params.limit || 25, params.offset || 0), timestamp };
      case "stats":
        return { status: "completed", input, result: await stats(params.fields), timestamp };
      case "correlation":
        return { status: "completed", input, result: await crossCoinCorrelation(), timestamp };
      case "volatility":
        return { status: "completed", input, result: await volatilityClustering(params.symbol, params.window), timestamp };
      case "volume":
        return { status: "completed", input, result: await volumeAnalysis(params.symbol), timestamp };
      case "whales":
        return { status: "completed", input, result: await whaleMovementDetection(params.symbol, params.zThreshold), timestamp };
      case "sentiment":
        return { status: "completed", input, result: await sentimentProxy(), timestamp };
      default:
        return { status: "error", input, error: `Unknown action: ${action}`, timestamp };
    }
  } catch (e) {
    return { status: "error", input, error: String(e), timestamp };
  }
}