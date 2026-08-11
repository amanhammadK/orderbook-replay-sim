import { z } from "zod";
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import { dirname, join } from "path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_PATH = join(__dirname, "..", "data", "dataset.json");

export const CryptoRecordSchema = z.object({
  id: z.string(),
  symbol: z.string(),
  name: z.string(),
  timestamp: z.string(),
  open: z.number().min(0),
  high: z.number().min(0),
  low: z.number().min(0),
  close: z.number().min(0),
  volume: z.number().min(0),
  market_cap: z.number().min(0),
  price_change_24h: z.number(),
  price_change_7d: z.number(),
  circulating_supply: z.number().min(0),
  max_supply: z.number().min(0).nullable().optional(),
  ath: z.number().min(0),
  fear_greed_index: z.number().int().min(0).max(100),
});

export const DatasetSchema = z.array(CryptoRecordSchema);
export type CryptoRecord = z.infer<typeof CryptoRecordSchema>;

export function loadAndValidate(): { valid: CryptoRecord[]; errors: z.ZodError[] } {
  const raw = JSON.parse(readFileSync(DATA_PATH, "utf-8"));
  const valid: CryptoRecord[] = [];
  const errors: z.ZodError[] = [];
  for (const item of raw) {
    const result = CryptoRecordSchema.safeParse(item);
    if (result.success) {
      valid.push(result.data);
    } else {
      errors.push(result.error);
    }
  }
  return { valid, errors };
}

export function validateRecord(record: unknown): record is CryptoRecord {
  return CryptoRecordSchema.safeParse(record).success;
}
