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
    status: typeof record.status === "string" ? record.status : "상태 미표기",
    reason: typeof record.reason === "string" && record.reason.length > 0 ? record.reason : null,
  };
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
