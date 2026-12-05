/**
 * Reads single customers out of the run's per-customer files, for the customer contrast screen
 * (`/sprint/customers`, DR-147-customer-contrast).
 *
 *   segments_6plus.csv   one row per scored customer — class, group, churn probability, CLV, …
 *                        (named by `segments.json` → `segments_file.file`)
 *   cate.jsonl           per-arm CATE per customer and scoring moment
 *                        (named by `uplift_eval.json` → `cate_file.file`)
 *
 * ★ Only the rows that will be shown are kept. The files hold ~50,000 customers; they are read
 *   as a stream, line by line, and a line is parsed only when it is one of the wanted customers
 *   (or, until one is found, a candidate for "first customer of a class in file order"). Nothing
 *   is aggregated, sorted or scored here (DG-3), and no row leaves the server.
 *
 * ★ The file names come from result files, so each is checked twice: `dataFileName()` accepts a
 *   bare `*.csv` / `*.jsonl` name only, and `resolveArtifactPath()` then applies the `results/`
 *   whitelist and the symlink guard of issue #64 (DG-1 · DG-6).
 *
 * ★ A malformed line among the lines that are read is a "violation" — the screen stops instead of
 *   skipping it. A customer silently missing from a comparison is a quietly wrong screen.
 *
 * ★ Mock mode never touches the disk: the hand-made rows are bundled through a static JSON import
 *   (`fixtures/<set>/customers.json`), like every other mock file.
 */
import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createInterface } from "node:readline";

import { dataFileName, parseCsvLine } from "../format/sprint-customers";
import { resolveArtifactPath } from "./paths";
import { SPRINT_DIR, sprintMockSetName, sprintSource, type SprintSource } from "./sprint";

import mockCustomers from "../../../fixtures/sprint-v0/customers.json";
import loadedCustomers from "../../../fixtures/sprint-v0-loaded/customers.json";

export type CsvRow = Record<string, string>;
export type CateRow = Record<string, unknown>;

type Failure =
  | { kind: "missing"; source: SprintSource; path: string }
  | { kind: "violation"; source: SprintSource; path: string; message: string };

export type SegmentRowsLoad =
  | {
      kind: "ok";
      source: SprintSource;
      path: string;
      columns: string[];
      /** The wanted customers that the file has, by id. */
      rows: Map<string, CsvRow>;
      /** For each class asked for: the first customer of that class in the file's order. */
      firstByQuadrant: Map<string, CsvRow>;
    }
  | Failure;

export type CateRowsLoad =
  | { kind: "ok"; source: SprintSource; path: string; rows: Map<string, CateRow> }
  | Failure;

/** Refuse to stream something that is not the size of a per-customer file. */
const MAX_DATA_BYTES = 256 * 1024 * 1024;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function mockFile(): { path: string; data: unknown } {
  return sprintMockSetName() === "loaded"
    ? { path: "dashboard/fixtures/sprint-v0-loaded/customers.json", data: loadedCustomers }
    : { path: "dashboard/fixtures/sprint-v0/customers.json", data: mockCustomers };
}

/** Opens a run data file as a line stream, or says why it cannot be read. */
async function openLines(
  name: string,
  extension: "csv" | "jsonl",
  source: SprintSource,
  dir: string,
): Promise<{ kind: "lines"; path: string; lines: AsyncIterable<string>; close: () => void } | Failure> {
  const path = `${dir}/${name}`;
  if (dataFileName(name, extension) === null) {
    return { kind: "violation", source, path, message: `파일 이름이 허용 형식(이름.${extension})이 아닙니다.` };
  }
  let absolute: string;
  try {
    absolute = resolveArtifactPath(path);
    const info = await stat(absolute);
    if (!info.isFile()) return { kind: "violation", source, path, message: "일반 파일이 아닙니다." };
    if (info.size > MAX_DATA_BYTES) {
      return { kind: "violation", source, path, message: "파일이 256MB 를 넘어 읽지 않습니다." };
    }
  } catch (error) {
    // Only "not there" is an absence. Permissions, I/O and isolation errors are reported.
    if (isRecord(error) && error.code === "ENOENT") return { kind: "missing", source, path };
    return { kind: "violation", source, path, message: (error as Error).message };
  }
  const stream = createReadStream(absolute, { encoding: "utf8" });
  const lines = createInterface({ input: stream, crlfDelay: Infinity });
  return {
    kind: "lines",
    path,
    lines,
    close: () => {
      lines.close();
      stream.destroy();
    },
  };
}

