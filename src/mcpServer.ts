import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import {
  ListToolsRequestSchema, CallToolRequestSchema,
  type ListToolsResult, type CallToolResult,
} from "@modelcontextprotocol/sdk/types.js";
import {
  query, getRecord, stats,
  crossCoinCorrelation, volatilityClustering, volumeAnalysis,
  whaleMovementDetection, sentimentProxy, processItem,
} from "./core.js";

export const server = new Server(
  { name: "crypto-prices-dataset", version: "2.0.0" },
  { capabilities: { tools: {} } }
);

const text = (r: any): CallToolResult => ({ content: [{ type: "text", text: JSON.stringify(r, null, 2) }] });
const call = async (fn: () => Promise<any>): Promise<CallToolResult> => text(await fn());

server.setRequestHandler(ListToolsRequestSchema, async (): Promise<ListToolsResult> => ({
  tools: [
    {
      name: "query_dataset",
      description: "Filter hourly crypto OHLCV records by field equality and paginate",
      inputSchema: {
        type: "object",
        properties: {
          filters: { type: "object", description: "e.g. { symbol: \"BTC\" }" },
          limit: { type: "number", default: 25 },
          offset: { type: "number", default: 0 },
        },
      },
    },
    {
      name: "get_record",
      description: "Fetch a single record by id field",
      inputSchema: {
        type: "object",
        properties: { idValue: { type: "string" }, idField: { type: "string", default: "id" } },
        required: ["idValue"],
      },
    },
    {
      name: "get_stats",
      description: "Summary statistics for numeric and categorical fields",
      inputSchema: { type: "object", properties: { fields: { type: "array", items: { type: "string" } } } },
    },
    {
      name: "cross_coin_correlation",
      description: "Pearson correlation matrix of hourly returns across coins",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "volatility_clustering",
      description: "Realized volatility, persistence, EWMA (GARCH-lite) volatility, high-volatility regimes",
      inputSchema: {
        type: "object",
        properties: {
          symbol: { type: "string", description: "e.g. BTC" },
          window: { type: "number", default: 24 },
        },
      },
    },
    {
      name: "volume_analysis",
      description: "Volume distribution, spikes (z-score), volume-price correlation, hourly profile",
      inputSchema: {
        type: "object",
        properties: { symbol: { type: "string" } },
      },
    },
    {
      name: "whale_movement_detection",
      description: "Detect large volume/price moves indicating whale accumulation or dumps",
      inputSchema: {
        type: "object",
        properties: {
          symbol: { type: "string" },
          zThreshold: { type: "number", default: 2.5 },
        },
      },
    },
    {
      name: "sentiment_proxy",
      description: "Fear & Greed index trends, regimes, and sentiment shifts as a market sentiment proxy",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "process_item",
      description: "Generic dispatcher: params.action = correlation|volatility|volume|whales|sentiment|query|stats",
      inputSchema: {
        type: "object",
        properties: { input: { type: "string" }, params: { type: "object" } },
      },
    },
  ],
}));

server.setRequestHandler(CallToolRequestSchema, async (request): Promise<CallToolResult> => {
  const { name, arguments: args } = request.params;
  switch (name) {
    case "query_dataset":
      return call(() => query((args?.filters as any) || {}, (args?.limit as number) || 25, (args?.offset as number) || 0));
    case "get_record":
      return call(() => getRecord(args?.idValue as string, (args?.idField as string) || "id"));
    case "get_stats":
      return call(() => stats(args?.fields as string[]));
    case "cross_coin_correlation":
      return call(() => crossCoinCorrelation());
    case "volatility_clustering":
      return call(() => volatilityClustering(args?.symbol as string, args?.window as number));
    case "volume_analysis":
      return call(() => volumeAnalysis(args?.symbol as string));
    case "whale_movement_detection":
      return call(() => whaleMovementDetection(args?.symbol as string, args?.zThreshold as number));
    case "sentiment_proxy":
      return call(() => sentimentProxy());
    case "process_item":
      return call(() => processItem((args?.input as string) || "", (args?.params as any) || {}));
    default:
      throw new Error("Unknown tool");
  }
});