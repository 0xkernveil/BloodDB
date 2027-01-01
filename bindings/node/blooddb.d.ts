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
export type MergeGates = {
  evalSuite?: readonly EvalQuery[];
  jsonFields?: boolean; assertions?: Where; uniqueRelations?: Where; disjointRelations?: Where;
  noDanglingEdges?: boolean; atomicPrefixes?: Where;
} & (
  | { only?: readonly string[]; exclude?: never }
  | { exclude: readonly string[]; only?: never });
export type PreviewOptions = MergeGates & { branch?: string; base?: number };
export type ReviewOptions = MergeGates & { into?: string; protect?: readonly string[]; overlapThreshold?: number };
export type MergeOptions = PreviewOptions & { ifHead: number; ifSource: number };
export interface TextQuery { text: string; vector?: Embedding }
export interface BlameResult {
  id: string; commit: number; rev: number;
  fields: Array<{ field: string; rev: number; commit: number | null; truncated: boolean }>;
}
export interface SearchView { selector: string; commit: number; rev: number }
export interface SearchDiff {
  from: SearchView; to: SearchView;
  summary: { entered: number; exited: number; moved_up: number; moved_down: number; unchanged: number };
  results: Array<{ id: string; status: "entered" | "exited" | "moved" | "unchanged";
    from_rank: number | null; to_rank: number | null; rank_delta: number | null;
    from_score: number | null; to_score: number | null; from_text_rank: number | null;
    to_text_rank: number | null; from_vector_rank: number | null; to_vector_rank: number | null }>;
}
export interface ChangeSet { added: string[]; updated: string[]; deleted: string[] }
export type OntologyViolation =
  | { kind: "unique_relation"; from: string; relation: string; targets: string[] }
  | { kind: "disjoint_relations"; from: string; to: string; relations: [string, string] }
  | { kind: "dangling_edge"; from: string; relation: string; to: string; missing: "from" | "to" | "both" };
export interface GateResults {
  retrieval?: { count: number; regressed: boolean; aggregate: Comparison;
    query_drops: Array<Comparison & { id: string; k: number }> };
  invariant_violations?: Array<{ id: string; rule: string; reason: "predicate_failed" | "not_json" }>;
  ontology_violations?: OntologyViolation[];
}
export interface Review extends GateResults {
  ready?: boolean; overlaps_truncated?: boolean;
  semantic_overlaps?: Array<{ theirs_id: string; ours_id: string; cosine: number; shared_neighbors: string[] }>;
  source: string; target: string; base: number; ours: number; theirs: number;
  documents: ChangeSet & { conflicts: Array<Conflict & { fields: string[]; auto_mergeable: boolean; reason?: "field_limit_exceeded" | "atomic_prefix" }> };
  vectors: ChangeSet & { stale_embeddings: string[] };
  edges: Omit<ChangeSet, "deleted"> & { removed: string[] };
  protected_modifications: string[]; verdict: "BLOCKED" | "REVIEW_REQUIRED" | "CLEAN";
}
export interface BisectResult {
  branch: string; from_rev: number; to_rev: number; steps: number; truncated: boolean;
  passing: boolean; rank: number | null; monotonic: boolean;
  transitions: Array<{ type: "regressed" | "recovered"; from_rev: number; to_rev: number;
    from_commit: number; to_commit: number; from_rank: number | null; to_rank: number | null }>;
  culprit_rev: number | null; culprit_commit: number | null;
  culprit_changes: { documents: ChangeSet; vectors: ChangeSet; edges: ChangeSet } | null;
}
export interface EvalQuery { id: string; text: string; relevant: readonly string[]; k?: number; vector?: readonly number[] }
export interface Metrics { recall: number; mrr: number; ndcg: number }
export interface Comparison { from: Metrics; to: Metrics; delta_recall: number; delta_mrr: number; delta_ndcg: number }
export interface EvalResult {
  from: SearchView; to: SearchView; count: number; aggregate: Comparison; regressed: boolean;
  queries: Array<Comparison & { id: string; k: number; regressed: boolean; improved: boolean }>;
}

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
export interface MergeReview extends GateResults {
  verdict?: "BLOCKED" | "CLEAN";
  base: number;
  ours: number;
  theirs: number;
  changes: number;
  resolved: number;
  conflicts: Conflict[];
}
export interface Preview extends MergeReview { dry_run: true }
export interface MergeResult extends MergeReview { commit: number; up_to_date: boolean }
export type Where = string | readonly string[];
export type TextSearchOptions = ((View & { at?: never; rev?: never }) |
  { at: number; rev?: never; branch?: never; snapshot?: never; commit?: never } |
  { rev: number; at?: never; branch?: never; snapshot?: never; commit?: never }) &
  { limit?: number; prefix?: string; where?: Where; explain?: boolean };
