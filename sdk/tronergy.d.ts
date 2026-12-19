// Type definitions for sdk/tronergy.mjs (Tronergy API client, v1.0.0)

export const VERSION: string;
export const DEFAULT_BASE_URL: string;
export const FINAL_STATUSES: Set<string>;
export const MODES_LIST: string[];

export interface TronergyOptions {
  apiKey?: string;
  baseUrl?: string;
  timeoutMs?: number;
  maxRetries?: number;
  userAgent?: string;
}

export interface RateResponse {
  ok: boolean;
  currency: string;
  energy: number;
  billedEnergy: number;
  priceTrx: string;
  priceSun: string;
  sunPerEnergy: number;
  quotedAt: string;
}

export interface PricePoint {
  time: string;
  priceTrx: number;
  sunPerEnergy: number;
  basis: string;
}

export interface PriceHistoryResponse {
  ok: boolean;
  currency: string;
  energy: number;
  interval: string;
  window: { from: string; to: string };
  latest: PricePoint;
  points: PricePoint[];
}

export interface HourlyAverage { utc_hour: number; avg_trx: number; points: number }
export interface CheapestHours {
  energy: number;
  hours: number;
  hourly: HourlyAverage[];
  cheapest_hour: HourlyAverage | null;
  cheapest_window: { from_utc: string; to_utc: string; avg_trx: number } | null;
  dearest_hour: HourlyAverage | null;
}

export interface ExecuteOptions {
  environment?: "sandbox" | "live" | string;
  idempotencyKey?: string | null;
  quoteId?: string | null;
  userAddress?: string | null;
  priority?: string | null;
  sync?: boolean;
  syncTimeoutMs?: number | null;
}

export interface Operation {
  id: string;
  status: string;
  [key: string]: unknown;
}

export interface BalanceResponse {
  ok: boolean;
  chain: string;
  environment: string;
  currency: string;
  available: string;
  inflight: string;
  total: string;
}

export class TronergyError extends Error {
  constructor(status: number, code: string, message?: string, hint?: string | null, details?: unknown, body?: unknown);
  status: number;
  code: string;
  hint: string | null;
  details: unknown;
  body: unknown;
}

export class Tronergy {
  constructor(apiKeyOrOptions?: string | TronergyOptions);
  apiKey: string | null;
  baseUrl: string;
  timeoutMs: number;
  maxRetries: number;
  userAgent: string;

  price(energy?: number): Promise<RateResponse>;
  priceHistory(hours?: number, energy?: number): Promise<PriceHistoryResponse>;
  cheapestHours(hours?: number, energy?: number): Promise<CheapestHours>;

  modes(): Promise<Record<string, unknown>>;
  estimate(mode?: string, payload?: Record<string, unknown>, environment?: string): Promise<Record<string, unknown>>;
  execute(mode: string, payload: Record<string, unknown>, options?: ExecuteOptions): Promise<Record<string, unknown>>;
  delegateEnergy(targetAddress: string, energyAmount: number, options?: ExecuteOptions & { durationSeconds?: number }): Promise<Record<string, unknown>>;
  sponsoredBroadcast(signedTx: Record<string, unknown>, options?: ExecuteOptions): Promise<Record<string, unknown>>;
  submitBatch(mode: string, items: Record<string, unknown>[], options?: { environment?: string; priority?: string | null; batchIdempotencyKey?: string | null }): Promise<Record<string, unknown>>;
  getBatch(batchId: string): Promise<Record<string, unknown>>;
  retryBatch(batchId: string): Promise<Record<string, unknown>>;

  getOperation(operationId: string): Promise<{ ok: boolean; operation: Operation }>;
  listOperations(query?: { page?: number; pageSize?: number; status?: string | null; mode?: string | null; environment?: string | null; dateFrom?: string | null; dateTo?: string | null }): Promise<Record<string, unknown>>;
  wait(operationId: string, options?: { timeoutMs?: number; intervalMs?: number }): Promise<Operation>;
  stream(operationId: string, options?: { timeoutMs?: number }): AsyncGenerator<Record<string, unknown>, void, unknown>;

  balance(environment?: string, chain?: string): Promise<BalanceResponse>;
}

export default Tronergy;
