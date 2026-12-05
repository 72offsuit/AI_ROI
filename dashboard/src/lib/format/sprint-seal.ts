/**
 * What the sprint result screens say about `sealed` (issue 147 — wording corrected 2026-12-05).
 *
 * `sealed` is a constant. The run loop writes it into the header of every sprint result file
 * (`src/orchestration/run_sprint.py` `_header` → `"sealed": False`, unchanged since #154). It is
 * not derived from the GATE records, and the result files have no field for a GATE 1 · 2 seal
 * status or a GATE 4 verdict — the config hashes under `run_meta.provenance` are not a status.
 * So `false` says one thing only: this record carries no seal verdict.
 *
 * The first wording ("봉인 전 · 잠정 결과", "파라미터·라벨 정의가 확정되기 전의 잠정 값이며, 최종
 * 성능 주장에 쓰지 않습니다") said more than that — that parameters and labels were still open and
 * that the numbers may not be cited. Whether that holds differs from run to run, and the file
 * cannot tell; for the final evaluation run it was false (DR-226 cites its numbers as observations).
 *
 * ★ The absence of a verdict stays visible, in the warning tone it had: `provisional` is the state
 *   of a value that exists and has not been confirmed. Only the claims the file cannot support are
 *   gone. Nothing here reads a GATE record or decides a status (DB-012).
 * ★ Only a literal `true` is "sealed". The loader already refuses a non-boolean `sealed` in the
 *   pipeline files; any other value that reaches here is reported as unstated — never as
 *   `sealed:false`, never as sealed.
 * ★ The sidebar reads no file and renders the same in both sources, so its caption states neither
 *   a run's seal status nor what kind of values the screens hold: "관찰 결과" there sat next to the
 *   mock badge's "실제 실행 결과가 아닙니다" (#367 review). It names the screen group and where the
 *   status is; the header of each screen says results or mock.
 *
 * Pure; exercised by `npm run check:state-map`.
 */

export interface SealNotice {
  /** The chip every sprint screen shows next to the run identity (SprintHeader). */
  chip: { state: "ok" | "provisional"; label: string };
  /** The note under the overview's header. `null` when the file says it is sealed. */
  note: { state: "provisional"; label: string; lines: string[] } | null;
}

export function sealNotice(sealed: unknown, source: "results" | "mock"): SealNotice {
  if (sealed === true) return { chip: { state: "ok", label: "봉인됨 · sealed:true" }, note: null };

  const marker = sealed === false ? "sealed:false" : "sealed 표기 없음";
  const label = `봉인 판정 기록 없음 · ${marker}`;
  if (source === "mock") {
    // The mock badge already says these are not results; "관찰 결과" would contradict it.
    return {
      chip: { state: "provisional", label },
      note: {
        state: "provisional",
        label,
        lines: [`이 목업 기록에는 봉인(GATE) 판정이 없습니다(${marker}). 숫자는 손으로 만든 값입니다.`],
      },
    };
  }
  return {
    chip: { state: "provisional", label: `${label} — 관찰 결과` },
    note: {
      state: "provisional",
      label,
      lines: [
        `이 실행 기록에는 봉인(GATE) 판정이 없습니다(${marker}). 화면의 숫자는 판정이 아니라 이 실행에서 관찰한 결과로 읽습니다.`,
        "봉인 · 판정 상태(GATE 1 · 2 봉인, GATE 4 판정)는 이 결과 파일들에 적혀 있지 않아, 이 화면은 그 상태를 적지 않습니다.",
      ],
    },
  };
}

/**
 * Caption of the sidebar's sprint group. It reads no file and does not know the source, so it names
 * neither a run's seal status nor results-vs-mock — both are in each screen's header.
 */
export const SPRINT_GROUP_CAPTION = "sprint-v0 · 실행 화면 — 봉인 여부는 화면 머리에";
