/** Checkout-local BloodDB client. Methods are synchronous after openWasm resolves. */
export type Json = string | number | boolean | null | JsonObject | readonly Json[];
export interface JsonObject { readonly [key: string]: Json }
export type Value = JsonObject | string | Uint8Array;
export type Embedding = readonly number[] | Float32Array | Uint8Array;

export type View =
  | { branch?: string; snapshot?: never; commit?: never }
  | { snapshot: string; branch?: never; commit?: never }
  | { commit: number; branch?: never; snapshot?: never };
export type Read = View & { rev?: number };
export type GetManyOptions = { limit?: number } & (
  | { branches: readonly string[]; branchesPrefix?: never }
  | { branchesPrefix: string; branches?: never });
export type GetManyRow = { branch: string; commit: number; key: string } & (
  | { found: false }
  | { found: true; rev: number; kind: "json"; doc: JsonObject }
  | { found: true; rev: number; kind: "text"; text: string }
  | { found: true; rev: number; kind: "bytes"; base64: string });
export interface Write { branch?: string; ifHead?: number }
export interface PreviewOptions { branch?: string; jsonFields?: boolean; base?: number }
export interface MergeOptions extends PreviewOptions { ifHead: number; ifSource: number }

export type Payload =
  | { doc: JsonObject; type?: never; text?: never; base64?: never }
  | { text: string; type: "text"; doc?: never; base64?: never }
  | { base64: string; type: "bytes"; doc?: never; text?: never };
export type Row = Payload & { id: string; rev: number; requested_rev?: number };
export type Revision = (Payload & { op: "put"; rev: number })
  | { op: "delete"; rev: number; doc: null };
export interface Link { from: string; relation: string; to: string }
export interface Edge extends Link { rev: number; properties: JsonObject }
export type Edit =
  | ({ op: "put"; id: string } & (
    | { doc: JsonObject; text?: never; base64?: never }
    | { text: string; doc?: never; base64?: never }
    | { base64: string; doc?: never; text?: never }))
  | { op: "delete" | "unvector"; id: string }
  | { op: "restore"; id: string; rev: number }
  | { op: "vector"; id: string; vector: readonly number[]; base64?: never }
  | { op: "vector"; id: string; base64: string; vector?: never }
  | (Link & { op: "edge"; doc?: JsonObject })
  | (Link & { op: "unedge" });
export interface WriteResult {
  id: string;
  op: "put" | "delete" | "restore";
  rev: number;
  restored_from_rev?: number;
}
export interface Ref { name: string; commit: number; rev: number }
export interface Branch extends Ref { active?: true }
export interface RefResult extends Ref { branch: string }
export interface Status {
  format: 2;
  memory: boolean;
  required_features: number;
  branch: string;
  commit: number;
  head_rev: number;
  latest_rev: number;
  bytes: number;
  retained_from: number;
  tail_rows: number;
  tail_bytes: number;
  index_field: string;
}
export interface Verification {
  ok: true;
  format: 1 | 2;
  latest_rev: number;
  bytes: number;
  transactions?: number;
  pages?: number;
}
export interface Summary { rev: number; type: "json" | "text" | "bytes" }
export type Cell = Summary | (Payload & { rev: number }) | null;
export interface Change { id: string; change: "added" | "removed" | "modified"; before: Cell; after: Cell }
export interface Diff { from: number; to: number; count: number; changes: Change[] }
export interface Conflict { id: string; base: Summary | null; ours: Summary | null; theirs: Summary | null }
export interface MergeReview {
  base: number;
  ours: number;
  theirs: number;
  changes: number;
  resolved: number;
  conflicts: Conflict[];
}
export interface Preview extends MergeReview { dry_run: true }
export interface MergeResult extends MergeReview { commit: number; up_to_date: boolean }
export type TextSearchOptions = ((View & { at?: never }) |
  { at: number; branch?: never; snapshot?: never; commit?: never }) & { limit?: number; prefix?: string };
export interface TextSearchResult {
  commit: number;
  hits: Array<{ id: string; score: number; text_score: number | null; text_rank: number | null;
    vector_score: number | null; vector_rank: number | null }>;
}
export interface SearchResult {
  commit: number;
  dimensions: number;
  scanned: number;
  skipped_dimensions: number;
  hits: Array<{ id: string; rev: number; score: number }>;
}
export interface Diagnostic {
  code: string;
  message: string;
  actual?: number;
  source?: string;
  line?: number;
  conflicts?: Conflict[];
  bases?: number[];
  [field: string]: unknown;
}
export class BloodDBError extends Error {
  constructor(status: number | null, details: Diagnostic, options?: ErrorOptions);
  readonly status: number | null;
  readonly code: string;
  readonly details: Diagnostic;
}
export interface Volume {
  execute(args: readonly string[], input?: string | Uint8Array): Uint8Array;
  image(): Uint8Array;
}
export interface Database {
  readonly backend: "cli" | "wasm";
  /** Trusted commands only. Native commands may access additional files. */
  execute(args: readonly string[], input?: string | Uint8Array): Uint8Array;
  json<T = unknown>(args: readonly string[], input?: string | Uint8Array): T;
  rows<T = unknown>(args: readonly string[], input?: string | Uint8Array): T[];
  init(options?: { memory?: boolean }): { latest_rev: 0 };
  status(): Status;
  verify(): Verification;
  snapshot(name: string): RefResult;
  snapshots(): Ref[];
  branch(name: string, options?: { from?: string; snapshot?: never } | { snapshot: string; from?: never }): RefResult;
  branches(): Branch[];
  dropBranch(name: string): RefResult;
  put(id: string, value: Value, options?: Write): WriteResult;
  get(id: string, options?: Read): Row;
  getMany(keys: readonly string[], options: GetManyOptions): GetManyRow[];
  getRaw(id: string, options?: Read): Uint8Array;
  history(id: string, options?: View): Revision[];
  delete(id: string, options?: Write): WriteResult;
  restore(id: string, rev: number, options?: Write): WriteResult & { restored_from_rev: number };
  batchAtomic(edits: readonly Edit[], options?: Write): WriteResult[];
  diff(from: string, to: string, options?: { prefix?: string; values?: boolean }): Diff;
  previewMerge(source: string, options?: PreviewOptions): Preview;
  merge(source: string, options: MergeOptions): MergeResult;
  putVector(id: string, values: Embedding, options?: Write): WriteResult & { commit: number };
  search(query: { text: string; vector?: Embedding }, options?: TextSearchOptions): TextSearchResult;
  search(query: string | Embedding, options?: View & { limit?: number; prefix?: string }): SearchResult;
  putEdge(from: string, relation: string, to: string, doc?: JsonObject, options?: Write): WriteResult & { commit: number };
  edges(id: string, options?: View & { relation?: string; incoming?: boolean }): Edge[];
}
export interface WasmDatabase extends Database {
  readonly backend: "wasm";
  image(): Uint8Array;
}
export interface CliDatabase extends Database { readonly backend: "cli" }
export function fromVolume(volume: Volume): WasmDatabase;
// A compiled module is opaque on hosts without ambient WebAssembly typings.
type CompiledModule = typeof globalThis extends { WebAssembly: { Module: { prototype: infer M } } }
  ? M & object : object;
export function openWasm(options?: {
  module?: CompiledModule | ArrayBuffer | Uint8Array;
  image?: Uint8Array;
}): Promise<WasmDatabase>;
export function openCli(path: string, options?: {
  binary?: string;
  timeoutMs?: number;
  maxBuffer?: number;
  lockTimeoutMs?: number;
}): CliDatabase;
