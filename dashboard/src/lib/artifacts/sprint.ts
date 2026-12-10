/**
 * Loads the sprint-v0 result files (issue 147).
 *
 * Source is chosen once, explicitly, by `AIROI_SPRINT_SOURCE`:
 *
 *   unset / anything else   `results/sprint-v0/latest/` through the DB-014 whitelist
 *   `mock`                  the hand-made files in `dashboard/fixtures/sprint-v0/`
 *                           — or `dashboard/fixtures/sprint-v0-loaded/` when `AIROI_SPRINT_MOCK_SET=loaded`:
 *                           the same screens fed by a run that scored loaded models (`--load-models`)
 *                           instead of fitting them (DR-147-loaded-model-run-display)
 *
 * ★ There is no automatic fallback from results to mock. A missing real file renders
 *   as "미생성"; it never quietly turns into a mock value. The two are only ever mixed
 *   by a person setting the variable, and then every screen carries the 목업 badge.
 *
 * ★ Mock files are bundled through static JSON imports, not read from disk, so this
 *   module never opens a path outside `results/` (DG-1). Real files go through
 *   `resolveArtifactPath()`, which also enforces the symlink guard of issue #64.
 *
 * Reading order mirrors read.ts for the parts that apply:
 *   1. file absent                -> "missing" (미생성), not an empty screen
 *   2. header keys present        -> otherwise "violation"
 *   3. run_id equals run_meta's   -> otherwise "run-id-mismatch"; values of two runs are
 *                                    never put on one screen
 */
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

import { runMetaVerdict, sprintImageName } from "../format/sprint-run";
import { pinArtifactDir, resolveArtifactPath } from "./paths";
import type { RunMeta, SprintFileName, SprintFiles } from "./sprint-types";

import mockRunMeta from "../../../fixtures/sprint-v0/run_meta.json";
import mockChurn from "../../../fixtures/sprint-v0/churn_eval.json";
import mockClv from "../../../fixtures/sprint-v0/clv_eval.json";
import mockUplift from "../../../fixtures/sprint-v0/uplift_eval.json";
import mockSegments from "../../../fixtures/sprint-v0/segments.json";
import mockStrategy from "../../../fixtures/sprint-v0/strategy_comparison.json";
import mockAb from "../../../fixtures/sprint-v0/ab_test.json";
import mockCohort from "../../../fixtures/sprint-v0/cohort_journey.json";
import loadedRunMeta from "../../../fixtures/sprint-v0-loaded/run_meta.json";
import loadedChurn from "../../../fixtures/sprint-v0-loaded/churn_eval.json";
import loadedClv from "../../../fixtures/sprint-v0-loaded/clv_eval.json";
import loadedUplift from "../../../fixtures/sprint-v0-loaded/uplift_eval.json";
import loadedSegments from "../../../fixtures/sprint-v0-loaded/segments.json";
import loadedStrategy from "../../../fixtures/sprint-v0-loaded/strategy_comparison.json";
import loadedAb from "../../../fixtures/sprint-v0-loaded/ab_test.json";
import loadedCohort from "../../../fixtures/sprint-v0-loaded/cohort_journey.json";

export type SprintSource = "results" | "mock";

export const SPRINT_DIR = "results/sprint-v0/latest";

/**
 * ★ `realism_report` has no mock (#163, PR #291 review R1). Its research-side original and the old
 *   fixture copy carry measured treatment effects and the true quadrant mix, which the system team
 *   may not read. In mock mode the grounding screen therefore shows "미생성" — the same as a results
 *   run without the public version (`docs/research/realism_public.json`).
 */
const MOCK: Partial<Record<SprintFileName, unknown>> = {
  run_meta: mockRunMeta,
  churn_eval: mockChurn,
  clv_eval: mockClv,
  uplift_eval: mockUplift,
  segments: mockSegments,
  strategy_comparison: mockStrategy,
  ab_test: mockAb,
  cohort_journey: mockCohort,
};

/**
 * The second hand-made set: a run that scored loaded models. Its churn · clv · uplift files have no
 * `models` · `selection` · `ate` and carry `fitted_evaluation` instead; every ROI is undefined and
 * says why. The values are made up — nothing here is copied from a real run.
 */
const MOCK_LOADED: Partial<Record<SprintFileName, unknown>> = {
  run_meta: loadedRunMeta,
  churn_eval: loadedChurn,
  clv_eval: loadedClv,
  uplift_eval: loadedUplift,
  segments: loadedSegments,
  strategy_comparison: loadedStrategy,
  ab_test: loadedAb,
  cohort_journey: loadedCohort,
};

