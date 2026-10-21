import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import { dirname, join } from "path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_PATH = join(__dirname, "..", "data", "dataset.json");

export interface Record { [key: string]: any; }

function load(): Record[] {
  try {
    return JSON.parse(readFileSync(DATA_PATH, "utf-8"));
  } catch {
    return [];
  }
}

export interface QueryResult {
  total: number;
  returned: number;
  offset: number;
  records: Record[];
}

type FilterValue = string | number | boolean | null | (string | number)[];
type FilterOp = "=" | "!=" | ">" | ">=" | "<" | "<=" | "contains" | "starts_with" | "ends_with" | "in" | "between" | "is_null" | "is_not_null";

interface AdvancedFilter {
  field: string;
  op: FilterOp;
  value: any;
}

function matchFilter(record: Record, filter: AdvancedFilter): boolean {
  const val = record[filter.field];
  const cmp = filter.value;
  switch (filter.op) {
    case "=": return val === cmp;
    case "!=": return val !== cmp;
    case ">": return typeof val === "number" && val > cmp;
    case ">=": return typeof val === "number" && val >= cmp;
    case "<": return typeof val === "number" && val < cmp;
    case "<=": return typeof val === "number" && val <= cmp;
    case "contains": return String(val).toLowerCase().includes(String(cmp).toLowerCase());
    case "starts_with": return String(val).toLowerCase().startsWith(String(cmp).toLowerCase());
    case "ends_with": return String(val).toLowerCase().endsWith(String(cmp).toLowerCase());
    case "in": return Array.isArray(cmp) && cmp.includes(val);
    case "between": return typeof val === "number" && val >= cmp[0] && val <= cmp[1];
    case "is_null": return val === null || val === undefined;
    case "is_not_null": return val !== null && val !== undefined;
    default: return true;
  }
}

export async function query(
  filters: Record | AdvancedFilter[] = {},
  limit = 25,
  offset = 0,
  sortBy?: string,
  sortDir: "asc" | "desc" = "asc"
): Promise<QueryResult> {
  let rows = load();
  if (Array.isArray(filters)) {
    for (const f of filters) {
      rows = rows.filter((r) => matchFilter(r, f));
    }
  } else {
    for (const [key, value] of Object.entries(filters)) {
      if (value === null || value === undefined) {
        rows = rows.filter((r) => r[key] === null || r[key] === undefined);
      } else if (Array.isArray(value)) {
        rows = rows.filter((r) => value.includes(r[key]));
      } else if (typeof value === "string" && value.startsWith("%") && value.endsWith("%")) {
        const sub = value.slice(1, -1).toLowerCase();
        rows = rows.filter((r) => String(r[key]).toLowerCase().includes(sub));
      } else {
        rows = rows.filter((r) => String(r[key]) === String(value));
      }
    }
  }
  if (sortBy) {
    rows.sort((a, b) => {
      const va = a[sortBy], vb = b[sortBy];
      if (va === vb) return 0;
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      const cmp = va < vb ? -1 : 1;
      return sortDir === "asc" ? cmp : -cmp;
    });
  }
  const total = rows.length;
  const records = rows.slice(offset, offset + limit);
  return { total, returned: records.length, offset, records };
}

export async function getRecord(idValue: string, idField = "id"): Promise<Record | null> {
  const rows = load();
  return rows.find((r) => String(r[idField]) === String(idValue)) ?? null;
}

function numericValues(rows: Record[], field: string): number[] {
  return rows.map((r) => r[field]).filter((v) => typeof v === "number" && !isNaN(v));
}

function mean(vals: number[]): number { return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0; }
function median(vals: number[]): number {
  if (!vals.length) return 0;
  const s = [...vals].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}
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
function histogram(vals: number[], bins = 10): { range: string; count: number }[] {
  if (!vals.length) return [];
  const min = Math.min(...vals), max = Math.max(...vals);
  const binSize = (max - min) / bins || 1;
  const result: { range: string; count: number }[] = [];
  for (let i = 0; i < bins; i++) {
    const lo = min + i * binSize, hi = min + (i + 1) * binSize;
    result.push({ range: `${lo.toFixed(2)}-${hi.toFixed(2)}`, count: vals.filter((v) => v >= lo && (i === bins - 1 ? v <= hi : v < hi)).length });
  }
  return result;
}