/**
 * Rows of the customer file for `ids`, plus the first row of each class in `quadrants`.
 *
 * The scan stops as soon as every wanted id and every wanted class has been met; when a wanted id
 * is simply not in the file the whole file is read once and the id is absent from `rows`.
 *
 * `dir` is the folder the JSON file that named this file was read from (`pinSprintDir`) — the rows
 * carry no run ID, so being in the same folder as that JSON is all that ties them to its run.
 */
export async function loadSegmentRows(
  name: string,
  ids: ReadonlySet<string>,
  quadrants: readonly string[],
  dir: string = SPRINT_DIR,
): Promise<SegmentRowsLoad> {
  const source = sprintSource();
  const rows = new Map<string, CsvRow>();
  const firstByQuadrant = new Map<string, CsvRow>();
  const pending = new Set(quadrants);

  /** Returns a violation message, or null. */
  const take = (row: CsvRow, where: string): string | null => {
    const id = row.customer_id;
    if (ids.has(id)) {
      if (rows.has(id)) return `${where}: 같은 고객(${id})이 두 번 나옵니다.`;
      rows.set(id, row);
    }
    if (pending.has(row.quadrant)) {
      firstByQuadrant.set(row.quadrant, row);
      pending.delete(row.quadrant);
    }
    return null;
  };
  const done = () => pending.size === 0 && rows.size === ids.size;
  const requireColumns = (columns: string[]): string | null => {
    for (const key of ["customer_id", "quadrant"]) {
      if (!columns.includes(key)) return `필수 열 누락: ${key}`;
    }
    return null;
  };

  if (source === "mock") {
    const { path, data } = mockFile();
    const block = isRecord(data) ? data.segments_6plus : undefined;
    if (!isRecord(block) || !Array.isArray(block.columns) || !Array.isArray(block.rows)) {
      return { kind: "violation", source, path, message: "목업 customers.json 에 segments_6plus 가 없습니다." };
    }
    const columns = block.columns.filter((c): c is string => typeof c === "string");
    const missing = requireColumns(columns);
    if (missing !== null) return { kind: "violation", source, path, message: missing };
    for (const [index, raw] of block.rows.entries()) {
      if (!isRecord(raw)) return { kind: "violation", source, path, message: `${index + 1}번째 행이 객체가 아닙니다.` };
      const row: CsvRow = {};
      for (const column of columns) {
        const cell = raw[column];
        if (typeof cell !== "string") {
          return { kind: "violation", source, path, message: `${index + 1}번째 행의 ${column} 이 문자열이 아닙니다.` };
        }
        row[column] = cell;
      }
      const problem = take(row, `${index + 1}번째 행`);
      if (problem !== null) return { kind: "violation", source, path, message: problem };
      if (done()) break;
    }
    return { kind: "ok", source, path, columns, rows, firstByQuadrant };
  }

  const opened = await openLines(name, "csv", source, dir);
  if (opened.kind !== "lines") return opened;
  const { path } = opened;
  let columns: string[] | null = null;
  let idFirst = false;
  let lineNo = 0;
  try {
    for await (const line of opened.lines) {
      lineNo += 1;
      if (columns === null) {
        columns = parseCsvLine(line);
        if (columns === null) return { kind: "violation", source, path, message: "머리 줄을 읽을 수 없습니다." };
        const missing = requireColumns(columns);
        if (missing !== null) return { kind: "violation", source, path, message: missing };
        idFirst = columns[0] === "customer_id";
        continue;
      }
      if (line === "") continue;
      // Cheap skip: once every class has its first row, only the wanted customers' lines are parsed.
      if (pending.size === 0 && idFirst && !line.startsWith('"')) {
        const comma = line.indexOf(",");
        if (!ids.has(comma === -1 ? line : line.slice(0, comma))) continue;
      }
      const fields = parseCsvLine(line);
      if (fields === null || fields.length !== columns.length) {
        return { kind: "violation", source, path, message: `${lineNo}번째 줄의 열 수가 머리 줄과 다르거나 따옴표가 닫히지 않았습니다.` };
      }
      const row: CsvRow = {};
      for (const [index, column] of columns.entries()) row[column] = fields[index];
      const problem = take(row, `${lineNo}번째 줄`);
      if (problem !== null) return { kind: "violation", source, path, message: problem };
      if (done()) break;
    }
  } catch (error) {
    return { kind: "violation", source, path, message: (error as Error).message };
  } finally {
    opened.close();
  }
  if (columns === null) return { kind: "violation", source, path, message: "파일이 비어 있습니다." };
  return { kind: "ok", source, path, columns, rows, firstByQuadrant };
}

