/**
 * Customer value (SRS DB-006 — CLV View): the distribution of the 12-month predicted value, the top 20% the run
 * flagged as high-value, and the customers with the largest predicted value.
 *
 * The numbers come from `clv_distribution.json`, which a separate command writes into the run folder
 * (`python -m src.decision.clv_distribution_report`) from the run's own per-customer predictions. This screen
 * computes nothing: bins, shares, the top-20% share and the ranking are the file's. A customer without a
 * predicted value is a count with its reason, never a zero; a section the producer could not compute shows
 * its reason. The conclusion (how much of the predicted value the top 20% hold) comes first.
 *
 * These are predictions for virtual customers — that sentence is on the screen at all times (DG-14).
 */
import type { Metadata } from "next";

import { loadSprint, pinSprintDir, sprintSource } from "@/lib/artifacts/sprint";
import type { ClvDistribution } from "@/lib/artifacts/sprint-types";
import { fmtAuto, fmtInt, fmtKrw, fmtPct } from "@/lib/format/sprint";
import { CLV_COMMAND, CLV_NOTICE, binRows, clvFileState, clvSection, type ClvSectionState } from "@/lib/format/sprint-clv";
import { StateChip } from "@/components/StateChip";
import { LabeledBars } from "@/components/sprint/charts";
import { Fact, Section, SprintGate, SprintHeader, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "스프린트 결과 · 고객 가치" };

const DESCRIPTION = "고객마다 예측한 앞으로 12개월의 가치가 어떻게 퍼져 있는지, 상위 20% 고객이 그 가운데 얼마를 차지하는지, 가치가 가장 큰 고객이 누구인지입니다.";