export interface Stats {
  count: number;
  numericFields: Record<string, {
    min: number; max: number; mean: number; median: number;
    stddev: number; p25: number; p75: number; p95: number;
    histogram: { range: string; count: number }[];
    nullCount: number;
  }>;
  categoricalFields: Record<string, Record<string, number>>;
}

export async function stats(fields?: string[]): Promise<Stats> {
  const rows = load();
  const numeric: Record<string, number[]> = {};
  const nullCounts: Record<string, number> = {};
  for (const r of rows) {
    for (const [k, v] of Object.entries(r)) {
      if (fields && !fields.includes(k)) continue;
      if (typeof v === "number" && !isNaN(v)) {
        (numeric[k] = numeric[k] || []).push(v);
      } else if (v === null || v === undefined) {
        nullCounts[k] = (nullCounts[k] || 0) + 1;
      }
    }
  }
  const numericFields: Record<string, any> = {};
  for (const [k, vals] of Object.entries(numeric)) {
    numericFields[k] = {
      min: Math.min(...vals), max: Math.max(...vals),
      mean: Math.round(mean(vals) * 100) / 100,
      median: Math.round(median(vals) * 100) / 100,
      stddev: Math.round(stddev(vals) * 100) / 100,
      p25: Math.round(percentile(vals, 25) * 100) / 100,
      p75: Math.round(percentile(vals, 75) * 100) / 100,
      p95: Math.round(percentile(vals, 95) * 100) / 100,
      histogram: histogram(vals),
      nullCount: nullCounts[k] || 0,
    };
  }
  const categoricalFields: Record<string, Record<string, number>> = {};
  for (const r of rows) {
    for (const [k, v] of Object.entries(r)) {
      if (fields && !fields.includes(k)) continue;
      if (typeof v === "string" || typeof v === "boolean") {
        const key = String(v);
        if (!categoricalFields[k]) categoricalFields[k] = {};
        categoricalFields[k][key] = (categoricalFields[k][key] || 0) + 1;
      }
    }
  }
  return { count: rows.length, numericFields, categoricalFields };
}

export async function aggregate(
  groupBy: string,
  aggregations: Record<string, "count" | "sum" | "avg" | "min" | "max" | "median">
): Promise<Record[]> {
  const rows = load();
  const groups: Record<string, Record[]> = {};
  for (const r of rows) {
    const key = String(r[groupBy] ?? "null");
    if (!groups[key]) groups[key] = [];
    groups[key].push(r);
  }
  const result: Record[] = [];
  for (const [key, group] of Object.entries(groups)) {
    const row: Record = { [groupBy]: key, _count: group.length };
    for (const [field, agg] of Object.entries(aggregations)) {
      const vals = numericValues(group, field);
      switch (agg) {
        case "count": row[`${field}_count`] = group.length; break;
        case "sum": row[`${field}_sum`] = Math.round(vals.reduce((a, b) => a + b, 0) * 100) / 100; break;
        case "avg": row[`${field}_avg`] = Math.round(mean(vals) * 100) / 100; break;
        case "min": row[`${field}_min`] = vals.length ? Math.min(...vals) : 0; break;
        case "max": row[`${field}_max`] = vals.length ? Math.max(...vals) : 0; break;
        case "median": row[`${field}_median`] = Math.round(median(vals) * 100) / 100; break;
      }
    }
    result.push(row);
  }
  return result.sort((a, b) => b._count - a._count);
}

