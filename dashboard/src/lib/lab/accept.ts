/**
 * What the engine's exit means for the request that started it (#380 review, 3rd round P3).
 *
 * A lab command on a world is answered "accepted" only when the accepted record of THAT command can be read —
 * `job.json` carrying the command id handed to the front desk. The poll in `./run.ts` checks this while the
 * front desk runs; this function applies the same rule to the other way a request gets answered: the front
 * desk ending first. Exit code 0 is not proof — a front desk that ended "successfully" without leaving this
 * command's record gave the screen nothing to show, and answering `{ ok: true }` would send the form to a
 * world page with no record (or with another command's record).
 *
 *   - exit code other than 0   → the engine's last line, 400 for a refusal (2 · 3), otherwise 500.
 *   - exit code 0, no record needed (the agent writes none) → ok.
 *   - exit code 0, record needed → ok only when the record read after the exit carries this command's id.
 *
 * Kept free of imports so `scripts/check-state-map.mjs` can load it with plain Node.
 */
/** Same shape as `StartResult` in `./run.ts` — declared here too so this file stays free of imports. */
export type StartResult = { ok: true } | { ok: false; status: number; message: string };

/** The sentence a form shows when the front desk ended with code 0 but this command's record is not there. */
export const NO_ACCEPTED_RECORD = "엔진이 이 명령의 접수 기록을 남기지 않고 끝났습니다(종료 코드 0) — 실행됐다고 볼 근거가 없습니다. 대시보드를 띄운 터미널의 출력을 확인합니다.";

/**
 * @param code          the child's exit code (`null` when it was killed by a signal).
 * @param needsRecord   true for a world command (started through the front desk), false for the agent.
 * @param recordJobId   `job_id` of the `job.json` read AFTER the exit — `null` when it is missing or unreadable.
 * @param jobId         the command id this request handed to the front desk.
 * @param lastLine      the last non-empty line the child wrote to stderr.
 */
export function exitAnswer(code: number | null, needsRecord: boolean, recordJobId: unknown, jobId: string, lastLine: string): StartResult {
  if (code !== 0) {
    return { ok: false, status: code === 2 || code === 3 ? 400 : 500, message: lastLine || `엔진이 종료 코드 ${String(code)} 로 끝났습니다` };
  }
  if (!needsRecord) return { ok: true };
  if (typeof recordJobId === "string" && recordJobId.length > 0 && recordJobId === jobId) return { ok: true };
  return { ok: false, status: 500, message: NO_ACCEPTED_RECORD };
}