/** Name of the hand-made set `mock` reads — also used by the customer rows loader (sprint-customers.ts). */
export function sprintMockSetName(): "default" | "loaded" {
  const flag = process.env.AIROI_SPRINT_MOCK_SET;
  return typeof flag === "string" && flag.trim() === "loaded" ? "loaded" : "default";
}

/** Which hand-made set `mock` reads. Chosen explicitly, like the source itself — never inferred. */
function mockSet(): { dir: string; files: Partial<Record<SprintFileName, unknown>> } {
  return sprintMockSetName() === "loaded"
    ? { dir: "dashboard/fixtures/sprint-v0-loaded", files: MOCK_LOADED }
    : { dir: "dashboard/fixtures/sprint-v0", files: MOCK };
}

/** Files produced by the pipeline run. `realism_report` is the run loop's copy of the public research version. */
const RUN_FILES: ReadonlySet<SprintFileName> = new Set([
  "run_meta",
  "churn_eval",
  "clv_eval",
  "uplift_eval",
  "segments",
  "strategy_comparison",
  "ab_test",
  // Not written by the run loop either: `python -m src.decision.clv_distribution_report` (SRS DB-006). Same header,
  // same run_id check. It has no mock — in mock mode the screen says 미생성, like the grounding screen.
  "clv_distribution",
  // Not written by the run loop: `python -m src.decision.cohort_report` writes it into the run folder (#221).
  // It carries the same header and run_id, so it is checked against run_meta like the others.
  "cohort_journey",
]);

export function sprintSource(): SprintSource {
  const flag = process.env.AIROI_SPRINT_SOURCE;
  return typeof flag === "string" && flag.trim() === "mock" ? "mock" : "results";
}