export async function timeSeries(
  timestampField: string,
  valueField: string,
  interval: "hour" | "day" | "week" | "month" = "day"
): Promise<Record[]> {
  const rows = load();
  const grouped: Record<string, number[]> = {};
  for (const r of rows) {
    const ts = r[timestampField];
    if (!ts) continue;
    const d = new Date(ts);
    let key: string;
    switch (interval) {
      case "hour": key = `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}T${String(d.getHours()).padStart(2,"0")}:00`; break;
      case "day": key = `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; break;
      case "week": { const wd = new Date(d); wd.setDate(d.getDate() - d.getDay()); key = wd.toISOString().slice(0, 10); break; }
      case "month": key = `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}`; break;
    }
    const val = r[valueField];
    if (typeof val === "number") {
      if (!grouped[key]) grouped[key] = [];
      grouped[key].push(val);
    }
  }
  return Object.entries(grouped).sort(([a], [b]) => a.localeCompare(b)).map(([period, vals]) => ({
    period, count: vals.length, sum: Math.round(vals.reduce((a, b) => a + b, 0) * 100) / 100,
    avg: Math.round(mean(vals) * 100) / 100, min: Math.min(...vals), max: Math.max(...vals),
    stddev: Math.round(stddev(vals) * 100) / 100,
  }));
}

export async function movingAverage(
  timestampField: string,
  valueField: string,
  windowSize: number = 7
): Promise<Record[]> {
  const ts = await timeSeries(timestampField, valueField, "day");
  return ts.map((point, idx) => {
    const start = Math.max(0, idx - windowSize + 1);
    const window = ts.slice(start, idx + 1);
    const vals = window.map((w) => w.avg);
    return { ...point, moving_avg: Math.round(mean(vals) * 100) / 100, window_size: window.length };
  });
}

export async function detectAnomalies(
  field: string,
  method: "zscore" | "iqr" = "zscore",
  threshold: number = 2.5
): Promise<{ anomalies: Record[]; total: number; anomalyCount: number; threshold: number }> {
  const rows = load();
  const vals = numericValues(rows, field);
  if (vals.length < 10) return { anomalies: [], total: rows.length, anomalyCount: 0, threshold };
  if (method === "zscore") {
    const m = mean(vals), s = stddev(vals);
    const anomalies = rows.filter((r) => {
      if (typeof r[field] !== "number") return false;
      return Math.abs((r[field] - m) / (s || 1)) > threshold;
    });
    return { anomalies, total: rows.length, anomalyCount: anomalies.length, threshold };
  } else {
    const sorted = [...vals].sort((a, b) => a - b);
    const q1 = percentile(sorted, 25), q3 = percentile(sorted, 75);
    const iqr = q3 - q1;
    const lower = q1 - threshold * iqr, upper = q3 + threshold * iqr;
    const anomalies = rows.filter((r) => typeof r[field] === "number" && (r[field] < lower || r[field] > upper));
    return { anomalies, total: rows.length, anomalyCount: anomalies.length, threshold };
  }
}

export async function textSearch(
  query: string,
  fields?: string[]
): Promise<{ total: number; records: Record[] }> {
  const rows = load();
  const q = query.toLowerCase();
  const searchFields = fields || Object.keys(rows[0] || {});
  const matches = rows.filter((r) =>
    searchFields.some((f) => {
      const v = r[f];
      if (v === null || v === undefined) return false;
      if (Array.isArray(v)) return v.some((item) => String(item).toLowerCase().includes(q));
      return String(v).toLowerCase().includes(q);
    })
  );
  return { total: matches.length, records: matches.slice(0, 100) };
}

export async function histogramData(
  field: string,
  bins: number = 10
): Promise<{ field: string; bins: { range: string; count: number; pct: number }[]; total: number }> {
  const rows = load();
  const vals = numericValues(rows, field);
  const hist = histogram(vals, bins);
  const total = vals.length;
  return {
    field,
    bins: hist.map((h) => ({ ...h, pct: Math.round((h.count / total) * 10000) / 100 })),
    total,
  };
}

export async function correlation(
  field1: string,
  field2: string
): Promise<{ field1: string; field2: string; correlation: number; n: number }> {
  const rows = load();
  const pairs = rows
    .filter((r) => typeof r[field1] === "number" && typeof r[field2] === "number")
    .map((r) => [r[field1], r[field2]] as [number, number]);
  if (pairs.length < 3) return { field1, field2, correlation: 0, n: pairs.length };
  const xs = pairs.map((p) => p[0]), ys = pairs.map((p) => p[1]);
  const mx = mean(xs), my = mean(ys);
  const num = pairs.reduce((s, [x, y]) => s + (x - mx) * (y - my), 0);
  const denX = Math.sqrt(pairs.reduce((s, [x]) => s + (x - mx) ** 2, 0));
  const denY = Math.sqrt(pairs.reduce((s, [, y]) => s + (y - my) ** 2, 0));
  const r = denX && denY ? num / (denX * denY) : 0;
  return { field1, field2, correlation: Math.round(r * 10000) / 10000, n: pairs.length };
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

