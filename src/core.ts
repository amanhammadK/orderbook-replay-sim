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

// ============================================================================
// CRYPTO MARKET ANALYTICS ENGINE
// Real analytics: cross-asset correlation, volatility clustering (GARCH-style),
// volume analysis, whale-move detection, and sentiment-proxy analysis.
// ============================================================================

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

function groupBy(rows: Record[], key: string): Record<string, Record[]> {
  const out: Record<string, Record[]> = {};
  for (const r of rows) {
    const k = String(r[key] ?? "null");
    (out[k] = out[k] || []).push(r);
  }
  return out;
}

function returnsOf(rows: Record[]): number[] {
  const out: number[] = [];
  for (let i = 1; i < rows.length; i++) {
    const prev = Number(rows[i - 1].close);
    const cur = Number(rows[i].close);
    if (prev > 0 && isFinite(prev) && isFinite(cur)) out.push(cur / prev - 1);
  }
  return out;
}

function pearson(a: number[], b: number[]): number {
  const n = Math.min(a.length, b.length);
  if (n < 3) return 0;
  const xs = a.slice(0, n);
  const ys = b.slice(0, n);
  const mx = mean(xs), my = mean(ys);
  const num = xs.reduce((s, x, i) => s + (x - mx) * (ys[i] - my), 0);
  const dx = Math.sqrt(xs.reduce((s, x) => s + (x - mx) ** 2, 0));
  const dy = Math.sqrt(ys.reduce((s, y) => s + (y - my) ** 2, 0));
  return dx && dy ? num / (dx * dy) : 0;
}

export async function crossAssetCorrelation(): Promise<Record> {
  const grouped = groupBy(load(), "symbol");
  const series: Record<string, number[]> = {};
  for (const [sym, rows] of Object.entries(grouped)) {
    rows.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
    series[sym] = returnsOf(rows);
  }
  const symbols = Object.keys(series);
  const matrix: Record<string, Record<string, number>> = {};
  const avg: Record<string, number> = {};
  for (const a of symbols) {
    matrix[a] = {};
    const others: number[] = [];
    for (const b of symbols) {
      matrix[a][b] = round2(a === b ? 1 : pearson(series[a], series[b]));
      if (a !== b) others.push(matrix[a][b]);
    }
    avg[a] = round2(others.reduce((s, v) => s + v, 0) / Math.max(others.length, 1));
  }
  return {
    method: "pearson_hourly_returns",
    symbols,
    correlationMatrix: matrix,
    averageCorrelation: avg,
    mostCorrelatedToBTC: Object.entries(matrix.BTC || {})
      .filter(([k]) => k !== "BTC")
      .sort((a, b) => b[1] - a[1])[0]?.[0] ?? null,
  };
}

export async function volatilityClustering(): Promise<Record> {
  const grouped = groupBy(load(), "symbol");
  const out: Record[] = [];
  for (const [sym, rows] of Object.entries(grouped)) {
    rows.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
    const rets = returnsOf(rows);
    const sq = rets.map((r) => r * r);
    const clustered = {
      recentMean: round2(mean(sq.slice(Math.max(0, sq.length - 48)) || [0])),
      overallMean: round2(mean(sq)),
      ratio: sq.length ? round2((mean(sq.slice(Math.max(0, sq.length - 48)) || [0])) / Math.max(mean(sq), 1e-9)) : 0,
    };
    const isClustered = clustered.recentMean > clustered.overallMean * 2;
    const labels: string[] = [];
    for (let i = 0; i < rets.length; i++) labels.push(Math.abs(rets[i]) > stddev(rets) * 1.5 ? "volatile" : "calm");
    const volatile = labels.filter((l) => l === "volatile").length;
    out.push({
      symbol: sym,
      ...clustered,
      volatilityClusteringDetected: isClustered,
      recentVolatilityRegime: isClustered ? "high" : clustered.ratio < 0.5 ? "low" : "normal",
      annualizedVolPct: round2(stddev(rets) * Math.sqrt(24 * 365) * 100),
      highVolHours: volatile,
      highVolSharePct: round2((volatile / labels.length) * 100),
      lag1AutocorrSquaredReturns: round2(pearson(sq.slice(0, sq.length - 1), sq.slice(1))),
    });
  }
  return { method: "garch_style_volatility_clustering", assets: out };
}

