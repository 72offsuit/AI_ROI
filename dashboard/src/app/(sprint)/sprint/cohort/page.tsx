/**
 * Cohort · journey (#221 · SRS ANA-001~006): signup-month retention (M1 · M3 · M6 · M12), churn by cohort,
 * the last 30 days of churned customers, and the signup → first purchase → repurchase → loyal → churn journey.
 *
 * The numbers come from `cohort_journey.json`, which a separate command writes into the run folder
 * (`python -m src.decision.cohort_report`). This screen computes nothing: an unobserved month stays
 * "관측 안 됨", a section the producer could not compute shows its reason, and the "loyal" rule is labelled
 * as the assumption the file says it is.
 */
import type { Metadata } from "next";

import { SPRINT_DIR, loadSprint, loadSprintImage, pinSprintDir, sprintSource } from "@/lib/artifacts/sprint";
import type { CohortJourney } from "@/lib/artifacts/sprint-types";
import { fmtDec, fmtInt, fmtPct } from "@/lib/format/sprint";
import {
  NOT_OBSERVED_TEXT,
  ana001Cells,
  cohortDescription,
  cohortName,
  curveVerdict,
  offsetName,
  retentionOffsets,
  averageCells,
  retentionRows,
  sectionState,
} from "@/lib/format/sprint-cohort";
import { StateChip } from "@/components/StateChip";
import { Section, SprintGate, SprintHeader, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "스프린트 결과 · 코호트 · 여정" };

const COMMAND = "python -m src.decision.cohort_report --results results/sprint-v0/<실행 번호> --out results/sprint-v0/<실행 번호>/cohort_journey.json";

function NotComputed({ state }: { state: ReturnType<typeof sectionState> }) {
  if (state.kind === "ok") return null;
  return state.kind === "absent" ? (
    <StateChip state="not_run" label="파일에 이 항목이 없습니다" />
  ) : (
    <div className="flex flex-col gap-xs">
      <StateChip state="not_run" label="계산하지 못함" />
      <p className="text-body-sm text-text">{state.reason}</p>
    </div>
  );
}

function Observed({ value }: { value: number | null }) {
  return value === null ? <span className="text-(--obs-absent-ink)">{NOT_OBSERVED_TEXT}</span> : <Val text={fmtPct(value)} />;
}

function days(value: unknown): string | null {
  const text = fmtDec(value, 1);
  return text === null ? null : `${text}일`;
}