export interface Explanation {
  bm25: { documents: number; doc_len: number | null; avg_doc_len: number;
    terms: Array<{ term: string; tf: number; df: number; idf: number; contribution: number }> } | null;
  cosine: number | null;
  rrf: { k: 60; text: number; vector: number } | null;
}
export interface RankedHit {
  id: string; score: number; text_score: number | null; text_rank: number | null;
  vector_score: number | null; vector_rank: number | null; explain?: Explanation;
}
export interface VectorHit { id: string; rev: number; score: number; explain?: Explanation }
export interface TextSearchResult { commit: number; hits: RankedHit[] }
export interface SearchResult {
  commit: number;
  dimensions: number;
  scanned: number;
  skipped_dimensions: number;
  hits: VectorHit[];
}
export type ContextQuery =
  | { text: string; vector?: Embedding; vectorId?: never }
  | { text?: string; vector: Embedding; vectorId?: never }
  | { text?: string; vector?: never; vectorId: string };
export type ContextOptions = TextSearchOptions & {
  hops?: number; direction?: "out" | "in" | "both"; relation?: string; maxNodes?: number; maxEdges?: number;
};
export type ContextNode = { id: string; hop: number } & (
  | { found: false }
  | { found: true; rev: number; type: "json"; doc: JsonObject }
  | { found: true; rev: number; type: "text"; text: string }
  | { found: true; rev: number; type: "bytes"; base64: string });
export interface ContextResult {
  commit: number; rev: number; seeds: Array<RankedHit | VectorHit>;
  nodes: ContextNode[]; edges: Edge[]; truncated: boolean;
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
  blame(id: string, options?: Read): BlameResult;
  history(id: string, options?: View): Revision[];
  delete(id: string, options?: Write): WriteResult;
  restore(id: string, rev: number, options?: Write): WriteResult & { restored_from_rev: number };
  batchAtomic(edits: readonly Edit[], options?: Write): WriteResult[];
  bundleCreate(source: string, options?: {base?: string}): Uint8Array;
  bundleInspect(bundle: Uint8Array): {format: number; bytes: number; memory: boolean;
    base: {ref: string; commit: number; sha256: string}; source: {branch: string; commit: number};
    count: number; ops: Record<string, number>; keys: string[]; prefixes: string[]};
  bundleApply(bundle: Uint8Array, options?: {branch?: string; createBranch?: string; ifHead?: number; dryRun?: boolean}):
    {branch: string; commit: number; count: number; dry_run: boolean};
  changes(options?: { branch?: string; since?: number; prefix?: string; limit?: number }): Array<
    {commit: number; rev: number; key: string; op: "put" | "delete"; kind: string; deleted: boolean} |
    {cursor: number; branch: string; count: number; more: boolean}>;
  diff(from: string, to: string, options?: { prefix?: string; values?: boolean }): Diff;
  review(source: string, options?: ReviewOptions): Review;
  searchDiff(from: string, to: string, query: TextQuery, options?: { limit?: number; prefix?: string; where?: Where }): SearchDiff;
  bisect(query: TextQuery, options: { expect: string; top: number; branch?: string; from?: number;
    to?: number; prefix?: string; where?: Where; maxSteps?: number }): BisectResult;
  eval(queries: readonly EvalQuery[], options: { compare: readonly [string, string]; k?: number;
    prefix?: string; where?: Where; failOnRegression?: boolean }): EvalResult;
  previewMerge(source: string, options?: PreviewOptions): Preview;
  merge(source: string, options: MergeOptions): MergeResult;
  putVector(id: string, values: Embedding, options?: Write): WriteResult & { commit: number };
  search(query: { text: string; vector?: Embedding }, options?: TextSearchOptions): TextSearchResult;
  search(query: string | Embedding, options?: TextSearchOptions): SearchResult;
  context(query: ContextQuery, options?: ContextOptions): ContextResult;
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