export async function volumeAnalysis(symbol?: string): Promise<Record> {
  let rows = load();
  if (symbol) rows = rows.filter((r) => String(r.symbol) === symbol);
  rows.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  const volumes = rows.map((r) => Number(r.volume)).filter((v) => isFinite(v));
  const closes = rows.map((r) => Number(r.close)).filter((v) => isFinite(v));
  const priceReturns = [];
  const volChanges = [];
  for (let i = 1; i < rows.length; i++) {
    const prevC = Number(rows[i - 1].close);
    const curC = Number(rows[i].close);
    const prevV = Number(rows[i - 1].volume);
    const curV = Number(rows[i].volume);
    if (prevC > 0 && prevV > 0) {
      priceReturns.push(curC / prevC - 1);
      volChanges.push(curV / prevV - 1);
    }
  }
  const volMean = mean(volumes);
  const volStd = stddev(volumes) || 1;
  const spikes = rows
    .map((r, i) => ({ r, z: (Number(r.volume) - volMean) / volStd }))
    .filter((x) => x.z > 2)
    .sort((a, b) => b.z - a.z)
    .slice(0, 10)
    .map((x) => ({
      timestamp: x.r.timestamp,
      symbol: x.r.symbol,
      volume: x.r.volume,
      volumeZscore: round2(x.z),
      close: x.r.close,
    }));
  const volumePriceCorr = round2(pearson(volChanges, priceReturns));
  return {
    method: "volume_zscore_and_volume_price_correlation",
    symbol: symbol || "all",
    avgVolume24h: round2(volMean),
    volumeStddev: round2(volStd),
    volumePriceReturnCorrelation: volumePriceCorr,
    abnormalVolumeCount: spikes.length,
    abnormalVolumeRatePct: round2((spikes.length / Math.max(rows.length, 1)) * 100),
    volumeSpikes: spikes,
  };
}

export async function whaleMovementDetection(priceMovePct = 5, volumeZ = 2): Promise<Record> {
  const rows = load().sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  const volumes = rows.map((r) => Number(r.volume)).filter((v) => isFinite(v));
  const volMean = mean(volumes);
  const volStd = stddev(volumes) || 1;
  const moves: Record[] = [];
  for (let i = 1; i < rows.length; i++) {
    const prevC = Number(rows[i - 1].close);
    const curC = Number(rows[i].close);
    if (prevC <= 0) continue;
    const movePct = (curC - prevC) / prevC * 100;
    const vz = (Number(rows[i].volume) - volMean) / volStd;
    const isBigPriceMove = Math.abs(movePct) >= priceMovePct;
    const isBigVolume = vz >= volumeZ;
    if (isBigPriceMove || isBigVolume) {
      moves.push({
        timestamp: rows[i].timestamp,
        symbol: rows[i].symbol,
        price: curC,
        priceMovePct: round2(movePct),
        volume: rows[i].volume,
        volumeZscore: round2(vz),
        direction: movePct > 0 ? "buy" : "sell",
        signal: isBigPriceMove && isBigVolume ? "whale" : isBigPriceMove ? "price_spike" : "volume_surge",
      });
    }
  }
  moves.sort((a, b) => Math.abs(b.priceMovePct) - Math.abs(a.priceMovePct));
  const bySymbol = groupBy(moves, "symbol");
  return {
    method: "price_move_and_volume_zscore",
    priceMoveThresholdPct: priceMovePct,
    volumeZThreshold: volumeZ,
    whaleEvents: moves.length,
    bySymbol: Object.fromEntries(
      Object.entries(bySymbol).map(([s, m]) => [s, { events: m.length, netDirection: m.filter((x) => x.direction === "buy").length > m.length / 2 ? "accumulation" : "distribution" }])
    ),
    topMoves: moves.slice(0, 20),
  };
}

export async function sentimentProxyAnalysis(): Promise<Record> {
  const rows = load().sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  const fg = rows.map((r) => Number(r.fear_greed_index)).filter((v) => isFinite(v));
  const rets = returnsOf(rows);
  const n = Math.min(fg.length, rets.length);
  const fgSlice = fg.slice(fg.length - n);
  const retSlice = rets.slice(rets.length - n);
  const corr = pearson(fgSlice, retSlice);
  const byRegime: Record<string, number[]> = {};
  for (let i = 0; i < n; i++) {
    const regime = fgSlice[i] >= 60 ? "greed" : fgSlice[i] <= 40 ? "fear" : "neutral";
    (byRegime[regime] = byRegime[regime] || []).push(retSlice[i]);
  }
  const avg: Record<string, Record> = {};
  for (const [regime, r] of Object.entries(byRegime)) {
    avg[regime] = {
      hours: r.length,
      avgReturnPct: round2(mean(r) * 100),
      winRatePct: round2((r.filter((v) => v > 0).length / r.length) * 100),
    };
  }
  return {
    method: "fear_greed_index_as_sentiment_proxy",
    correlationWithReturns: round2(corr),
    avgFearGreed: round2(mean(fg)),
    currentRegime: fg.length ? (fg[fg.length - 1] >= 60 ? "greed" : fg[fg.length - 1] <= 40 ? "fear" : "neutral") : null,
    returnsByRegime: avg,
  };
}

export interface ProcessResult {
  result: string;
  status: string;
  timestamp: string;
}

export async function processItem(input: string): Promise<ProcessResult> {
  return {
    result: `processed: ${input}`,
    status: "completed",
    timestamp: new Date().toISOString(),
  };
}