/**
 * CATE rows of `ids` at the scoring moment `t0`.
 *
 * `cate.jsonl` carries a customer once per scoring moment (the experiment's t1 and the strategy
 * comparison's t2), so the moment is part of the key: only rows whose `t0` equals the one the
 * segments file was built at are taken. Both strings come from the files and are compared as written.
 *
 * `dir` — see `loadSegmentRows`. The caller reads this file only after `uplift_eval.json`, which
 * names it, has been shown to be of the same run as the customers (`runSupplement`).
 */
export async function loadCateRows(
  name: string,
  ids: ReadonlySet<string>,
  t0: string,
  dir: string = SPRINT_DIR,
): Promise<CateRowsLoad> {
  const source = sprintSource();
  const rows = new Map<string, CateRow>();

  /** Returns a violation message, or null. */
  const take = (record: unknown, where: string): string | null => {
    if (!isRecord(record)) return `${where}: 객체가 아닙니다.`;
    const id = record.customer_id;
    if (typeof id !== "string" || !ids.has(id) || record.t0 !== t0) return null;
    if (rows.has(id)) return `${where}: 같은 고객 · 같은 시점(${id} · ${t0})이 두 번 나옵니다.`;
    rows.set(id, record);
    return null;
  };

  if (source === "mock") {
    const { path, data } = mockFile();
    const list = isRecord(data) ? data.cate : undefined;
    if (!Array.isArray(list)) {
      return { kind: "violation", source, path, message: "목업 customers.json 에 cate 가 없습니다." };
    }
    for (const [index, record] of list.entries()) {
      const problem = take(record, `${index + 1}번째 행`);
      if (problem !== null) return { kind: "violation", source, path, message: problem };
    }
    return { kind: "ok", source, path, rows };
  }

  const opened = await openLines(name, "jsonl", source, dir);
  if (opened.kind !== "lines") return opened;
  const { path } = opened;
  const needles = Array.from(ids, (id) => JSON.stringify(id));
  let lineNo = 0;
  try {
    for await (const line of opened.lines) {
      lineNo += 1;
      if (rows.size === ids.size) break;
      // Only a line that mentions a wanted customer is parsed.
      if (!needles.some((needle) => line.includes(needle))) continue;
      let record: unknown;
      try {
        record = JSON.parse(line) as unknown;
      } catch {
        return { kind: "violation", source, path, message: `${lineNo}번째 줄이 JSON 이 아닙니다.` };
      }
      const problem = take(record, `${lineNo}번째 줄`);
      if (problem !== null) return { kind: "violation", source, path, message: problem };
    }
  } catch (error) {
    return { kind: "violation", source, path, message: (error as Error).message };
  } finally {
    opened.close();
  }
  return { kind: "ok", source, path, rows };
}
