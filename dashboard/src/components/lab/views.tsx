/**
 * Server-rendered pieces of the experiment-lab screens: the header, the timeline, one card per
 * step, and the agent's note. They draw what the engine recorded (`world.json`) and nothing else.
 *
 * Reading rules are the dashboard's own (AGENTS.md): a value whose `status` is not "ok" is the
 * words 계산 불가 with its reason next to it, never a 0 and never hidden; row order is the record's
 * order; bars only place marks. The lab adds one more: every screen says these are exploratory
 * runs, separate from the sealed final evaluation.
 */
import Link from "next/link";

import type { LabAgentRecord, LabJob, LabMetric, LabStep, LabStrategyRow, LabWorld } from "@/lib/artifacts/lab-types";
import { armTitle, churnModelTitle, jobNotice, ruleSentence, stepTitle, strategyTitle } from "@/lib/format/lab";
import { fmtDec, fmtId, fmtInt, fmtKrw, fmtPct, fmtSeconds, fmtStamp, isNum } from "@/lib/format/sprint";
import { strategyGloss } from "@/lib/format/sprint-strategy";
import { StateChip } from "@/components/StateChip";
import { LabeledBars } from "@/components/sprint/charts";
import { Fact, Section, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

const okValue = (m: LabMetric | undefined | null): number | null => (m && m.status === "ok" && isNum(m.value) ? m.value : null);
const day = (stamp: string | null | undefined) => fmtStamp(stamp);

export function LabHeader({ title, description, children }: { title: string; description: string; children?: React.ReactNode }) {
  return (
    <header className="flex flex-col gap-md">
      <div className="flex flex-wrap items-end justify-between gap-md">
        <div className="min-w-0">
          <p className="text-label-md text-text-secondary">실험실</p>
          <h1 className="mt-xs text-headline-lg text-text">{title}</h1>
        </div>
        {children}
      </div>
      <p className="max-w-[80ch] text-body-md text-text-secondary">{description}</p>
      <LabNotice />
    </header>
  );
}

/** The one-line notice every lab screen carries: this is an exploratory run on virtual customers, not the sealed evaluation. */
export function LabNotice() {
  return (
    <p className="flex flex-wrap items-center gap-sm text-body-sm text-text-secondary" role="note">
      <StateChip state="provisional" label="탐색 실행" />
      <span>가상 고객으로 돌려 보는 실험입니다. 방향을 보는 용도이고, 봉인한 최종 평가(스프린트 결과)와는 별개입니다.</span>
    </p>
  );
}

/** The loop the product is built around — shown on the list page and above every world. */
export function LabFlow({ current }: { current?: number }) {
  const steps = ["세계 만들기", "예측 보기", "전략 비교", "채택해 진행", "다시 예측 · 비교"];
  return (
    <ol className="flex flex-wrap items-center gap-xs text-body-sm" aria-label="실험 흐름">
      {steps.map((label, i) => (
        <li key={label} className="flex items-center gap-xs">
          <span
            className={`inline-flex items-center gap-xs rounded-full border px-md py-xs ${
              current === i ? "border-primary bg-surface-selected font-semibold text-primary" : "border-border bg-surface text-text"
            }`}
          >
            <span className="font-mono">{i + 1}</span>
            {label}
          </span>
          {i < steps.length - 1 ? <span aria-hidden="true" className="text-text-secondary">→</span> : null}
        </li>
      ))}
    </ol>
  );
}

/**
 * The last command of this world, from `job.json`: waiting to start, running, refused, or failed.
 * The words come from `jobNotice` — a failure says what was recorded and where it stopped (#380 review P2).
 */
export function JobBanner({ job, world = null, held = false }: { job: LabJob | null; world?: LabWorld | null; held?: boolean }) {
  // The world record is passed so a failed decision can be matched to the step it saved (by the command's id) — looked up, not judged here.
  // `held` is the page's own reading of the hold (`standingHold`) — the banner must not invite a re-run the locked buttons refuse.
  const notice = jobNotice(job, world, held);
  if (job === null || notice === null) return null;
  const stamps = (
    <p className="mt-sm text-body-sm text-text-secondary">
      접수 <Txt text={fmtStamp(job.accepted_at ?? job.started_at)} /> · 마지막 기록 <Txt text={fmtStamp(job.updated_at)} />
    </p>
  );
  if (notice.tone === "starting" || notice.tone === "running") {
    const log = Array.isArray(job.log) ? job.log : [];
    return (
      <section className="rounded-lg border border-primary bg-surface-selected px-base py-md" aria-live="polite">
        <p className="text-label-md text-primary">{notice.title}</p>
        {notice.lines.map((line) => (
          <p key={line} className="mt-xs text-body-sm text-text">{line}</p>
        ))}
        <ol className="mt-sm flex flex-col gap-xs text-body-sm text-text">
          {log.map((line, i) => (
            <li key={i} className="flex gap-md">
              <span className="w-16 shrink-0 text-right font-mono text-text-secondary">{fmtSeconds(line.t)}</span>
              <span>{line.message}</span>
            </li>
          ))}
        </ol>
        {stamps}
        <p className="mt-xs text-body-sm text-text-secondary">끝나면 이 화면이 스스로 바뀝니다.</p>
      </section>
    );
  }
  return (
    <section className="rounded-lg border border-(--obs-notrun-border) bg-surface px-base py-md" role="alert">
      <StateChip state={notice.tone === "refused" ? "not_run" : "violation"} label={notice.title} />
      <ul className="mt-sm flex flex-col gap-xs text-body-sm text-text">
        {notice.lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {stamps}
    </section>
  );
}

/** Main-line segments in time order, with a marker wherever a comparison was run. */
export function Timeline({ world }: { world: LabWorld }) {
  const steps = world.steps ?? [];
  const main = steps.filter((s) => s.kind === "create" || s.kind === "advance");
  const compares = steps.filter((s) => s.kind === "compare" || s.kind === "explore");
  return (
    <Section title="타임라인" note="왼쪽에서 오른쪽으로 시간이 흐릅니다. 진행한 구간의 너비는 기간(일)에 비례하고(과거 기록 칸은 줄여 그렸습니다), ◆ 는 그 시점에서 전략을 갈라 견준 자리입니다.">
      <ol className="flex items-stretch gap-xs overflow-x-auto pb-xs">
        {main.map((s) => {
          const applied = s.kind === "advance" && typeof s.applied?.id === "string" && s.applied.id.length > 0;
          const marks = compares.filter((c) => c.at === s.end);
          return (
            <li
              key={s.index}
              className="flex shrink-0 items-stretch gap-xs"
              style={{ flexGrow: !isNum(s.days) || s.days <= 0 ? 1 : s.kind === "create" ? Math.min(s.days, 90) : s.days, flexBasis: "9.5rem" }}
            >
              <a
                href={`#step-${s.index}`}
                className={`obs-transition flex min-w-0 flex-1 flex-col justify-between gap-xs rounded-md border px-md py-sm ${
                  applied ? "border-primary bg-surface-selected" : "border-border bg-surface-muted"
                } hover:border-primary`}
              >
                <span className="text-label-md text-text">
                  {s.kind === "create" ? "과거 기록" : applied ? strategyTitle(s.applied?.id) : "처치 없이"}
                </span>
                <span className="text-body-sm text-text-secondary">
                  <Val text={fmtInt(s.days)} />일
                  <span className="block whitespace-nowrap"><Txt text={day(s.at)} /> ~</span>
                  <span className="block whitespace-nowrap"><Txt text={day(s.end)} /></span>
                </span>
              </a>
              {marks.map((c) => (
                <a key={c.index} href={`#step-${c.index}`} className="obs-transition flex w-16 shrink-0 flex-col items-center justify-center rounded-md border border-border-control bg-surface px-xs text-center text-body-sm text-text hover:border-primary">
                  <span aria-hidden="true" className="text-primary">◆</span>
                  비교
                </a>
              ))}
            </li>
          );
        })}
        <li className="flex w-28 shrink-0 flex-col items-center justify-center rounded-md border border-dashed border-border-control px-xs text-center text-body-sm text-text-secondary">
          지금
          <span className="whitespace-nowrap text-text"><Txt text={day(world.timeline?.now)} /></span>
        </li>
      </ol>
    </Section>
  );
}

function StepShell({ step, children }: { step: LabStep; children: React.ReactNode }) {
  return (
    <section id={`step-${step.index}`} className="flex scroll-mt-lg flex-col gap-md rounded-lg border border-border bg-surface p-base lg:p-lg">
      <div className="flex flex-wrap items-start justify-between gap-sm">
        <div className="min-w-0">
          <p className="text-label-md text-text-secondary">
            단계 <span className="font-mono">{fmtId(step.index)}</span> · <Txt text={day(step.at)} /> ~ <Txt text={day(step.end)} /> · <Val text={fmtInt(step.days)} />일
          </p>
          <h2 className="mt-xs text-headline-sm text-text">{stepTitle(step)}</h2>
        </div>
        <p className="text-body-sm text-text-secondary">실행 <Val text={fmtSeconds(step.seconds)} /></p>
      </div>
      {typeof step.note === "string" && step.note.length > 0 ? <p className="text-body-md text-text">메모 — {step.note}</p> : null}
      {children}
    </section>
  );
}

function MetricFact({ label, metric, signed = false }: { label: string; metric: LabMetric | undefined; signed?: boolean }) {
  const value = okValue(metric);
  return (
    <Fact label={label} strong>
      <Val text={fmtKrw(value, signed)} />
      {value === null && metric?.reason ? <span className="block text-body-sm text-text-secondary">{metric.reason}</span> : null}
    </Fact>
  );
}

function CreateCard({ step }: { step: LabStep }) {
  const types = Object.entries(step.metrics?.events_by_type ?? {});
  return (
    <StepShell step={step}>
      <dl className="grid grid-cols-2 gap-md md:grid-cols-4">
        <Fact label="가상 고객" strong><Val text={fmtInt(step.customers)} />명</Fact>
        <Fact label="기록된 이벤트" strong><Val text={fmtInt(step.event_count)} />건</Fact>
        <MetricFact label="매출" metric={step.metrics?.revenue} />
        <MetricFact label="이익(기여이익)" metric={step.metrics?.contribution_profit} />
      </dl>
      {types.length === 0 ? null : (
        <div>
          <h3 className="text-label-md text-text">이벤트 종류별 건수 — 쇼핑몰과 같은 형식의 기록</h3>
          <dl className="mt-sm grid grid-cols-1 gap-x-lg gap-y-xs sm:grid-cols-2 lg:grid-cols-3">
            {types.map(([name, count]) => (
              <div key={name} className="flex items-baseline justify-between gap-sm border-b border-border py-xs">
                <dt className="min-w-0 truncate font-mono text-body-sm text-text-secondary">{name}</dt>
                <dd className="whitespace-nowrap text-body-sm text-text"><Val text={fmtInt(count)} /></dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </StepShell>
  );
}

export function Prediction({ step }: { step: LabStep }) {
  const p = step.prediction;
  if (p === null || p === undefined) return null;
  const counts = p.churn?.histogram?.counts ?? [];
  let peak = 1;
  for (const c of counts) if (isNum(c) && c > peak) peak = c;
  const quadrants = Object.entries(p.quadrants?.counts ?? {});
  const missing = Object.entries(p.scores_missing ?? {});
  return (
    <div className="flex flex-col gap-md rounded-md border border-border bg-surface-muted p-md">
      <div>
        <h3 className="text-label-md text-text">이 시점의 예측 — 진행하기 전에 AI 가 본 것</h3>
        <p className="mt-xs text-body-sm text-text-secondary">
          이탈 예측 모델 · <Txt text={churnModelTitle(p.churn?.model)} />
          {isNum(p.churn?.training?.validation_roc_auc) ? (
            <> · 학습 중 검증 구별 점수 <Val text={fmtDec(p.churn?.training?.validation_roc_auc)} />(이 점수로 학습 횟수를 골라 낙관적입니다)</>
          ) : null}
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-md md:grid-cols-4">
        <Fact label="점수를 매긴 고객" strong><Val text={fmtInt(p.n_scored)} />명</Fact>
        <Fact label="보낼 수 있는 고객(Eligible)" strong><Val text={fmtInt(p.eligible?.n_eligible)} />명</Fact>
        <Fact label="떠날 위험 고객" strong>
          <Val text={fmtInt(p.churn?.n_at_risk)} />
          {isNum(p.churn?.n_at_risk) ? "명" : <span className="block text-body-sm text-text-secondary">이 모델에는 위험 기준값이 없습니다</span>}
        </Fact>
        <Fact label="평균 떠날 확률" strong><Val text={fmtPct(p.churn?.mean)} /></Fact>
      </dl>
      {counts.length === 0 ? null : (
        <figure className="flex flex-col gap-xs">
          <figcaption className="text-body-sm text-text-secondary">떠날 확률 분포 — 왼쪽 0%, 오른쪽 100% · 막대 위 숫자는 고객 수</figcaption>
          <ol className="flex h-28 items-end gap-xs" aria-label="떠날 확률 구간별 고객 수">
            {counts.map((c, i) => (
              <li key={i} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-xs">
                <span className="text-caption text-text"><Val text={fmtInt(c)} /></span>
                <span aria-hidden="true" className="w-full rounded-sm bg-primary" style={{ height: `${isNum(c) ? Math.max(2, (c / peak) * 70) : 0}%` }} />
              </li>
            ))}
          </ol>
          <p className="flex justify-between text-caption text-text-secondary"><span>0%</span><span>50%</span><span>100%</span></p>
        </figure>
      )}
      {quadrants.length === 0 ? null : (
        <dl className="grid grid-cols-2 gap-sm md:grid-cols-4">
          {quadrants.filter(([name]) => name !== "UNSCORED").map(([name, n]) => (
            <div key={name} className="rounded-md border border-border bg-surface px-md py-sm">
              <dt className="text-body-sm text-text-secondary">{QUADRANT[name] ?? name}</dt>
              <dd className="text-headline-sm text-text"><Val text={fmtInt(n)} />명</dd>
            </div>
          ))}
        </dl>
      )}
      {missing.length === 0 ? null : (
        <ul className="text-body-sm text-text">
          {missing.map(([key, why]) => (
            <li key={key}><StateChip state="not_run" label={`${key} 없음`} /> {why}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export const QUADRANT: Record<string, string> = {
  Persuadables: "보내야 사는 고객",
  "Sure Things": "안 보내도 사는 고객",
  "Lost Causes": "보내도 안 사는 고객",
  "Sleeping Dogs": "보내면 역효과인 고객",
};

function rowSub(row: LabStrategyRow, step: LabStep): string | null {
  const gloss = row.id === "RULE" ? ruleSentence(step.conditions?.rule) : strategyGloss(row.id);
  if (row.status === "ok") return gloss;
  const why = `실행하지 못했습니다 — ${row.reason ?? "사유 미표기"}`;
  return gloss === null ? why : `${gloss} ${why}`;
}

function Mix({ mix }: { mix: Record<string, number> | undefined }) {
  const entries = Object.entries(mix ?? {});
  if (entries.length === 0) return <span className="text-text-secondary">보내지 않음</span>;
  return (
    <>
      {entries.map(([arm, n]) => (
        <span key={arm} className="flex justify-between gap-md whitespace-nowrap">
          <span>{armTitle(arm)}</span>
          <Val text={fmtInt(n)} />
        </span>
      ))}
    </>
  );
}

function CompareCard({ step, worldId, canAct }: { step: LabStep; worldId: string; canAct: boolean }) {
  const rows = step.strategies ?? [];
  const budget = step.conditions?.budget;
  const check = step.prediction_check;
  const rule = ruleSentence(step.conditions?.rule);
  return (
    <StepShell step={step}>
      <dl className="grid grid-cols-2 gap-md md:grid-cols-4">
        <Fact label="기준 전략"><Txt text={step.baseline === null || step.baseline === undefined ? null : strategyTitle(step.baseline)} /></Fact>
        <Fact label="예산 상한">
          <Val text={fmtKrw(budget?.planning_krw)} />
          <span className="block text-body-sm text-text-secondary">{budget?.mode === "explicit" ? "직접 입력" : "기존 규칙의 계획 비용"}</span>
        </Fact>
        <Fact label="고를 수 있는 처치"><Txt text={(step.conditions?.arms ?? []).join(" · ")} /></Fact>
        <Fact label="사용자 규칙"><Txt text={rule ?? "쓰지 않음"} /></Fact>
      </dl>
      <Prediction step={step} />
      <div>
        <h3 className="text-label-md text-text">결과 — 기준 전략보다 얼마나 더 남겼나</h3>
        <p className="mt-xs text-body-sm text-text-secondary">같은 시점 · 같은 고객에서 갈라 <Val text={fmtInt(step.days)} />일 뒤의 이익 차이입니다. 0 선 왼쪽은 기준보다 손해입니다.</p>
        <LabeledBars
          ariaLabel="전략별 기준 대비 이익 차이"
          rows={rows.map((r) => {
            const v = okValue(r.incremental_profit);
            return { key: r.id, title: strategyTitle(r.id), sub: rowSub(r, step), value: v, display: fmtKrw(v, true) };
          })}
        />
      </div>
      <TableWrap label="전략별 상세">
        <thead>
          <tr>
            <th className={TH}>전략</th>
            <th className={THR}>대상 · 계획 비용</th>
            <th className={TH}>보낸 것</th>
            <th className={THR}>마케팅비</th>
            <th className={THR}>이익</th>
            <th className={THR}>떠난 비율</th>
            <th className={TH}>다음</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className={TD}><code className="font-mono text-label-md">{r.id}</code></td>
              <td className={TDR}>
                <Val text={fmtInt(r.n_targeted)} />명
                <span className="block text-body-sm text-text-secondary"><Val text={fmtKrw(r.planned_cost_krw)} /></span>
              </td>
              <td className={TD}><Mix mix={r.treatment_mix} /></td>
              <td className={TDR}><Val text={fmtKrw(okValue(r.metrics?.marketing_cost))} /></td>
              <td className={TDR}><Val text={fmtKrw(okValue(r.metrics?.contribution_profit))} /></td>
              <td className={TDR}>
                <Val text={fmtPct(okValue(r.churn_rate))} />
                {okValue(r.churn_rate) === null && r.churn_rate?.reason ? <span className="block max-w-40 whitespace-normal text-body-sm text-text-secondary">{r.churn_rate.reason}</span> : null}
              </td>
              <td className={TD}>
                {canAct && r.status === "ok" ? (
                  // `from` 은 이 비교 단계의 번호다 — 다음 단계 폼이 이 단계의 조건(모델 · 예산 · 처치 · 규칙)을 기록에서 다시 읽어 채운다.
                  <Link href={`/lab/${worldId}?do=advance&strategy=${r.id}&from=${step.index}#next`} className="whitespace-nowrap text-primary underline" prefetch={false}>
                    {r.id === "S0" ? "처치 없이 진행" : "이걸로 진행"}
                  </Link>
                ) : (
                  <span className="text-text-secondary">—</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </TableWrap>
      <div className="flex flex-wrap items-center justify-between gap-md">
        {check?.status === "ok" ? (
          <p className="text-body-sm text-text">
            <StateChip state="ok" label="예측을 실제와 대조" /> 처치하지 않은 세계(S0)에서 구별 점수(ROC-AUC) <Val text={fmtDec(check.roc_auc)} /> · 떠날 확률 상위 10% 고객 중 실제로 떠난 비율{" "}
            <Val text={fmtPct(check.top10_hit_rate)} /> (전체 <Val text={fmtPct(check.base_rate)} /> · <Val text={fmtInt(check.n)} />명)
          </p>
        ) : (
          <p className="text-body-sm text-text">
            <StateChip state="not_run" label="예측 대조 미실행" /> <Txt text={check?.reason} />
          </p>
        )}
        <Link href={`/lab/compare?a=${worldId}:${step.index}`} className="text-primary underline" prefetch={false}>
          다른 실험과 나란히 보기
        </Link>
      </div>
    </StepShell>
  );
}

function AdvanceCard({ step }: { step: LabStep }) {
  const applied = step.applied;
  const used = typeof applied?.id === "string" && applied.id.length > 0;
  return (
    <StepShell step={step}>
      <dl className="grid grid-cols-2 gap-md md:grid-cols-4">
        <Fact label="대상 고객" strong>{used ? <><Val text={fmtInt(applied?.n_targeted)} />명</> : <span className="text-text-secondary">보내지 않음</span>}</Fact>
        <MetricFact label="매출" metric={step.metrics?.revenue} />
        <MetricFact label="마케팅비" metric={step.metrics?.marketing_cost} />
        <MetricFact label="이익(기여이익)" metric={step.metrics?.contribution_profit} />
      </dl>
      {used ? (
        <div className="grid grid-cols-1 gap-md md:grid-cols-2">
          <div className="text-body-sm text-text"><p className="text-label-md text-text-secondary">보낸 것</p><Mix mix={applied?.treatment_mix} /></div>
          <div className="text-body-sm text-text">
            <p className="text-label-md text-text-secondary">조건</p>
            예산 상한 <Val text={fmtKrw(applied?.conditions?.budget?.planning_krw)} /> · 계획 비용 <Val text={fmtKrw(applied?.planned_cost_krw)} />
            {ruleSentence(applied?.conditions?.rule) === null ? null : <span className="block">{ruleSentence(applied?.conditions?.rule)}</span>}
          </div>
        </div>
      ) : null}
      {step.prediction ? <Prediction step={step} /> : null}
    </StepShell>
  );
}

export function StepCard({ step, worldId, canAct }: { step: LabStep; worldId: string; canAct: boolean }) {
  if (step.kind === "create") return <CreateCard step={step} />;
  if (step.kind === "compare" || step.kind === "explore") return <CompareCard step={step} worldId={worldId} canAct={canAct} />;
  if (step.kind === "advance") return <AdvanceCard step={step} />;
  return (
    <StepShell step={step}>
      <StateChip state="violation" label={`알 수 없는 단계 · ${step.kind}`} />
    </StepShell>
  );
}

export function AgentNote({ record, worldId }: { record: LabAgentRecord | null; worldId: string }) {
  if (record === null) {
    return <p className="text-body-sm text-text-secondary">아직 분석 기록이 없습니다. 단계를 한 번 이상 실행한 뒤 요청하면, 기록을 읽고 요약과 다음 실험을 제안합니다.</p>;
  }
  if (record.status !== "ok") {
    return (
      <div className="flex flex-col gap-xs">
        <StateChip state="not_run" label={record.status === "failed" ? "분석 실패" : "분석 미실행"} />
        <p className="text-body-sm text-text"><Txt text={record.reason} /></p>
      </div>
    );
  }
  const p = record.proposal;
  const query =
    p === null || p === undefined
      ? null
      : `do=${p.command === "advance" ? "advance" : "compare"}` +
        (p.command === "advance" ? (typeof p.strategy === "string" ? `&strategy=${p.strategy}` : "") : `&strategies=${(p.strategies ?? []).join(",")}`) +
        (isNum(p.days) ? `&days=${p.days}` : "") +
        (isNum(p.budget_krw) ? `&budget=${p.budget_krw}` : "") +
        (Array.isArray(p.arms) ? `&arms=${p.arms.join(",")}` : "") +
        (p.rule ? `&rule=${[p.rule.min_days_since_last_purchase, p.rule.max_days_since_last_purchase, p.rule.min_lifetime_order_count, p.rule.action].join(",")}` : "");
  return (
    <div className="flex flex-col gap-md">
      <p className="text-body-md text-text"><Txt text={record.summary} /></p>
      {(record.findings ?? []).length === 0 ? null : (
        <div>
          <p className="text-label-md text-text-secondary">관찰</p>
          <ul className="mt-xs list-disc pl-lg text-body-sm text-text">{(record.findings ?? []).map((f, i) => <li key={i}>{f}</li>)}</ul>
        </div>
      )}
      {(record.cautions ?? []).length === 0 ? null : (
        <div>
          <p className="text-label-md text-text-secondary">주의</p>
          <ul className="mt-xs list-disc pl-lg text-body-sm text-text">{(record.cautions ?? []).map((f, i) => <li key={i}>{f}</li>)}</ul>
        </div>
      )}
      {p === null || p === undefined ? (
        <p className="text-body-sm text-text"><StateChip state="not_run" label="제안 없음" /> <Txt text={record.proposal_rejected_reason ?? "제안을 내지 않았습니다"} /></p>
      ) : (
        <div className="rounded-md border border-primary bg-surface-selected p-md">
          <p className="text-label-md text-primary">다음 실험 제안</p>
          <p className="mt-xs text-body-sm text-text">
            {p.command === "advance" ? `${typeof p.strategy === "string" ? strategyTitle(p.strategy) : "처치 없이"} · ` : `${(p.strategies ?? []).join(" · ")} 비교 · `}
            <Val text={fmtInt(p.days)} />일
          </p>
          <p className="mt-xs text-body-sm text-text"><Txt text={p.rationale} /></p>
          <Link href={`/lab/${worldId}?${query}#next`} className="mt-sm inline-block text-label-md text-primary underline" prefetch={false}>
            이 제안으로 다음 단계 채우기
          </Link>
          <p className="mt-xs text-body-sm text-text-secondary">채우기만 합니다 — 실행은 사람이 버튼을 눌러야 됩니다.</p>
        </div>
      )}
      <p className="text-caption text-text-secondary">
        모델 <Txt text={record.model} /> · 단계 <Val text={fmtInt(record.based_on_steps)} />개 기준 · <Txt text={fmtStamp(record.created_at)} />
      </p>
    </div>
  );
}
