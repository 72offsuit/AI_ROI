/**
 * What kind of run wrote a sprint result file, and what a block of it may be drawn as
 * (DR-147-loaded-model-run-display).
 *
 * A run started with `--load-models` (the final evaluation run, DR-226) does not fit, tune or
 * choose a model: it scores the models it was handed. Its files therefore have no `models` ·
 * `selection` · `ate`; they carry `fitted_evaluation` and name the run that trained the model.
 * The screens used to read only the training-run keys, so a loaded-model run rendered as rows of
 * "계산 불가" although the file held the scores.
 *
 * ★ Nothing here computes a value. These functions only decide WHICH of the file's own blocks a
 *   screen draws and which sentence explains an absence (DG-3 · DG-5 · DG-14). They are pure and
 *   are exercised by `npm run check:state-map`.
 */

/** True when the file says its model was loaded rather than fitted in this run. */
export function isLoadedRun(file: { model_source?: unknown; loaded_from?: unknown }): boolean {
  const text = (v: unknown) => typeof v === "string" && v.trim().length > 0;
  return text(file.model_source) || text(file.loaded_from);
}

export type BlockState =
  /** The block is there and says `status: "ok"` (or carries no status at all — older blocks). */
  | { kind: "ok" }
  /** The key is absent or not an object. */
  | { kind: "absent" }
  /** The block is there but its own status is not "ok" — its numbers are not drawn (DG-5). */
  | { kind: "not_ok"; status: string; reason: string | null };

/** What `blockState` reports when a block has a `status` key whose value is not a string (e.g. `null`). */
const STATUS_UNSTATED = "상태 미표기";

/**
 * Gate for a result block that may carry its own `status` · `reason`.
 *
 * A block without a `status` key is treated as drawable: `temporal_holdout` and the pre-#303
 * blocks never had one, and refusing them would blank screens that render today. A block WITH a
 * status is drawn only when it is exactly "ok".
 */
export function blockState(block: unknown): BlockState {
  if (typeof block !== "object" || block === null || Array.isArray(block)) return { kind: "absent" };
  const record = block as Record<string, unknown>;
  if (!("status" in record) || record.status === "ok") return { kind: "ok" };
  return {
    kind: "not_ok",
    status: typeof record.status === "string" ? record.status : STATUS_UNSTATED,
    reason: typeof record.reason === "string" && record.reason.length > 0 ? record.reason : null,
  };
}

