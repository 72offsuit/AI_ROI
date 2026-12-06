/**
 * Uplift (issue 147): arm sizes, ATE with 95% CI per treatment, Qini/AUUC/uplift@k per
 * model, Qini curves. Arm and model order is the file's order.
 *
 * The ATE is a difference in the file's `primary_outcome` (#299) — the note names it from the
 * file and says so when the file does not.
 *
 * A run that scored a loaded model (`--load-models`) writes no `ate` · `models`. It is drawn from
 * `fitted_evaluation.by_arm`; the per-arm difference vs control is copied from the same run's
 * `ab_test.json` and labelled as such; every table it cannot fill says why
 * (DR-147-loaded-model-run-display).
 */
import type { Metadata } from "next";
import Link from "next/link";

import { loadSprint, sprintSource } from "@/lib/artifacts/sprint";
import { fmtDec, fmtInt, fmtInterval, fmtSigned, isNum, outcomeName } from "@/lib/format/sprint";
import {
  abSupplement,
  armRowList,
  armRowState,
  blockState,
  isLoadedRun,
  notOkLabel,
  showsArmQini,
} from "@/lib/format/sprint-run";
import { StateChip } from "@/components/StateChip";
import { CurveChart, IntervalChart } from "@/components/sprint/charts";
import { Section, SprintGate, SprintHeader, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { KindTag, Txt, Val } from "@/components/sprint/Value";
import type { UpliftEval } from "@/lib/artifacts/sprint-types";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "스프린트 결과 · Uplift" };

type SelectionState = "selected" | "not_selected" | "loaded" | "absent";

/**
 * How the fitted method was decided, from metadata the file already has (#320 review): a loaded
 * model, a Validation-Qini choice, or no usable Validation Qini (the run then fits the default).
 */
function selectionState(a: UpliftEval): SelectionState {
  if (a.model_source || a.loaded_from) return "loaded";
  const sel = a.best_method_selection;
  if (!sel) return "absent";
  if (sel.best_method == null || a.tuning_report?.selection_ok === false) return "not_selected";
  return "selected";
}

function selectionNote(a: UpliftEval, state: SelectionState): string {
  const sel = a.best_method_selection;
  if (state === "loaded") {
    return `불러온 모델입니다 — 이 실행에서 다시 고르지 않았습니다(학습 실행 ${a.trained_run ?? "—"}).`;
  }
  if (state === "absent") return "이 결과 파일에는 학습 방법을 고른 기록이 없습니다.";
  if (state === "not_selected") {
    const why = a.tuning_report?.selection_reason ?? sel?.reason ?? "유효한 Validation Qini 가 없습니다";
    return `Validation Qini 로 고르지 못했습니다 — ${why}. 학습 방법은 기본값이고, 아래 '모델 비교'의 Test 지표도 선택 근거가 아닙니다.`;
  }
  const test = "'모델 비교'의 Test 지표는 고른 뒤 보고만 합니다(DR-303).";
  const grid = sel?.tuning?.grid;
  if (!Array.isArray(grid)) {
    return `학습 데이터 안에서 다시 떼어 낸 Validation 의 Qini 로 메타러너를 골랐습니다. 이 결과 파일에는 규제 선택 기록이 없어 아래 표는 메타러너별 점수만 보여 줍니다. ${test}`;
  }
  const learner = sel?.base_learner;
  let shown = "고른 규제";
  if (sel?.base_learner_is_current) {
    shown = "현행 규제";
  } else if (learner && Object.keys(learner).length > 0) {
    shown = `규제 ${Object.entries(learner)
      .map(([k, v]) => `${k}=${String(v)}`)
      .join(" · ")}`;
  }
  if (sel?.tuning?.enabled === false) {
    return `학습 데이터 안에서 다시 떼어 낸 Validation 의 Qini 로 메타러너를 골랐습니다(규제 후보가 하나라 규제는 고르지 않았습니다). 아래 표는 ${shown}에서의 메타러너별 점수입니다. ${test}`;
  }
  return `학습 데이터 안에서 다시 떼어 낸 Validation 의 Qini 로 메타러너 × 규제를 함께 골랐습니다. 아래 표는 ${shown}에서의 메타러너별 점수이고, 메타러너 × 규제 ${grid.length}개 조합 전체는 결과 파일의 tuning.grid 에 있습니다. ${test}`;
}

