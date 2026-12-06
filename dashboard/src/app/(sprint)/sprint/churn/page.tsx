/**
 * Churn prediction (issue 147): baseline vs proposed metric table, per-metric bars with
 * CV error bars, SHAP top features — and the CLV evaluation underneath, since clv_eval
 * has no screen of its own in the sprint.
 *
 * Model order is the file's order. Nothing is re-ranked by score.
 *
 * A run that scored a loaded model (`--load-models`) has no `models` · `selection` · `shap_top`.
 * It is drawn from the blocks it does write — `fitted_evaluation`, the top-level
 * `temporal_holdout`, the SHAP summary picture — and every table it cannot fill says why
 * (DR-147-loaded-model-run-display).
 */
import type { Metadata } from "next";

import { loadSprint, loadSprintImage, sprintSource } from "@/lib/artifacts/sprint";
import { fmtDec, fmtInt, fmtKrw, fmtMeanStd, fmtPct, isNum, meanStd } from "@/lib/format/sprint";
import { blockState, isLoadedRun, sprintImageName, type BlockState } from "@/lib/format/sprint-run";
import { StateChip } from "@/components/StateChip";
import { BarChart, KindLegend } from "@/components/sprint/charts";
import { Section, SprintGate, SprintHeader, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { KindTag, Txt, Val } from "@/components/sprint/Value";
import type { ChurnEval, ChurnScores, ChurnSelection, SelectionCandidate } from "@/lib/artifacts/sprint-types";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "스프린트 결과 · 이탈 예측" };

const METRICS: { key: string; label: string; domain?: [number, number] }[] = [
  { key: "roc_auc", label: "ROC-AUC", domain: [0, 1] },
  { key: "pr_auc", label: "PR-AUC", domain: [0, 1] },
  { key: "f1", label: "F1", domain: [0, 1] },
  { key: "lift_at_10", label: "Lift@10%" },
];

const METRIC_LABELS: Record<string, string> = Object.fromEntries(METRICS.map((m) => [m.key, m.label]));

/** Columns of the single-model score tables (`fitted_evaluation` · the top-level `temporal_holdout`). */
const SCORE_COLUMNS: { key: keyof ChurnScores; label: string }[] = [
  { key: "roc_auc", label: "ROC-AUC" },
  { key: "pr_auc", label: "PR-AUC" },
  { key: "f1", label: "F1" },
  { key: "lift_at_10", label: "Lift@10%" },
  { key: "lift_at_20", label: "Lift@20%" },
  { key: "lift_at_30", label: "Lift@30%" },
  { key: "brier", label: "Brier" },
  { key: "ece", label: "ECE" },
];

/** A block whose own status is not "ok": the state and the file's reason, never its numbers (DG-5 · DG-14). */
function BlockNotOk({ state }: { state: Extract<BlockState, { kind: "not_ok" }> }) {
  return (
    <div className="flex flex-col gap-xs">
      <div>
        {state.status === "not_run" ? (
          <StateChip state="not_run" label="미실행" />
        ) : (
          <StateChip state="gap" label={`계산 불가 · 상태 ${state.status}`} />
        )}
      </div>
      <p className="text-body-sm text-text">{state.reason ?? "사유가 파일에 적혀 있지 않습니다."}</p>
    </div>
  );
}

/** An absence that is not a failure of this screen: the words "계산 불가" plus why (DG-10 · DG-14). */
function Absent({ why }: { why: string }) {
  return (
    <div className="flex flex-col gap-xs">
      <div>
        <Val text={null} />
      </div>
      <p className="text-body-sm text-text">{why}</p>
    </div>
  );
}