export type SprintLoad<K extends SprintFileName> =
  | { kind: "ok"; source: SprintSource; path: string; artifact: SprintFiles[K] }
  | { kind: "missing"; source: SprintSource; path: string }
  | { kind: "run-id-mismatch"; source: SprintSource; path: string; expected: string; found: string }
  | { kind: "violation"; source: SprintSource; path: string; message: string };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * The run folder `latest` points at right now, as a results-relative path — resolved ONCE so that
 * a request which reads several files reads all of them from the same folder (#363 review).
 *
 * `latest` is a symlink the run loop re-points atomically when a run finishes. Read through the
 * link file by file, a request that straddles that moment gets files of two runs; the JSON files
 * would give that away by their `run_id`, the per-customer CSV · JSONL rows cannot. A screen that
 * joins files therefore calls this once and hands the result to every loader of the request.
 *
 * ★ When `latest` is a real directory (the run loop's fallback where links cannot be made: it
 *   copies the files in), there is nothing to follow and the path comes back unchanged — a copy
 *   rewritten in place mid-request is not covered. The `run_id` comparison of `runSupplement` still is.
 * ★ Never turns an error into a different one: if the link cannot be resolved (absent, or it
 *   leaves `results/`), the `latest` path is returned and each read reports what it reports today.
 * ★ Mock mode reads nothing from disk, so there is nothing to pin.
 */
export function pinSprintDir(): string {
  if (sprintSource() === "mock") return SPRINT_DIR;
  try {
    return pinArtifactDir(SPRINT_DIR);
  } catch {
    return SPRINT_DIR;
  }
}

function pathOf(file: SprintFileName, source: SprintSource, dir: string): string {
  return source === "mock" ? `${mockSet().dir}/${file}.json` : `${dir}/${file}.json`;
}

async function readRaw(file: SprintFileName, source: SprintSource, dir: string): Promise<unknown | undefined> {
  if (source === "mock") return mockSet().files[file];
  const relative = pathOf(file, source, dir);
  let text: string;
  try {
    text = await readFile(resolveArtifactPath(relative), "utf8");
  } catch (error) {
    // Only "not there" is an absence. Permissions, I/O and isolation errors propagate.
    if (isRecord(error) && error.code === "ENOENT") return undefined;
    throw error;
  }
  return JSON.parse(text) as unknown;
}

/** Steps 1 and 2 for one file, without the run_id comparison. */
async function loadOne<K extends SprintFileName>(
  file: K,
  source: SprintSource,
  dir: string = SPRINT_DIR,
): Promise<SprintLoad<K>> {
  const path = pathOf(file, source, dir);
  let raw: unknown | undefined;
  try {
    raw = await readRaw(file, source, dir);
  } catch (error) {
    return { kind: "violation", source, path, message: (error as Error).message };
  }
  if (raw === undefined) return { kind: "missing", source, path };
  if (!isRecord(raw)) {
    return { kind: "violation", source, path, message: "최상위가 객체가 아닙니다." };
  }
  if (RUN_FILES.has(file)) {
    for (const key of ["sprint", "sealed", "run_id", "generated_at"]) {
      if (!(key in raw)) {
        return { kind: "violation", source, path, message: `공통 머리 키 누락: ${key}` };
      }
    }
    if (typeof raw.sealed !== "boolean") {
      return { kind: "violation", source, path, message: "sealed 가 boolean 이 아닙니다." };
    }
  }
  return { kind: "ok", source, path, artifact: raw as unknown as SprintFiles[K] };
}

export async function loadRunMeta(): Promise<SprintLoad<"run_meta">> {
  return loadOne("run_meta", sprintSource());
}

/**
 * Loads one file and, for pipeline files, checks it belongs to the same run as
 * `run_meta.json`. If run_meta itself is absent the comparison cannot be made; the file
 * is still shown, and the page header says run_meta is 미생성.
 *
 * ★ "ok" therefore does NOT mean "of the same run as the other files" — with run_meta missing or
 *   malformed nothing was compared (`runMetaVerdict` → "unchecked"). A screen that puts values of
 *   two files together compares the two files itself (`abSupplement` · `runSupplement`).
 *
 * `dir` is the folder to read from — `latest` unless the caller pinned the request to the run
 * folder behind it (`pinSprintDir`). run_meta.json is read from the same folder.
 */
export async function loadSprint<K extends SprintFileName>(
  file: K,
  dir: string = SPRINT_DIR,
): Promise<SprintLoad<K>> {
  const source = sprintSource();
  const result = await loadOne(file, source, dir);
  if (result.kind !== "ok" || file === "run_meta" || !RUN_FILES.has(file)) return result;

  const meta = await loadOne("run_meta", source, dir);
  const verdict = runMetaVerdict(
    meta.kind === "ok" ? { kind: "ok", artifact: meta.artifact as RunMeta } : { kind: meta.kind },
    (result.artifact as { run_id?: unknown }).run_id,
  );
  if (verdict.kind === "mismatch") {
    return { kind: "run-id-mismatch", source, path: result.path, expected: verdict.expected, found: verdict.found };
  }
  return result;
}

/**
 * A picture the run wrote next to its JSON files (`shap_summary.png`), for a server-rendered `<img>`.
 *
 * ★ The file name comes from a result file (`churn_eval.shap_summary.file`), so it is checked twice:
 *   `sprintImageName()` accepts only a bare `*.png` name, and `resolveArtifactPath()` then applies
 *   the `results/` whitelist and the symlink guard of issue #64. Nothing outside the run folder
 *   can be named.
 * ★ The bytes are shown as they are. The size cap and the PNG signature check only refuse a file
 *   that is not what the result file said it was — they do not alter it.
 * ★ Mock sets carry no pictures, so mock mode reports "missing" instead of reading from disk (DG-1).
 * ★ `dir` is the folder to read from — `latest` unless the caller pinned the request (`pinSprintDir`), so a picture
 *   and the JSON that names it come from one run folder. `sha256` is the digest of the bytes read; a screen whose
 *   JSON carries the picture's digest compares the two (#376 review P3).
 */
export type SprintImage =
  | { kind: "ok"; path: string; dataUri: string; sha256: string }
  | { kind: "missing"; path: string }
  | { kind: "unavailable"; path: string; message: string };

const MAX_IMAGE_BYTES = 2 * 1024 * 1024;
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

export async function loadSprintImage(name: string, dir: string = SPRINT_DIR): Promise<SprintImage> {
  const source = sprintSource();
  const safe = sprintImageName(name);
  if (source === "mock") return { kind: "missing", path: `${mockSet().dir}/${name}` };
  const path = `${dir}/${name}`;
  if (safe === null) {
    return { kind: "unavailable", path, message: "그림 파일 이름이 허용 형식(이름.png)이 아닙니다." };
  }
  let bytes: Buffer;
  try {
    bytes = await readFile(resolveArtifactPath(path));
  } catch (error) {
    if (isRecord(error) && error.code === "ENOENT") return { kind: "missing", path };
    return { kind: "unavailable", path, message: (error as Error).message };
  }
  if (bytes.length > MAX_IMAGE_BYTES) {
    return { kind: "unavailable", path, message: "그림 파일이 2MB 를 넘어 싣지 않습니다." };
  }
  if (!PNG_SIGNATURE.every((byte, i) => bytes[i] === byte)) {
    return { kind: "unavailable", path, message: "PNG 파일이 아닙니다." };
  }
  return {
    kind: "ok",
    path,
    dataUri: `data:image/png;base64,${bytes.toString("base64")}`,
    sha256: createHash("sha256").update(bytes).digest("hex"),
  };
}