/** Same wording as the decision module's `selection_basis(arm, joint=False)` (#320 review). */
const SINGLE_BASIS_TAIL = "메타러너만(규제 후보 1개로 고정), 동점은 앞선 메타러너 · DR-217-uplift-tuning";

/**
 * The basis caption. With a single regularization candidate (`tuning.enabled === false`) only the
 * meta-learner was chosen, but files written before the #320 fix still say "메타러너 × 규제를 함께" —
 * keep the head (validation share · arm) and replace the rest. Other records show the file's text.
 */
function basisText(a: UpliftEval): string | null | undefined {
  const sel = a.best_method_selection;
  const basis = sel?.basis;
  if (typeof basis !== "string" || !Array.isArray(sel?.tuning?.grid) || sel?.tuning?.enabled !== false) {
    return basis;
  }
  return `${basis.split(" — ")[0]} — ${SINGLE_BASIS_TAIL}`;
}

export default async function UpliftPage() {
  const source = sprintSource();
  const up = await loadSprint("uplift_eval");

  if (up.kind !== "ok") {
    return (
      <div className="flex flex-col gap-lg">
        <SprintHeader title="Uplift" description="처치 효과(ATE)와 Uplift 모델 비교" source={source} header={null} />
        <SprintGate result={up} />
      </div>
    );
  }
  const a = up.artifact;
  const ate = Object.entries(a.ate ?? {});
  const models = a.models ?? [];
  const ks = Array.from(new Set(models.flatMap((m) => Object.keys(m.uplift_at_k ?? {}))));
  const outcome = outcomeName(a.primary_outcome, a.outcome_window_days);
  const state = selectionState(a);
  // 불러온 모델 실행(--load-models): ate · models 가 없고 fitted_evaluation.by_arm 이 있다.
  const loaded = isLoadedRun(a);
  const armCounts = Object.entries(a.arms ?? a.arm_counts ?? {});
  const fitted = a.fitted_evaluation ?? null;
  const fittedState = blockState(fitted);
  type ArmRow = NonNullable<NonNullable<UpliftEval["fitted_evaluation"]>["by_arm"]>[number];
  // 처치 행마다 블록과 같은 상태 규칙을 쓴다(armRowState = blockState) — status 키가 없는 구형 행은 그리고,
  // 키가 있는데 정확히 "ok" 가 아니면(null 포함) 그 줄의 숫자를 그리지 않는다(#359 리뷰 · DG-5).
  const byArm = (fittedState.kind === "ok" ? armRowList<ArmRow | null>(fitted?.by_arm) : []).map((row) => ({
    row,
    state: armRowState(row),
  }));
  const fittedKs = Array.from(
    new Set(byArm.flatMap(({ row, state }) => (state.kind === "ok" ? Object.keys(row?.uplift_at_k ?? {}) : []))),
  );
  const armQiniShown = showsArmQini(byArm.map(({ row }) => row));
  const testState = blockState(a.test_report);
  // uplift_eval 에 ate 가 없을 때만 ab_test.json 을 읽는다. loadSprint 는 run_meta 가 없거나 계약 위반이면 파일을
  // 그대로 돌려주므로(개별 화면 표시용) 여기서 두 파일을 직접 대조한다 — 실행 ID · 결과 이름 · 결과 기간이 모두
  // 적혀 있고 같을 때만 값을 옮긴다. 근거가 부족하면 옮기지 않고 사유와 함께 A/B 화면으로 안내한다(#359 리뷰).
  const ab = ate.length === 0 ? await loadSprint("ab_test") : null;
  const abCheck = ab === null ? null : abSupplement(a, ab.kind === "ok" ? ab.artifact : null);
  const abRows =
    ab !== null && ab.kind === "ok" && abCheck?.kind === "ok"
      ? (ab.artifact.arms ?? []).filter((r) => isNum(r.diff_vs_control) || Array.isArray(r.ci95))
      : [];

  return (
    <div className="flex flex-col gap-lg">
      <SprintHeader
        title="Uplift"
        description="무작위 배정된 처치군별 평균 처치 효과(ATE)와, 누구에게 처치할지 고르는 Uplift 모델의 Qini·AUUC 를 비교합니다."
        source={source}
        header={a}
      />

      <Section title="배정 규모">
        <dl className="flex flex-wrap gap-x-xl gap-y-sm">
          <div>
            <dt className="text-label-md text-text-secondary">전체 n</dt>
            <dd className="text-headline-sm text-text">
              <Val text={fmtInt(a.n)} />
            </dd>
          </div>
          {armCounts.map(([arm, n]) => (
            <div key={arm}>
              <dt className="text-label-md text-text-secondary">{arm}</dt>
              <dd className="text-headline-sm text-text">
                <Val text={fmtInt(n)} />
              </dd>
            </div>
          ))}
        </dl>
      </Section>

      <Section
        title="평균 처치 효과 (ATE · 95% 신뢰구간)"
        note={`${
          outcome.label === null
            ? "대조군(T0) 대비 차이입니다. 어느 결과의 차이인지 파일에 적혀 있지 않습니다."
            : `대조군(T0) 대비 ${outcome.label} 차이입니다.`
        } 구간이 0 을 포함하면 효과가 있다고 말할 수 없습니다.`}
      >
        {ate.length === 0 && abRows.length > 0 ? (
          <>
            <p className="text-body-sm text-text">
              이 실행의 uplift_eval.json 에는 ATE 가 없습니다{loaded ? "(불러온 모델 실행)" : ""}. 아래는 같은 실행의 A/B
              결과 파일(ab_test.json)에 적힌 대조군 대비 차이와 95% 신뢰구간을 그대로 옮긴 것입니다 — 두 파일의 실행
              ID(run_id) · 비교한 결과 · 결과 기간이 같다고 적혀 있습니다. 검정 방법과 보정 p 값은{" "}
              <Link href="/sprint/ab" className="text-primary underline" prefetch={false}>
                A/B 화면
              </Link>
              에 있습니다.
            </p>
            <IntervalChart
              ariaLabel="처치별 대조군 대비 차이와 95% 신뢰구간 (A/B 결과 파일)"
              rows={abRows.map((r) => {
                const lo = Array.isArray(r.ci95) && isNum(r.ci95[0]) ? r.ci95[0] : null;
                const hi = Array.isArray(r.ci95) && isNum(r.ci95[1]) ? r.ci95[1] : null;
                const v = fmtSigned(r.diff_vs_control);
                const ci = fmtInterval(r.ci95, (x) => fmtSigned(x));
                return {
                  key: r.arm,
                  label: r.arm,
                  value: isNum(r.diff_vs_control) ? r.diff_vs_control : null,
                  lo,
                  hi,
                  display: v === null ? null : `${v} ${ci === null ? "" : ci}`.trim(),
                };
              })}
            />
            <TableWrap label="대조군 대비 차이 표 (A/B 결과 파일)">
              <thead>
                <tr>
                  <th className={TH}>처치</th>
                  <th className={THR}>대조군 대비 차이 (ab_test.json)</th>
                  <th className={THR}>95% CI</th>
                </tr>
              </thead>
              <tbody>
                {abRows.map((r) => (
                  <tr key={r.arm}>
                    <td className={TD}>{r.arm}</td>
                    <td className={TDR}>
                      <Val text={fmtSigned(r.diff_vs_control)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInterval(r.ci95, (x) => fmtSigned(x))} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          </>
        ) : ate.length === 0 ? (
          <div className="flex flex-col gap-xs">
            <div>
              <Val text={null} />
            </div>
            <p className="text-body-sm text-text">
              이 결과 파일에 ATE 가 없습니다{loaded ? "(불러온 모델 실행)" : ""}.
              {abCheck?.kind === "refused"
                ? ` A/B 결과 파일의 값은 이 화면에 옮기지 않았습니다 — ${abCheck.why}.`
                : ""}{" "}
              처치군별 대조군 대비 차이는{" "}
              <Link href="/sprint/ab" className="text-primary underline" prefetch={false}>
                A/B 화면
              </Link>
              에서 확인합니다.
            </p>
          </div>
        ) : (
          <>
            <IntervalChart
              ariaLabel="처치별 ATE 점추정과 95% 신뢰구간"
              rows={ate.map(([arm, e]) => {
                const lo = Array.isArray(e?.ci95) && isNum(e?.ci95?.[0]) ? (e?.ci95?.[0] as number) : null;
                const hi = Array.isArray(e?.ci95) && isNum(e?.ci95?.[1]) ? (e?.ci95?.[1] as number) : null;
                const v = fmtSigned(e?.value);
                const ci = fmtInterval(e?.ci95, (x) => fmtSigned(x));
                return {
                  key: arm,
                  label: arm,
                  value: isNum(e?.value) ? (e?.value as number) : null,
                  lo,
                  hi,
                  display: v === null ? null : `${v} ${ci === null ? "" : ci}`.trim(),
                };
              })}
            />
            <TableWrap label="ATE 표">
              <thead>
                <tr>
                  <th className={TH}>처치</th>
                  <th className={THR}>ATE</th>
                  <th className={THR}>95% CI</th>
                </tr>
              </thead>
              <tbody>
                {ate.map(([arm, e]) => (
                  <tr key={arm}>
                    <td className={TD}>{arm}</td>
                    <td className={TDR}>
                      <Val text={fmtSigned(e?.value)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInterval(e?.ci95, (x) => fmtSigned(x))} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          </>
        )}
      </Section>

      <Section title="모델 선택" note={selectionNote(a, state)}>
        <p className="text-body-sm text-text">
          학습 방법 · <Txt text={a.fitted_method} /> (
          <Txt text={a.fitted_method_source} />)
        </p>
        {state === "selected" && a.best_method_selection?.validation_qini ? (
          <TableWrap label="Uplift 후보별 Validation Qini 표">
            <thead>
              <tr>
                <th className={TH}>방법</th>
                <th className={THR}>Validation Qini (선택 점수)</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(a.best_method_selection.validation_qini).map(([name, value]) => (
                <tr key={name}>
                  <td className={TD}>
                    {name}
                    {name === a.best_method_selection?.best_method ? " (확정)" : ""}
                  </td>
                  <td className={TDR}>
                    <Val text={fmtDec(value, 4)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        ) : null}
        {state === "selected" ? (
          <p className="text-body-sm text-text-secondary">
            기준 · <Txt text={basisText(a)} />
          </p>
        ) : null}
      </Section>

      {fittedState.kind === "absent" ? null : (
        <Section
          title="불러온 모델 평가 — 처치별 (이 실행의 데이터)"
          note="학습 실행에서 확정한 방법을 이 실행의 데이터에 그대로 적용해 처치마다 낸 지표입니다(결과 파일의 fitted_evaluation.by_arm). 표본 수는 파일이 적은 처치별 평가 표본 수입니다. 이 실행에서 다시 학습하거나 고르지 않았습니다."
        >
          {fittedState.kind === "not_ok" ? (
            <div className="flex flex-col gap-xs">
              <div>
                <StateChip
                  state={fittedState.status === "not_run" ? "not_run" : "gap"}
                  label={fittedState.status === "not_run" ? "미실행" : `계산 불가 · ${notOkLabel(fittedState.status)}`}
                />
              </div>
              <p className="text-body-sm text-text">{fittedState.reason ?? "사유가 파일에 적혀 있지 않습니다."}</p>
            </div>
          ) : (
            <>
              <p className="text-body-sm text-text">
                방법 · <Txt text={fitted?.method} /> · 전체 표본 수 <Val text={fmtInt(fitted?.n)} />
              </p>
              <TableWrap label="불러온 Uplift 모델의 처치별 지표 표">
                <thead>
                  <tr>
                    <th className={TH}>처치</th>
                    <th className={THR}>표본 수</th>
                    <th className={THR}>Qini</th>
                    <th className={THR}>AUUC</th>
                    {fittedKs.map((k) => (
                      <th key={k} className={THR}>
                        uplift@{k}%
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {byArm.map(({ row, state: rowState }, i) => {
                    // 처치마다 자기 status 를 가진다 — 그릴 수 있는 줄(rowState.kind === "ok")만 숫자를 그리고,
                    // 나머지는 상태와 사유를 적는다(DG-5). 판정은 armRowState 한 곳에서 한다.
                    const rowOk = rowState.kind === "ok";
                    const arm = typeof row?.arm === "string" && row.arm.length > 0 ? row.arm : null;
                    return (
                      <tr key={arm ?? `row-${i}`}>
                        <td className={TD}>
                          <Txt text={arm} />
                          {rowState.kind === "not_ok" ? (
                            <span className="block text-text-secondary">
                              {notOkLabel(rowState.status)} — {rowState.reason ?? "사유 미표기"}
                            </span>
                          ) : rowState.kind === "absent" ? (
                            <span className="block text-text-secondary">형식 위반 — 이 줄이 객체가 아닙니다</span>
                          ) : null}
                        </td>
                        <td className={TDR}>
                          <Val text={rowOk ? fmtInt(row?.n) : null} />
                        </td>
                        <td className={TDR}>
                          <Val text={rowOk ? fmtDec(row?.qini) : null} />
                        </td>
                        <td className={TDR}>
                          <Val text={rowOk ? fmtDec(row?.auuc) : null} />
                        </td>
                        {fittedKs.map((k) => (
                          <td key={k} className={TDR}>
                            <Val text={rowOk ? fmtDec(row?.uplift_at_k?.[k]) : null} />
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                </tbody>
              </TableWrap>
              {byArm.length === 0 ? (
                <p className="text-body-sm text-text">이 블록에 처치별 행(by_arm)이 없습니다.</p>
              ) : null}
            </>
          )}
        </Section>
      )}

      <Section title="모델 비교 — Test (선택 뒤 보고만)">
        {models.length === 0 ? (
          <div className="flex flex-col gap-xs">
            <div>
              {testState.kind === "not_ok" && testState.status === "not_run" ? (
                <StateChip state="not_run" label="미실행" />
              ) : (
                <Val text={null} />
              )}
            </div>
            <p className="text-body-sm text-text">
              {testState.kind === "not_ok"
                ? (testState.reason ?? "사유가 파일에 적혀 있지 않습니다.")
                : "이 결과 파일에 모델 비교(models)가 없습니다."}
            </p>
          </div>
        ) : (
        <TableWrap label="Uplift 모델 지표 표">
          <thead>
            <tr>
              <th className={TH}>모델</th>
              <th className={TH}>구분</th>
              <th className={THR}>Qini</th>
              <th className={THR}>AUUC</th>
              {ks.map((k) => (
                <th key={k} className={THR}>
                  uplift@{k}%
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.name}>
                <td className={TD}>{m.name}</td>
                <td className={TD}>
                  <KindTag kind={m.kind} />
                </td>
                <td className={TDR}>
                  <Val text={fmtDec(m.qini)} />
                </td>
                <td className={TDR}>
                  <Val text={fmtDec(m.auuc)} />
                </td>
                {ks.map((k) => (
                  <td key={k} className={TDR}>
                    <Val text={fmtDec(m.uplift_at_k?.[k])} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </TableWrap>
        )}
      </Section>

      <Section
        title="Qini 곡선"
        note="가로축은 모델 점수 상위부터 처치한 고객 비율, 세로축은 누적 증분 반응입니다. 곡선이 안내선 위로 높을수록 처치할 고객을 잘 고릅니다. 빠진 점은 잇지 않습니다."
      >
        {models.every((m) => (m.qini_curve ?? []).length === 0) ? (
          <div className="flex flex-col gap-xs">
            <div>
              <Val text={null} />
            </div>
            <p className="text-body-sm text-text">
              이 결과 파일에 Qini 곡선 좌표(qini_curve)가 없습니다.
              {armQiniShown ? " 처치별 Qini 값은 위 '불러온 모델 평가' 표에 있습니다." : ""}
            </p>
          </div>
        ) : (
          <CurveChart
            ariaLabel="모델별 Qini 곡선"
            xLabel="처치 대상 비율 (점수 상위부터)"
            yLabel="누적 증분 반응"
            series={models.map((m) => ({
              key: m.name,
              label: m.name,
              emphasis: m.kind === "proposed",
              points: m.qini_curve ?? [],
            }))}
          />
        )}
      </Section>
    </div>
  );
}