/** One row of scores for one model — used where the file scored a single fitted model. */
function ScoreTable({
  label,
  name,
  n,
  posRate,
  scores,
}: {
  label: string;
  name: string | null | undefined;
  n: unknown;
  posRate: unknown;
  scores: ChurnScores;
}) {
  return (
    <TableWrap label={label}>
      <thead>
        <tr>
          <th className={TH}>모델</th>
          <th className={THR}>표본 수</th>
          <th className={THR}>이탈(양성) 비율</th>
          {SCORE_COLUMNS.map((c) => (
            <th key={c.key} className={THR}>
              {c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        <tr>
          <td className={TD}>
            <Txt text={name} />
          </td>
          <td className={TDR}>
            <Val text={fmtInt(n)} />
          </td>
          <td className={TDR}>
            <Val text={fmtPct(posRate)} />
          </td>
          {SCORE_COLUMNS.map((c) => (
            <td key={c.key} className={TDR}>
              <Val text={fmtDec(scores[c.key])} />
            </td>
          ))}
        </tr>
      </tbody>
    </TableWrap>
  );
}

/**
 * Result files written before #303 have no `selection` block, but they do record what the model
 * was chosen by (`selection_basis` · `selection_metric`) and keep each model's scores, so the block
 * is rebuilt from those with the rule of `selection_record` in churn.py (#320 review): only proposed
 * models are candidates, baselines keep their scores outside the choice. Null when the file does not
 * say which score the model was chosen by — nothing is guessed.
 */
function legacySelection(a: ChurnEval): ChurnSelection | null {
  const basis = a.selection_basis;
  const metric = a.selection_metric;
  if ((basis !== "temporal_validation" && basis !== "random_cv") || !metric) return null;
  const temporal = basis === "temporal_validation";
  const label = METRIC_LABELS[metric] ?? metric;
  const rows: SelectionCandidate[] = (a.models ?? []).map((m) => {
    const cv = meanStd(m.cv?.[metric]).mean;
    const tv = m.temporal_validation?.[metric];
    return {
      name: m.name,
      kind: m.kind,
      eligible: m.kind === "proposed",
      selection_score: temporal ? (isNum(tv) ? tv : null) : cv,
      random_cv_score: cv,
      chosen: m.name === a.best_proposed,
      rank: null,
    };
  });
  rows
    .filter((r) => r.eligible && isNum(r.selection_score))
    .sort((x, y) => (y.selection_score as number) - (x.selection_score as number))
    .forEach((r, i) => {
      r.rank = i + 1;
    });
  const official = temporal && metric === "roc_auc";
  return {
    basis,
    metric,
    official,
    official_reason: official
      ? null
      : temporal
        ? `설정 지표 ${label} 로 골랐다 — 정식 기준은 시간 순서 검증 ROC-AUC(DR-303)`
        : "앞 기준일 데이터가 없어 무작위 교차검증 평균으로 골랐다 — 개발 실행용",
    basis_label: temporal
      ? `시간 순서 검증 ${label}${official ? "" : " — 설정 지표, 정식 기준(ROC-AUC) 아님"}`
      : `무작위 교차검증 ${label} 평균 — 앞 기준일 데이터 없음(개발 실행용)`,
    reference_label: temporal ? `무작위 교차검증 ${label} 평균 — 참고, 선택에 쓰지 않음` : null,
    chosen: a.best_proposed ?? null,
    chosen_score: rows.find((r) => r.chosen)?.selection_score ?? null,
    candidates: rows,
  };
}

/**
 * What the selection section and the CV table say depends on what the file says the model was
 * chosen by and with which metric (#320 review): with no earlier-origin data the random-CV mean of
 * that metric *is* the selection score. Files from before #303 carry no secondary metrics.
 */
function selectionNotes(sel: ChurnSelection | null, legacy: boolean): { selection: string; cv: string } {
  const metric = sel?.metric ? ` ${METRIC_LABELS[sel.metric] ?? sel.metric}` : "";
  const secondary = legacy
    ? ""
    : " 보조 지표(상위 20% 리프트 · ECE)는 같은 데이터에서 함께 보고 선택을 바꾸지 않습니다.";
  const source = legacy
    ? "#303 이전 실행의 결과 파일이라 선택 기록이 따로 없어, 파일에 적힌 선택 기준 · 지표와 모델별 점수로 다시 적었습니다. "
    : "";
  if (sel?.basis === "random_cv") {
    return {
      selection: `${source}이 실행은 앞 기준일 데이터가 없어 무작위 교차검증${metric} 평균으로 골랐습니다 — 아래 '선택 점수'가 곧 무작위 교차검증 점수입니다. 개발 실행용이라 정식 선택(GATE 3)에 쓰지 않습니다(DR-303).${secondary}`,
      cv: `이 실행은 이 교차검증 표의${metric} 평균으로 모델을 골랐습니다(앞 기준일 데이터 없음 · 개발 실행용). 같은 데이터로 튜닝 · 비교한 점수라 낙관적입니다.`,
    };
  }
  if (sel?.basis === "temporal_validation") {
    return {
      selection: `${source}확정 모델은 아래 '선택 점수'(시간 순서 검증${metric})로 골랐습니다. 무작위 교차검증 점수는 참고이며 선택에 쓰지 않았습니다(DR-303).${secondary}`,
      cv: `참고 지표입니다. 같은 데이터로 튜닝 · 비교한 점수라 낙관적이고, 모델 선택에는 위 '모델 선택'의 점수(시간 순서 검증${metric})를 썼습니다.`,
    };
  }
  return {
    selection: legacy
      ? "#303 이전 실행의 결과 파일이고, 어떤 점수로 골랐는지 적혀 있지 않습니다."
      : "이 결과 파일에는 어떤 점수로 골랐는지 적혀 있지 않습니다.",
    cv: "같은 데이터로 튜닝 · 비교한 점수라 낙관적입니다. 이 결과 파일에는 선택 기준이 적혀 있지 않습니다.",
  };
}

export default async function ChurnPage() {
  const source = sprintSource();
  const churn = await loadSprint("churn_eval");
  const clv = await loadSprint("clv_eval");
  const legacy = churn.kind === "ok" && !churn.artifact.selection;
  const selection = churn.kind === "ok" ? (churn.artifact.selection ?? legacySelection(churn.artifact)) : null;
  const notes = selectionNotes(selection, legacy);
  // 불러온 모델 실행(--load-models): 학습 · 선택을 하지 않아 models · selection 이 없다. 파일이 실제로 쓴
  // 블록(fitted_evaluation · temporal_holdout · shap_summary)을 그리고, 못 그리는 표에는 사유를 적는다.
  const a = churn.kind === "ok" ? churn.artifact : null;
  const loaded = a !== null && isLoadedRun(a);
  const models = a?.models ?? [];
  const trainedRun = typeof a?.trained_run === "string" && a.trained_run.length > 0 ? a.trained_run : "미표기";
  const fitted = a?.fitted_evaluation ?? null;
  const fittedState = blockState(fitted);
  const holdout = a?.temporal_holdout ?? null;
  const holdoutState = blockState(holdout);
  const shap = a?.shap_summary ?? null;
  const shapState = blockState(shap);
  const shapName = shapState.kind === "ok" ? sprintImageName(shap?.file) : null;
  const shapImage = shapName === null ? null : await loadSprintImage(shapName);
  const clvFitted = clv.kind === "ok" ? (clv.artifact.fitted_evaluation ?? null) : null;
  const clvFittedState = blockState(clvFitted);
  const clvModels = clv.kind === "ok" ? (clv.artifact.models ?? []) : [];
  const clvLoaded = clv.kind === "ok" && isLoadedRun(clv.artifact);

  return (
    <div className="flex flex-col gap-lg">
      <SprintHeader
        title="이탈 예측"
        description="이탈 분류 모델의 교차검증·시간 홀드아웃 성능을 기준선과 비교하고, 영향이 큰 Feature 를 보여줍니다."
        source={source}
        header={churn.kind === "ok" ? churn.artifact : null}
      />

      {churn.kind !== "ok" ? (
        <SprintGate result={churn} />
      ) : (
        <>
          <Section title="평가 조건">
            <dl className="grid grid-cols-1 gap-sm md:grid-cols-3">
              <div>
                <dt className="text-label-md text-text-secondary">라벨 정의</dt>
                <dd className="text-body-md text-text">
                  <Txt text={churn.artifact.label_def ?? churn.artifact.label} />
                </dd>
              </div>
              <div>
                <dt className="text-label-md text-text-secondary">표본 수</dt>
                <dd className="text-headline-sm text-text">
                  <Val text={fmtInt(churn.artifact.n)} />
                </dd>
              </div>
              <div>
                <dt className="text-label-md text-text-secondary">이탈(양성) 비율</dt>
                <dd className="text-headline-sm text-text">
                  <Val
                    text={fmtPct(isNum(churn.artifact.pos_rate) ? churn.artifact.pos_rate : churn.artifact.positive_rate)}
                  />
                </dd>
              </div>
            </dl>
            {typeof churn.artifact.population === "string" ? (
              <p className="text-body-sm text-text">평가 모집단 · {churn.artifact.population}</p>
            ) : null}
          </Section>

          <Section
            title="모델 선택"
            note={
              loaded && !selection
                ? `불러온 모델입니다 — 이 실행에서는 학습 · 튜닝 · 선택을 하지 않고 평가만 했습니다. 후보별 선택 점수는 학습 실행(${trainedRun})의 결과 파일에 있습니다.`
                : notes.selection
            }
          >
            {loaded && !selection ? (
              <dl className="grid grid-cols-1 gap-sm md:grid-cols-2 xl:grid-cols-4">
                <div>
                  <dt className="text-label-md text-text-secondary">확정 모델</dt>
                  <dd className="text-headline-sm text-text">
                    <Txt text={churn.artifact.best_proposed ?? fitted?.name} />
                  </dd>
                </div>
                <div>
                  <dt className="text-label-md text-text-secondary">모델 출처</dt>
                  <dd className="text-body-md text-text">
                    <Txt text={churn.artifact.model_source} />
                  </dd>
                </div>
                <div>
                  <dt className="text-label-md text-text-secondary">학습 실행</dt>
                  <dd className="text-body-md text-text">
                    <code className="font-mono">
                      <Txt text={churn.artifact.trained_run} />
                    </code>
                  </dd>
                </div>
                <div>
                  <dt className="text-label-md text-text-secondary">모델 버전</dt>
                  <dd className="text-body-md text-text">
                    <code className="font-mono">
                      <Txt text={churn.artifact.model_version} />
                    </code>
                  </dd>
                </div>
              </dl>
            ) : selection ? (
              <>
                <dl className="grid grid-cols-1 gap-sm md:grid-cols-3">
                  <div>
                    <dt className="text-label-md text-text-secondary">선택 기준</dt>
                    <dd className="text-body-md text-text">
                      <Txt text={selection.basis_label} />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-label-md text-text-secondary">확정 모델</dt>
                    <dd className="text-headline-sm text-text">
                      <Txt text={selection.chosen} />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-label-md text-text-secondary">선택 점수</dt>
                    <dd className="text-headline-sm text-text">
                      <Val text={fmtDec(selection.chosen_score)} />
                    </dd>
                  </div>
                </dl>
                {selection.official === false ? (
                  <p className="text-body-sm text-text-secondary">
                    정식 선택이 아닙니다 —{" "}
                    {selection.official_reason ?? "정식 기준(시간 순서 검증 ROC-AUC)으로 고른 실행이 아닙니다"}
                  </p>
                ) : null}
                <TableWrap label="후보별 선택 점수 표">
                  <thead>
                    <tr>
                      <th className={TH}>모델</th>
                      <th className={TH}>구분</th>
                      <th className={THR}>순위</th>
                      <th className={THR}>선택 점수</th>
                      {legacy ? null : (
                        <>
                          <th className={THR}>상위 20% 리프트</th>
                          <th className={THR}>ECE</th>
                        </>
                      )}
                      {selection.reference_label ? <th className={THR}>참고 · 무작위 CV</th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {(selection.candidates ?? []).map((c) => (
                      <tr key={c.name}>
                        <td className={TD}>
                          {c.name}
                          {c.chosen ? " (확정)" : ""}
                        </td>
                        <td className={TD}>
                          <KindTag kind={c.kind} />
                        </td>
                        <td className={TDR}>
                          {c.eligible === false ? (
                            <span className="text-text-secondary">선택 대상 아님</span>
                          ) : (
                            <Val text={fmtInt(c.rank)} />
                          )}
                        </td>
                        <td className={TDR}>
                          <Val text={fmtDec(c.selection_score)} />
                        </td>
                        {legacy ? null : (
                          <>
                            <td className={TDR}>
                              <Val text={fmtDec(c.lift_at_20, 2)} />
                            </td>
                            <td className={TDR}>
                              <Val text={fmtDec(c.ece)} />
                            </td>
                          </>
                        )}
                        {selection.reference_label ? (
                          <td className={TDR}>
                            <Val text={fmtDec(c.random_cv_score)} />
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </TableWrap>
              </>
            ) : (
              <p className="text-body-sm text-text">
                선택 기준 <Txt text={churn.artifact.selection_basis} /> · 지표{" "}
                <Txt text={churn.artifact.selection_metric} /> · 확정 <Txt text={churn.artifact.best_proposed} /> —
                선택 기준 · 지표가 적혀 있지 않아 아래 교차검증 표가 선택 점수인지 알 수 없습니다.
              </p>
            )}
          </Section>

          {fittedState.kind === "absent" ? null : (
            <Section
              title="불러온 모델 평가 — 이 실행의 데이터"
              note="학습 실행에서 확정한 모델을 이 실행의 데이터에 그대로 적용한 지표입니다(결과 파일의 fitted_evaluation). 이 실행에서 다시 학습하거나 고르지 않았습니다."
            >
              {fittedState.kind === "not_ok" ? (
                <BlockNotOk state={fittedState} />
              ) : (
                <>
                  <ScoreTable
                    label="불러온 이탈 모델의 이 실행 평가 지표 표"
                    name={fitted?.name}
                    n={fitted?.n}
                    posRate={fitted?.pos_rate}
                    scores={fitted ?? {}}
                  />
                  <p className="text-body-sm text-text">
                    운영 임계 · <Val text={fmtDec(fitted?.threshold)} /> (정한 규칙 · <Txt text={fitted?.threshold_rule} />)
                  </p>
                </>
              )}
            </Section>
          )}

          <Section
            title="모델 비교 — 무작위 교차검증 (평균 ± 표준편차)"
            note={models.length === 0 ? undefined : notes.cv}
          >
            {models.length === 0 ? (
              loaded ? (
                <BlockNotOk
                  state={{
                    kind: "not_ok",
                    status: "not_run",
                    reason: `불러온 모델 실행이라 이 실행에서는 후보 모델을 학습 · 교차검증하지 않았습니다. 후보 비교는 학습 실행(${trainedRun})의 결과 파일에 있습니다.`,
                  }}
                />
              ) : (
                <Absent why="이 결과 파일에 모델별 지표(models)가 없습니다." />
              )
            ) : (
              <>
            <TableWrap label="이탈 모델 교차검증 지표 표">
              <thead>
                <tr>
                  <th className={TH}>모델</th>
                  <th className={TH}>구분</th>
                  {METRICS.map((m) => (
                    <th key={m.key} className={THR}>
                      {m.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(churn.artifact.models ?? []).map((model) => (
                  <tr key={model.name}>
                    <td className={TD}>{model.name}</td>
                    <td className={TD}>
                      <KindTag kind={model.kind} />
                    </td>
                    {METRICS.map((m) => (
                      <td key={m.key} className={TDR}>
                        <Val text={fmtMeanStd(model.cv?.[m.key])} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </TableWrap>

            <KindLegend />
            <div className="flex flex-col gap-base">
              {METRICS.map((m) => (
                <figure key={m.key} className="flex flex-col gap-xs">
                  <figcaption className="text-label-md text-text">{m.label}</figcaption>
                  <BarChart
                    ariaLabel={`${m.label} 모델별 막대, 오차막대는 교차검증 표준편차`}
                    domain={m.domain}
                    rows={(churn.artifact.models ?? []).map((model) => {
                      const v = meanStd(model.cv?.[m.key]);
                      return {
                        key: model.name,
                        label: model.name,
                        emphasis: model.kind === "proposed",
                        value: v.mean,
                        err: v.std,
                        display: fmtMeanStd(model.cv?.[m.key]),
                      };
                    })}
                  />
                </figure>
              ))}
            </div>
              </>
            )}
          </Section>

          <Section
            title={models.length === 0 && holdoutState.kind !== "absent" ? "시간 홀드아웃 — 확정 모델" : "모델 비교 — 시간 홀드아웃"}
            note={
              models.length === 0 && typeof churn.artifact.temporal_holdout_design === "string"
                ? `평가 설계 · ${churn.artifact.temporal_holdout_design}`
                : "학습 기간 이후 구간으로 평가한 값입니다. 값이 없으면 계산 불가로 표시합니다(개요의 단계 상태에서 사유 확인)."
            }
          >
            {models.length > 0 ? (
            <TableWrap label="이탈 모델 시간 홀드아웃 지표 표">
              <thead>
                <tr>
                  <th className={TH}>모델</th>
                  <th className={TH}>구분</th>
                  {METRICS.map((m) => (
                    <th key={m.key} className={THR}>
                      {m.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(churn.artifact.models ?? []).map((model) => (
                  <tr key={model.name}>
                    <td className={TD}>{model.name}</td>
                    <td className={TD}>
                      <KindTag kind={model.kind} />
                    </td>
                    {METRICS.map((m) => (
                      <td key={m.key} className={TDR}>
                        <Val text={fmtMeanStd(model.temporal_holdout?.[m.key])} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            ) : holdoutState.kind === "ok" ? (
              <>
                <ScoreTable
                  label="확정 이탈 모델의 시간 홀드아웃 지표 표"
                  name={holdout?.name}
                  n={holdout?.n_test}
                  posRate={holdout?.pos_rate_test}
                  scores={holdout ?? {}}
                />
                {typeof holdout?.population === "string" ? (
                  <p className="text-body-sm text-text">평가 모집단 · {holdout.population}</p>
                ) : null}
              </>
            ) : holdoutState.kind === "not_ok" ? (
              <BlockNotOk state={holdoutState} />
            ) : (
              <Absent why="이 결과 파일에 시간 홀드아웃 지표가 없습니다." />
            )}
          </Section>

          <Section
            title="영향 상위 Feature"
            note={
              typeof churn.artifact.importance_method === "string"
                ? `산출 방법 · ${churn.artifact.importance_method}`
                : typeof shap?.method === "string"
                  ? `산출 방법 · ${shap.method}`
                  : "산출 방법 미표기"
            }
          >
            {(churn.artifact.shap_top ?? []).length === 0 ? (
              <Absent why="이 결과 파일에 Feature 별 수치(shap_top)가 없습니다." />
            ) : (
              <BarChart
                ariaLabel="Feature 별 평균 절대 SHAP 값"
                rows={(churn.artifact.shap_top ?? []).map((f) => ({
                  key: f.feature,
                  label: f.feature,
                  emphasis: true,
                  value: typeof f.mean_abs === "number" ? f.mean_abs : null,
                  display: fmtDec(f.mean_abs),
                }))}
              />
            )}
            {shapState.kind === "absent" ? null : shapState.kind === "not_ok" ? (
              <div className="flex flex-col gap-xs">
                <p className="text-label-md text-text">SHAP 요약 그림</p>
                <BlockNotOk state={shapState} />
              </div>
            ) : shapImage === null ? (
              <p className="text-body-sm text-text">
                SHAP 요약 그림 · 결과 파일이 그림 파일 이름을 적지 않았거나 허용 형식(이름.png)이 아니어서 싣지 않습니다.
              </p>
            ) : shapImage.kind === "ok" ? (
              <figure className="flex flex-col gap-xs">
                {/* 실행이 결과 폴더에 쓴 그림 파일을 그대로 싣는다 — 최적화 · 재가공하지 않는다(data URI). */}
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={shapImage.dataUri}
                  alt="SHAP 요약 그림 — Feature 별 SHAP 값 분포. 같은 실행이 결과 폴더에 쓴 그림 파일입니다."
                  className="h-auto w-full max-w-[760px] rounded-lg border border-border"
                />
                <figcaption className="text-body-sm text-text-secondary">
                  SHAP 요약 그림 · 파일 <code className="font-mono">{shapImage.path}</code> · 모델 <Txt text={shap?.model} /> ·
                  표본 <Val text={fmtInt(shap?.n_sample)} />
                </figcaption>
              </figure>
            ) : shapImage.kind === "missing" ? (
              <p className="text-body-sm text-text">
                SHAP 요약 그림 · <code className="font-mono">{shapImage.path}</code> 가 없습니다 — 그림을 싣지 않습니다.
              </p>
            ) : (
              <p className="text-body-sm text-text">
                SHAP 요약 그림 · <code className="font-mono">{shapImage.path}</code> — {shapImage.message}
              </p>
            )}
          </Section>
        </>
      )}

      <Section title="CLV 예측" note="고객 생애가치 회귀 모델 비교. 예측 기간은 파일의 horizon_days 입니다.">
        {clv.kind !== "ok" ? (
          <SprintGate result={clv} />
        ) : (
          <>
            <p className="text-body-sm text-text">
              예측 기간 ·{" "}
              {isNum(clv.artifact.horizon_days) ? (
                <>
                  <Val text={fmtInt(clv.artifact.horizon_days)} />일
                </>
              ) : (
                <Txt text={null} />
              )}
              {typeof clv.artifact.target === "string" ? <> · 예측 대상 · {clv.artifact.target}</> : null}
            </p>
            {clvModels.length > 0 ? (
            <TableWrap label="CLV 모델 지표 표">
              <thead>
                <tr>
                  <th className={TH}>모델</th>
                  <th className={TH}>구분</th>
                  <th className={THR}>MAE</th>
                  <th className={THR}>RMSE</th>
                  <th className={THR}>Spearman ρ</th>
                  <th className={THR}>상위 20% 적중</th>
                </tr>
              </thead>
              <tbody>
                {clvModels.map((m) => (
                  <tr key={m.name}>
                    <td className={TD}>{m.name}</td>
                    <td className={TD}>
                      <KindTag kind={m.kind} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtKrw(m.mae)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtKrw(m.rmse)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtDec(m.spearman)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtPct(m.top20_hit)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            ) : clvFittedState.kind === "ok" ? (
              <>
                <p className="text-body-sm text-text-secondary">
                  불러온 모델을 이 실행의 데이터에 그대로 적용한 지표입니다(결과 파일의 fitted_evaluation). 기준선과의
                  비교는 학습 실행(
                  {typeof clv.artifact.trained_run === "string" ? clv.artifact.trained_run : "미표기"})의 결과 파일에
                  있습니다.
                </p>
                <TableWrap label="불러온 CLV 모델의 이 실행 평가 지표 표">
                  <thead>
                    <tr>
                      <th className={TH}>모델</th>
                      <th className={THR}>표본 수</th>
                      <th className={THR}>MAE</th>
                      <th className={THR}>RMSE</th>
                      <th className={THR}>Spearman ρ</th>
                      <th className={THR}>상위 20% 적중</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td className={TD}>
                        <Txt text={clvFitted?.name} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtInt(clvFitted?.n)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtKrw(clvFitted?.mae)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtKrw(clvFitted?.rmse)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtDec(clvFitted?.spearman)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtPct(clvFitted?.top20_hit)} />
                      </td>
                    </tr>
                  </tbody>
                </TableWrap>
              </>
            ) : clvFittedState.kind === "not_ok" ? (
              <BlockNotOk state={clvFittedState} />
            ) : (
              <Absent
                why={
                  clvLoaded
                    ? "불러온 모델 실행인데 이 결과 파일에 평가 블록(fitted_evaluation)이 없습니다."
                    : "이 결과 파일에 모델별 지표(models)가 없습니다."
                }
              />
            )}
          </>
        )}
      </Section>
    </div>
  );
}