/** The words for a block or row that is not drawn: "미실행" for `not_run`, otherwise the file's status as written. */
export function notOkLabel(status: string): string {
  if (status === "not_run") return "미실행";
  return status === STATUS_UNSTATED ? STATUS_UNSTATED : `상태 ${status}`;
}

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function stated(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

/**
 * One row of `uplift_eval.fitted_evaluation.by_arm`, gated exactly like a whole block (#359 review).
 *
 * Each arm carries its own `status`. The screen once tested it with `typeof status !== "string"`,
 * which let `status: null` through as "ok" and drew that row's Qini. The rule is `blockState`'s:
 * a row WITHOUT a `status` key is an older row and is drawn; a row whose `status` is present but
 * not exactly "ok" — `null` included — is not drawn and shows its status and reason. A row that is
 * not an object at all is "absent" (a malformed file), never an empty ok.
 * `status: "ok"` with a measured 0 stays drawn — 0 is an honest value.
 */
export function armRowState(row: unknown): BlockState {
  return blockState(row);
}

/** `by_arm` as a list. Anything that is not an array (absent, or the keyed form other blocks use) is no rows. */
export function armRowList<T>(byArm: unknown): T[] {
  return Array.isArray(byArm) ? (byArm as T[]) : [];
}

/**
 * True when the per-arm table really shows at least one Qini number: a drawable row with a finite
 * `qini`. The Qini-curve section points readers to that table only then (#359 review) — rows that
 * are all `not_run` · status-less-null · without a number would make "the values are above" false.
 */
export function showsArmQini(rows: readonly unknown[]): boolean {
  return rows.some(
    (row) => armRowState(row).kind === "ok" && finite((row as { qini?: unknown }).qini),
  );
}

export type RunMatch =
  /** Both files state a run ID and it is the same string. */
  | "same"
  /** At least one of them states none (absent, blank, or not a string) — nothing is established. */
  | "unstated"
  /** Both state one and they differ. */
  | "different";

/**
 * Do two result files say they belong to the same run? The one rule every cross-file join uses
 * (`abSupplement`, `runSupplement`).
 *
 * ★ Two blanks are NOT a match. `"" === ""` and `undefined === undefined` are true in the language
 *   and prove nothing about the files — what is not written is not evidence.
 */
export function runMatch(a: unknown, b: unknown): RunMatch {
  if (!stated(a) || !stated(b)) return "unstated";
  return a === b ? "same" : "different";
}

export type RunMetaVerdict =
  /**
   * run_meta.json is absent or unreadable. The file is still shown on its own screen, but NOTHING
   * has been established about which run it belongs to — a screen that joins files must not read
   * this as "same run".
   */
  | { kind: "unchecked" }
  | { kind: "same" }
  | { kind: "mismatch"; expected: string; found: string };

/**
 * What the loader concludes about one pipeline file from run_meta.json (`loadSprint` step 3).
 *
 * Kept here, pure, because of what it does NOT conclude: with run_meta missing or malformed the
 * loader lets every file through so that single-file screens keep working. The #359 and #363
 * reviews both found a screen treating those let-through files as files of one run.
 */
export function runMetaVerdict(
  meta: { kind: string; artifact?: { run_id?: unknown } | null },
  fileRunId: unknown,
): RunMetaVerdict {
  if (meta.kind !== "ok" || typeof meta.artifact !== "object" || meta.artifact === null) return { kind: "unchecked" };
  const expected = meta.artifact.run_id;
  return expected === fileRunId
    ? { kind: "same" }
    : { kind: "mismatch", expected: expected as string, found: fileRunId as string };
}

/** A second file as the loader handed it over — only the parts the join rule looks at. */
export type SupplementLoad<T> =
  | { kind: "ok"; artifact: T }
  | { kind: "missing" }
  | { kind: "run-id-mismatch" }
  | { kind: "violation"; message?: string };

export type RunSupplement<T> =
  /** The file states the same run as the anchor — its values may be attached. */
  | { kind: "ok"; file: T }
  /** It does not, or cannot be shown to. Nothing of the file is handed on; `why` is shown in its place. */
  | { kind: "refused"; why: string };

/**
 * May a screen attach values of a SECOND result file to what an anchor file shows? (#363 review)
 *
 * The customer contrast screen draws customers of `segments.json` and attaches to each card the
 * per-customer explanation of `churn_eval.json` and the per-arm effects named by `uplift_eval.json`.
 * Those are joined by customer ID, so a file of another run joins just as smoothly — the review
 * rendered exactly that: with run_meta.json missing, and again with it malformed, another run's
 * SHAP · CATE appeared on "this run's" card (see `runMetaVerdict` for why the loader lets it through).
 *
 * The rule is `abSupplement`'s: the two files are compared directly, and the second file is handed
 * on only when BOTH state a non-empty run ID and it is the same. Missing evidence is a refusal, not
 * a pass. The refused branch carries no part of the file, so a screen that goes through this
 * function cannot draw a refused file's values by accident.
 */
export function runSupplement<T extends { run_id?: unknown }>(
  anchor: { run_id?: unknown },
  load: SupplementLoad<T>,
  names: { anchor: string; other: string },
): RunSupplement<T> {
  if (load.kind === "missing") return { kind: "refused", why: `${names.other} 이 없습니다` };
  if (load.kind === "run-id-mismatch") {
    return { kind: "refused", why: `${names.other} 의 실행 ID(run_id)가 run_meta.json 과 다릅니다 — 다른 실행의 값입니다` };
  }
  if (load.kind !== "ok" || typeof load.artifact !== "object" || load.artifact === null) {
    const detail = load.kind === "violation" && stated(load.message) ? ` — ${load.message}` : "";
    return { kind: "refused", why: `${names.other} 을 읽지 못했습니다${detail}` };
  }
  const match = runMatch(anchor.run_id, load.artifact.run_id);
  if (match === "unstated") {
    return { kind: "refused", why: "두 파일 중 실행 ID(run_id)가 적혀 있지 않은 것이 있어 같은 실행인지 확인할 수 없습니다" };
  }
  if (match === "different") {
    return { kind: "refused", why: `${names.other} 의 실행 ID(run_id)가 ${names.anchor} 과 다릅니다 — 다른 실행의 값입니다` };
  }
  return { kind: "ok", file: load.artifact };
}

export type AbSupplement =
  /** The two files state the same run, the same outcome and the same outcome window. */
  | { kind: "ok" }
  /** They do not, or one of them does not say — the A/B values are not copied. `why` is shown. */
  | { kind: "refused"; why: string };

/**
 * May the Uplift screen copy the A/B file's per-arm differences into its empty ATE slot? (#359 review)
 *
 * A loaded-model run writes no `ate`, so the screen shows `ab_test.json`'s difference vs control and
 * says where it came from. That is only honest if both files describe the same thing, and the
 * loader cannot be relied on for it: `loadSprint` compares a file's `run_id` with `run_meta.json`,
 * but when run_meta is missing or malformed it deliberately still shows each file on its own
 * screen — so two files of different runs can both arrive as "ok". This screen therefore compares
 * the two files directly, and copies nothing unless ALL of these are stated and equal:
 *
 *   run_id                non-empty in both — the same run
 *   primary_outcome       non-empty in both — the same outcome, e.g. "retention"
 *   outcome_window_days   a positive number in both — the window that defines the outcome
 *                         (a 42-day and a 28-day repurchase rate are different quantities)
 *
 * Missing evidence is a refusal, not a pass. The single-file screens are unaffected.
 */
export function abSupplement(
  uplift: { run_id?: unknown; primary_outcome?: unknown; outcome_window_days?: unknown },
  ab: { run_id?: unknown; primary_outcome?: unknown; outcome_window_days?: unknown } | null | undefined,
): AbSupplement {
  if (typeof ab !== "object" || ab === null) {
    return { kind: "refused", why: "A/B 결과 파일(ab_test.json)을 읽지 못했습니다" };
  }
  const run = runMatch(uplift.run_id, ab.run_id);
  if (run === "unstated") {
    return { kind: "refused", why: "두 파일 중 실행 ID(run_id)가 적혀 있지 않은 것이 있어 같은 실행인지 확인할 수 없습니다" };
  }
  if (run === "different") {
    return { kind: "refused", why: "ab_test.json 의 실행 ID(run_id)가 이 파일과 다릅니다 — 다른 실행의 값입니다" };
  }
  if (!stated(uplift.primary_outcome) || !stated(ab.primary_outcome)) {
    return { kind: "refused", why: "두 파일 중 비교한 결과(primary_outcome)가 적혀 있지 않은 것이 있습니다" };
  }
  if (uplift.primary_outcome !== ab.primary_outcome) {
    return { kind: "refused", why: "두 파일이 비교한 결과(primary_outcome)가 다릅니다" };
  }
  const positive = (v: unknown) => finite(v) && v > 0;
  if (!positive(uplift.outcome_window_days) || !positive(ab.outcome_window_days)) {
    return { kind: "refused", why: "두 파일 중 결과 기간(outcome_window_days)이 적혀 있지 않은 것이 있습니다" };
  }
  if (uplift.outcome_window_days !== ab.outcome_window_days) {
    return { kind: "refused", why: "두 파일의 결과 기간(outcome_window_days)이 다릅니다 — 같은 이름이어도 다른 결과입니다" };
  }
  return { kind: "ok" };
}

/**
 * The sentence shown under a ROI slot that has no number — the producer's own words.
 *
 * `roi_status` says why the ratio is undefined ("계산 불가 — 추가 마케팅비 ≤ 0") and
 * `roi_case_note` says which case it is ("S1 보다 비용 절감 · 더 큰 이익 — …"). Without them the
 * column read as a broken screen: every strategy "계산 불가" and no reason in sight (DG-14).
 * Returns null when the file gives neither — the screen then shows only "계산 불가", as before.
 */
export function roiReason(row: { roi_status?: unknown; roi_case_note?: unknown }): string | null {
  const parts: string[] = [];
  if (typeof row.roi_status === "string" && row.roi_status.length > 0 && row.roi_status !== "ok") {
    parts.push(row.roi_status);
  }
  if (typeof row.roi_case_note === "string" && row.roi_case_note.length > 0) parts.push(row.roi_case_note);
  return parts.length === 0 ? null : parts.join(" · ");
}

/**
 * A bare PNG file name the run wrote next to its JSON files (e.g. `shap_summary.png`), or null.
 *
 * The name comes from a result file, so it is checked before it is joined to a path: no
 * separators, no leading dot, `.png` only. Anything else is not read (DG-1 — and the path
 * whitelist in `paths.ts` still applies afterwards).
 */
export function sprintImageName(file: unknown): string | null {
  if (typeof file !== "string") return null;
  return /^[A-Za-z0-9][A-Za-z0-9_-]*\.png$/.test(file) ? file : null;
}