function NotComputed({ state }: { state: ClvSectionState }) {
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

export default async function ClvPage() {
  const source = sprintSource();
  // 한 요청은 한 실행 폴더에서 읽는다 — `latest` 가 바뀌는 순간에 run_meta 와 이 파일이 두 실행으로 갈리지 않게 한다.
  const dir = pinSprintDir();
  const loaded = await loadSprint("clv_distribution", dir);

  if (loaded.kind !== "ok") {
    return (
      <div className="flex flex-col gap-lg">
        <SprintHeader title="고객 가치" description={DESCRIPTION} source={source} header={null} />
        <SprintGate result={loaded} />
        {loaded.kind === "missing" ? (
          <Section title="이 파일을 만드는 방법" note="실행 루프가 아니라 끝난 실행에 따로 돌리는 명령이 만듭니다. 모델을 다시 돌리지 않고, 그 실행이 남긴 고객별 예측 파일을 읽습니다.">
            <code className="block overflow-x-auto rounded-md bg-surface-selected px-sm py-xs font-mono text-caption text-text">{CLV_COMMAND}</code>
          </Section>
        ) : null}
      </div>
    );
  }

  const a: ClvDistribution = loaded.artifact;
  const file = clvFileState(a.status);
  const high = a.high_value ?? null;
  const summary = a.summary ?? null;
  const hist = a.histogram ?? null;
  const top = a.top_customers ?? null;
  const highState = clvSection(high);
  const summaryState = clvSection(summary);
  const histState = clvSection(hist);
  const topState = clvSection(top);
  const bins = binRows(hist);
  const topRows = topState.kind === "ok" && Array.isArray(top?.rows) ? top.rows : [];
  const bySegment = highState.kind === "ok" && Array.isArray(high?.by_segment) ? high.by_segment : null;
  const segments = a.source?.segments ?? null;
  const discount = fmtPct(a.settings?.annual_discount_rate, 0);
  const horizon = fmtAuto(a.settings?.horizon_months, 0);

  return (
    <div className="flex flex-col gap-lg">
      <SprintHeader title="고객 가치" description={DESCRIPTION} source={source} header={a} />

      <section className="flex flex-col gap-xs rounded-lg border border-(--obs-provisional-border) bg-surface px-base py-md" role="note">
        <p className="flex flex-wrap items-center gap-sm text-body-md text-text">
          <StateChip state="provisional" label="예측값 · 가상 고객" />
          <span>{typeof a.what === "string" && a.what.length > 0 ? a.what : CLV_NOTICE}</span>
        </p>
        <p className="text-body-sm text-text-secondary">
          기준: <Txt text={a.basis} />
          {horizon === null ? null : <> · 기간 {horizon}개월</>}
          {discount === null ? null : <> · 연 할인율 {discount}</>}
        </p>
      </section>

      <Section title="이 파일의 상태" note="파일을 만든 명령이 스스로 적은 상태입니다.">
        <div className="flex flex-wrap items-center gap-sm">
          <StateChip state={file.state} label={file.label} />
        </div>
        {(a.status_reasons ?? []).length === 0 ? null : (
          <ul className="list-disc pl-lg text-body-sm text-text">
            {(a.status_reasons ?? []).map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        )}
      </Section>

      <Section
        title="상위 20% 고객이 예측 가치의 얼마를 차지하나 (DB-006 · CLV-003)"
        note="상위 고객은 실행이 고객별 파일에 「상위」로 적은 고객입니다. 이 화면도, 이 파일을 만든 명령도 다시 가르지 않았습니다."
      >
        <NotComputed state={highState} />
        {highState.kind !== "ok" ? null : (
          <>
            <dl className="grid grid-cols-2 gap-lg lg:grid-cols-4">
              <div className="flex min-w-0 flex-col gap-xs">
                <dt className="text-label-md text-text-secondary">상위 고객이 차지하는 예측 가치의 몫</dt>
                <dd className="text-headline-lg text-text"><Val text={fmtPct(high?.share_of_total)} /></dd>
              </div>
              <Fact label="상위 고객 수" strong>
                <Val text={fmtInt(high?.n)} />명 <span className="text-body-sm text-text-secondary">(값 있는 고객의 <Val text={fmtPct(high?.share_of_valued_customers)} />)</span>
              </Fact>
              <Fact label="상위에 드는 가장 낮은 값" strong><Val text={fmtKrw(high?.threshold_krw)} /></Fact>
              <Fact label="평균 — 상위 고객 / 나머지 고객" strong>
                <Val text={fmtKrw(high?.mean_krw)} /> / <Val text={fmtKrw(high?.rest?.mean_krw)} />
              </Fact>
            </dl>
            <p className="text-body-sm text-text-secondary">
              세는 규칙: <Txt text={high?.rule} /> · 실행 설정의 상위 비율 <Val text={fmtPct(high?.configured_share, 0)} /> · 나머지 고객 <Val text={fmtInt(high?.rest?.n)} />명
            </p>
            {bySegment === null ? (
              <p className="text-body-sm text-text">
                <StateChip state="not_run" label="고객군별 수 없음" /> <Txt text={segments?.reason ?? "고객군 파일을 붙이지 못했습니다"} />
              </p>
            ) : (
              <TableWrap label="상위 고객의 고객군 구성">
                <thead>
                  <tr>
                    <th className={TH}>고객군(파일의 이름 그대로)</th>
                    <th className={THR}>상위 고객 수</th>
                    <th className={THR}>상위 고객 중 비중</th>
                  </tr>
                </thead>
                <tbody>
                  {bySegment.map((row, i) => (
                    <tr key={typeof row.segment === "string" ? row.segment : `s${i}`}>
                      <td className={TD}><code className="font-mono"><Txt text={row.segment} /></code></td>
                      <td className={TDR}><Val text={fmtInt(row.n)} /></td>
                      <td className={TDR}><Val text={fmtPct(row.share)} /></td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </>
        )}
      </Section>

      <Section
        title="고객 가치 분포 (DB-006)"
        note="값이 있는 고객만 구간에 셉니다. 값이 없는 고객은 0원으로 세지 않고 아래에 따로 적습니다."
      >
        <dl className="grid grid-cols-2 gap-lg md:grid-cols-4">
          <Fact label="값이 있는 고객" strong><Val text={fmtInt(a.customers?.n_with_clv)} />명</Fact>
          <Fact label="값이 없는 고객" strong><Val text={fmtInt(a.customers?.n_without_clv)} />명</Fact>
          <Fact label="중앙값" strong><Val text={summaryState.kind === "ok" ? fmtKrw(summary?.median_krw) : null} /></Fact>
          <Fact label="평균" strong><Val text={summaryState.kind === "ok" ? fmtKrw(summary?.mean_krw) : null} /></Fact>
          <Fact label="하위 10% 지점"><Val text={summaryState.kind === "ok" ? fmtKrw(summary?.p10_krw) : null} /></Fact>
          <Fact label="상위 10% 지점"><Val text={summaryState.kind === "ok" ? fmtKrw(summary?.p90_krw) : null} /></Fact>
          <Fact label="가장 큰 값"><Val text={summaryState.kind === "ok" ? fmtKrw(summary?.max_krw) : null} /></Fact>
          <Fact label="예측 가치의 합"><Val text={summaryState.kind === "ok" ? fmtKrw(summary?.total_krw) : null} /></Fact>
        </dl>
        <p className="text-body-sm text-text">
          값이 없는 이유: <Txt text={a.customers?.without_reason} />
        </p>
        <NotComputed state={summaryState} />
        <NotComputed state={histState} />
        {histState.kind !== "ok" ? null : (
          <>
            <LabeledBars rows={bins} ariaLabel="고객 가치 구간별 고객 수" />
            <p className="text-body-sm text-text-secondary">
              구간 규칙: <Txt text={hist?.rule} />
            </p>
          </>
        )}
      </Section>

      <Section
        title="예측 가치가 가장 큰 고객 (DB-006)"
        note="가상 고객입니다. 고객군 · 4분면 · 떠날 확률도 모두 예측이고, 한 사람의 실제 결과가 아닙니다."
      >
        <NotComputed state={topState} />
        {topState.kind !== "ok" ? null : (
          <>
            <TableWrap label="예측 가치가 가장 큰 고객">
              <thead>
                <tr>
                  <th className={THR}>순위</th>
                  <th className={TH}>고객</th>
                  <th className={THR}>예측 가치(12개월)</th>
                  <th className={THR}>백분위</th>
                  <th className={TH}>상위 표시</th>
                  <th className={TH}>고객군</th>
                  <th className={TH}>4분면(예측)</th>
                  <th className={THR}>떠날 확률</th>
                </tr>
              </thead>
              <tbody>
                {topRows.map((row, i) => (
                  <tr key={typeof row.customer_id === "string" ? row.customer_id : `r${i}`}>
                    <td className={TDR}><Val text={fmtInt(row.rank)} /></td>
                    <td className={TD}><code className="font-mono"><Txt text={row.customer_id} /></code></td>
                    <td className={TDR}><Val text={fmtKrw(row.predicted_clv_12m)} /></td>
                    <td className={TDR}><Val text={fmtPct(row.clv_percentile)} /></td>
                    <td className={TD}><Txt text={row.high_value === true ? "상위" : row.high_value === false ? "아님" : null} /></td>
                    <td className={TD}><code className="font-mono"><Txt text={row.segment} /></code></td>
                    <td className={TD}><Txt text={row.quadrant} /></td>
                    <td className={TDR}><Val text={fmtPct(row.churn_probability)} /></td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <p className="text-body-sm text-text-secondary">
              고른 규칙: <Txt text={top?.rule} />
            </p>
          </>
        )}
      </Section>

      <Section title="이 파일이 읽은 것" note="값을 믿는 근거입니다. 만든 명령이 실행 기록과 대조한 내용을 그대로 적습니다.">
        <dl className="grid grid-cols-1 gap-md md:grid-cols-2">
          <Fact label="고객별 예측 파일">
            <code className="font-mono text-body-sm"><Txt text={a.source?.predictions?.file} /></code> · <Val text={fmtInt(a.source?.predictions?.rows)} />행
          </Fact>
          <Fact label="모형 판본"><code className="font-mono text-body-sm break-all"><Txt text={a.source?.predictions?.clv_model_version} /></code></Fact>
          <Fact label="예측 파일의 대조"><Txt text={a.source?.predictions?.checked_against} /></Fact>
          <Fact label="고객군 파일">
            {clvSection(segments).kind === "ok" ? (
              <>
                <code className="font-mono text-body-sm"><Txt text={segments?.file} /></code> · <Txt text={segments?.checked_against} />
              </>
            ) : (
              <>
                <StateChip state="not_run" label="붙이지 못함" /> <Txt text={segments?.reason} />
              </>
            )}
          </Fact>
          <Fact label="정의 문서"><code className="font-mono text-body-sm"><Txt text={a.decision} /></code></Fact>
          <Fact label="만드는 명령"><code className="font-mono text-caption break-all">{CLV_COMMAND}</code></Fact>
        </dl>
      </Section>
    </div>
  );
}