export default async function CohortPage() {
  const source = sprintSource();
  // 한 요청은 한 실행 폴더에서 읽는다 — 표(JSON)와 그림(PNG)이 `latest` 가 바뀌는 순간에 두 실행으로 갈리지 않게 한다.
  const dir = pinSprintDir();
  const loaded = await loadSprint("cohort_journey", dir);

  if (loaded.kind !== "ok") {
    return (
      <div className="flex flex-col gap-lg">
        <SprintHeader title="코호트 · 여정" description="가입월 코호트 잔존 · 이탈 직전 행동 · 고객 여정" source={source} header={null} />
        <SprintGate result={loaded} />
        {loaded.kind === "missing" ? (
          <Section title="이 파일을 만드는 방법" note="실행 루프가 아니라 끝난 실행에 따로 돌리는 명령이 만듭니다.">
            <code className="block overflow-x-auto rounded-md bg-surface-selected px-sm py-xs font-mono text-caption text-text">
              {COMMAND}
            </code>
          </Section>
        ) : null}
      </div>
    );
  }
  const a: CohortJourney = loaded.artifact;
  const retention = a.retention ?? null;
  const offsets = retentionOffsets(retention);
  const rows = retentionRows(retention);
  const average = averageCells(retention);
  const curveName = a.retention_curve?.status === "ok" && typeof a.retention_curve.file === "string" ? a.retention_curve.file : null;
  const curve = curveName === null ? null : await loadSprintImage(curveName, dir);
  const curveShown =
    curve !== null && curve.kind === "ok"
      ? curveVerdict({ pinned: dir !== SPRINT_DIR, expected: a.retention_curve?.sha256, actual: curve.sha256 })
      : null;
  const flagged = new Set(retention?.flagged_months ?? []);
  const churn = a.cohort_churn ?? null;
  const patterns = a.pre_churn_patterns ?? null;
  const frequency = a.pre_churn_frequency ?? null;
  const funnel = a.journey_funnel ?? null;

  return (
    <div className="flex flex-col gap-lg">
      <SprintHeader
        title="코호트 · 여정"
        description={cohortDescription(source)}
        source={source}
        header={a}
      />

      <Section title="이 파일의 상태" note="파일을 만든 명령이 스스로 적은 상태입니다.">
        <div className="flex flex-wrap items-center gap-sm">
          {a.status === "ok" ? (
            <StateChip state="ok" label="모든 항목 계산" />
          ) : a.status === "partial" ? (
            <StateChip state="gap" label="일부 항목만 계산" />
          ) : (
            <StateChip state="not_run" label={`계산하지 못함 · ${typeof a.status === "string" ? a.status : "상태 미표기"}`} />
          )}
        </div>
        {(a.status_reasons ?? []).length === 0 ? null : (
          <ul className="list-disc pl-lg text-body-sm text-text">
            {(a.status_reasons ?? []).map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        )}
      </Section>

      <Section
        title="가입월 코호트 잔존 (ANA-001 · 003)"
        note="가입한 달이 같은 고객을 한 묶음으로 보고, 가입 m개월 뒤 그 달에 주문한 고객의 비율을 셉니다. 관측 기간 밖의 달은 0 이 아니라 「관측 안 됨」입니다."
      >
        <NotComputed state={sectionState(retention)} />
        {sectionState(retention).kind !== "ok" ? null : (
          <>
            <dl className="flex flex-wrap gap-x-xl gap-y-sm">
              {ana001Cells(retention).map((c) => (
                <div key={c.key}>
                  <dt className="text-label-md text-text-secondary">{offsetName(c.key)} 잔존(코호트 크기 가중)</dt>
                  <dd className="text-headline-sm text-text">
                    <Observed value={c.value} />
                  </dd>
                  <dd className="text-body-sm text-text-secondary">
                    코호트 <Val text={fmtInt(c.nCohorts)} />개 · 고객 <Val text={fmtInt(c.nCustomers)} />명
                  </dd>
                </div>
              ))}
            </dl>
            <TableWrap label="가입월 코호트 잔존율 표">
              <thead>
                <tr>
                  <th className={TH}>가입 코호트</th>
                  <th className={THR}>고객 수</th>
                  {offsets.map((m) => (
                    <th key={m} className={THR}>
                      {m}개월
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.cohort}>
                    <td className={TD}>{r.label}</td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.size)} />
                    </td>
                    {r.reason !== null ? (
                      <td className={TD} colSpan={offsets.length}>
                        <span className="text-text-secondary">{r.reason}</span>
                      </td>
                    ) : (
                      r.cells.map((v, i) => (
                        <td key={offsets[i]} className={TDR}>
                          <Observed value={v} />
                        </td>
                      ))
                    )}
                  </tr>
                ))}
                <tr>
                  <td className={TD}>코호트 크기 가중 평균(그 달이 관측된 코호트만)</td>
                  <td className={TDR} />
                  {average.map((v, i) => (
                    <td key={offsets[i]} className={TDR}>
                      <Observed value={v} />
                    </td>
                  ))}
                </tr>
              </tbody>
            </TableWrap>
            {flagged.size === 0 ? null : (
              <p className="text-body-sm text-text-secondary">
                {[...flagged].join(" · ")} 는 탐색 실험 기간과 겹칩니다 — 일부 고객이 쿠폰 · 메시지를 받았습니다.
              </p>
            )}
            {curve === null ? (
              <p className="text-body-sm text-text-secondary">결과 폴더에 저장된 잔존 곡선 그림이 없습니다(ANA-003).</p>
            ) : curve.kind === "ok" && curveShown !== null && !curveShown.show ? (
              <div className="flex flex-col gap-xs">
                <StateChip state="not_run" label="잔존 곡선 그림을 싣지 않음" />
                <p className="text-body-sm text-text">
                  {curveShown.reason} 파일 <code className="font-mono">{curve.path}</code>
                </p>
              </div>
            ) : curve.kind === "ok" ? (
              <figure className="flex flex-col gap-xs">
                {/* 명령이 결과 폴더에 쓴 그림을 그대로 싣는다(data URI) — 코호트별 곡선은 이 그림에 있다. */}
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={curve.dataUri}
                  alt="가입월 코호트별 잔존 곡선 — 같은 명령이 결과 폴더에 쓴 그림 파일입니다. 같은 수치가 위 표에 있습니다."
                  className="h-auto w-full max-w-[760px] rounded-lg border border-border"
                />
                <figcaption className="text-body-sm text-text-secondary">
                  코호트별 잔존 곡선 · 결과 폴더에 저장된 그림(ANA-003) · 파일 <code className="font-mono">{curve.path}</code>
                  {curveShown !== null && curveShown.show ? ` · ${curveShown.basis}` : null}
                </figcaption>
              </figure>
            ) : (
              <p className="text-body-sm text-text-secondary">
                저장된 그림 <code className="font-mono">{curve.path}</code> —{" "}
                {curve.kind === "missing" ? "파일이 없습니다" : curve.message}
              </p>
            )}
            <p className="text-body-sm text-text-secondary">
              <Txt text={retention?.definition} />
            </p>
          </>
        )}
      </Section>

      <Section
        title="코호트별 이탈률 (ANA-002)"
        note="이탈은 모델 학습과 같은 정의(기준일 뒤 42일 동안 구매 없음)입니다. 탐색 실험에서 쿠폰 · 메시지를 받은 고객은 이탈 여부가 그 영향을 받으므로 뺐습니다."
      >
        <NotComputed state={sectionState(churn)} />
        {sectionState(churn).kind !== "ok" ? null : (
          <>
            <TableWrap label="코호트별 이탈률 표">
              <thead>
                <tr>
                  <th className={TH}>가입 코호트</th>
                  <th className={THR}>명부 고객</th>
                  <th className={THR}>계산 대상</th>
                  <th className={THR}>이탈</th>
                  <th className={THR}>이탈률</th>
                </tr>
              </thead>
              <tbody>
                {(churn?.cohorts ?? []).map((r) => (
                  <tr key={r.cohort}>
                    <td className={TD}>{cohortName(r.cohort)}</td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n_roster)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n_population)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n_churn)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtPct(r.churn_rate)} />
                    </td>
                  </tr>
                ))}
                <tr>
                  <td className={TD}>전체</td>
                  <td className={TDR} />
                  <td className={TDR}>
                    <Val text={fmtInt(churn?.overall?.n_population)} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtInt(churn?.overall?.n_churn)} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtPct(churn?.overall?.churn_rate)} />
                  </td>
                </tr>
              </tbody>
            </TableWrap>
            <p className="text-body-sm text-text-secondary">
              뺀 고객 <Val text={fmtInt(churn?.n_excluded)} />명 · <Txt text={churn?.definition} />
            </p>
          </>
        )}
      </Section>

      <Section
        title="이탈 직전 30일 행동 패턴 (ANA-004)"
        note="떠난 고객이 기준일 직전 30일에 한 활동을 시간 순으로 놓고 마지막 3개를 봅니다. 방문 한 번은 그 방문에서 간 가장 깊은 단계로 부릅니다. 같은 패턴이 남은 고객에게 얼마나 있는지 함께 봐야 떠나는 신호인지 읽을 수 있습니다."
      >
        <NotComputed state={sectionState(patterns)} />
        {sectionState(patterns).kind !== "ok" ? null : (
          <>
            <TableWrap label="이탈 직전 행동 패턴 상위 표">
              <thead>
                <tr>
                  <th className={TH}>패턴 (마지막 3개 활동)</th>
                  <th className={THR}>떠난 고객</th>
                  <th className={THR}>떠난 고객 중 비율</th>
                  <th className={THR}>남은 고객 중 비율</th>
                  <th className={THR}>배수</th>
                </tr>
              </thead>
              <tbody>
                {(patterns?.top ?? []).map((r) => (
                  <tr key={r.pattern}>
                    <td className={TD}>{r.pattern}</td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n_churned)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtPct(r.share_churned)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtPct(r.share_retained)} />
                    </td>
                    <td className={TDR}>
                      <Val text={r.ratio === null || r.ratio === undefined ? null : `${fmtDec(r.ratio, 1)}배`} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <p className="text-body-sm text-text-secondary">
              떠난 고객 <Val text={fmtInt(patterns?.n_churned)} />명 · 남은 고객 <Val text={fmtInt(patterns?.n_retained)} />명 · 남은
              고객에게 없는 패턴은 배수를 계산하지 않습니다.
            </p>
          </>
        )}
      </Section>

      <Section
        title="이탈 직전 주요 행동 빈도 (ANA-005)"
        note="같은 30일 동안 고객 한 명이 평균 몇 번 했는지, 한 번이라도 한 고객이 몇 %인지입니다. 장바구니 포기 · 결제 중단은 그 방문에서 구매가 없었던 경우입니다."
      >
        <NotComputed state={sectionState(frequency)} />
        {sectionState(frequency).kind !== "ok" ? null : (
          <TableWrap label="이탈 직전 행동 빈도 표">
            <thead>
              <tr>
                <th className={TH}>행동</th>
                <th className={THR}>떠난 고객 평균</th>
                <th className={THR}>떠난 고객 중 1회 이상</th>
                <th className={THR}>남은 고객 평균</th>
                <th className={THR}>남은 고객 중 1회 이상</th>
                <th className={THR}>평균 배수</th>
              </tr>
            </thead>
            <tbody>
              {(frequency?.items ?? []).map((r) => (
                <tr key={r.item}>
                  <td className={TD}>
                    <Txt text={r.name ?? r.item} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtDec(r.churned?.mean, 2)} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtPct(r.churned?.share_any)} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtDec(r.retained?.mean, 2)} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtPct(r.retained?.share_any)} />
                  </td>
                  <td className={TDR}>
                    <Val text={r.mean_ratio === null || r.mean_ratio === undefined ? null : `${fmtDec(r.mean_ratio, 2)}배`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Section>

      <Section
        title="고객 여정: 가입 → 첫 구매 → 재구매 → 충성 → 이탈 (ANA-006)"
        note="가입 시점을 아는 고객(관측 시작일 뒤에 가입한 고객)만 봅니다. 기준일 전까지의 주문 수로 단계를 셉니다."
      >
        <NotComputed state={sectionState(funnel)} />
        {sectionState(funnel).kind !== "ok" ? null : (
          <>
            <StateChip
              state="provisional"
              label={`「충성」 = 주문 ${fmtInt(funnel?.loyal_rule?.min_orders) ?? "?"}회 이상 — 이 분석이 정한 가정입니다`}
            />
            <TableWrap label="고객 여정 단계 표">
              <thead>
                <tr>
                  <th className={TH}>단계</th>
                  <th className={THR}>고객 수</th>
                  <th className={THR}>직전 단계에서 넘어온 비율</th>
                  <th className={THR}>직전 단계에서 빠진 비율</th>
                  <th className={THR}>가입 대비</th>
                  <th className={THR}>직전 단계부터 걸린 날(평균)</th>
                  <th className={THR}>(중앙값)</th>
                </tr>
              </thead>
              <tbody>
                {(funnel?.stages ?? []).map((r) => (
                  <tr key={r.stage}>
                    <td className={TD}>
                      <Txt text={r.name ?? r.stage} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n)} />
                    </td>
                    <td className={TDR}>{r.stage === "signup" ? "—" : <Val text={fmtPct(r.conversion_from_previous)} />}</td>
                    <td className={TDR}>{r.stage === "signup" ? "—" : <Val text={fmtPct(r.drop_off)} />}</td>
                    <td className={TDR}>
                      <Val text={fmtPct(r.overall_from_signup)} />
                    </td>
                    <td className={TDR}>{r.stage === "signup" ? "—" : <Val text={days(r.days_from_previous?.mean_days)} />}</td>
                    <td className={TDR}>{r.stage === "signup" ? "—" : <Val text={days(r.days_from_previous?.median_days)} />}</td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <TableWrap label="기준일에 머문 단계별 이탈률 표">
              <thead>
                <tr>
                  <th className={TH}>기준일에 머문 단계</th>
                  <th className={THR}>고객 수</th>
                  <th className={THR}>계산 대상</th>
                  <th className={THR}>이탈</th>
                  <th className={THR}>이탈률</th>
                </tr>
              </thead>
              <tbody>
                {(funnel?.churn_by_last_stage ?? []).map((r) => (
                  <tr key={r.last_stage}>
                    <td className={TD}>
                      <Txt text={r.name ?? r.last_stage} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n_population)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtInt(r.n_churn)} />
                    </td>
                    <td className={TDR}>
                      <Val text={fmtPct(r.churn_rate)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <p className="text-body-sm text-text-secondary">
              <Txt text={funnel?.censoring_note} /> · 충성 기준의 근거: <Txt text={funnel?.loyal_rule?.basis} />
            </p>
          </>
        )}
      </Section>

      <Section title="하지 않은 것" note="파일이 스스로 적은, 이 분석이 계산하지 않은 항목과 그 이유입니다.">
        {(a.not_done ?? []).length === 0 ? (
          <p className="text-body-sm text-text-secondary">적힌 항목이 없습니다.</p>
        ) : (
          <ul className="list-disc pl-lg text-body-sm text-text">
            {(a.not_done ?? []).map((r) => (
              <li key={r.item}>
                <span className="text-text">{r.item}</span> — <Txt text={r.reason} />
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
