/**
 * The world as one row of days — and the two things that sit beside it.
 *
 * `LiveHistory`     while a world is being made: the customers, the past being recorded week by week, the events so far.
 * `WorldTimeline`   every recorded day of purchases, a numbered line where each decision was applied, and — past "지금" —
 *                   the next stretch as the picked strategy's parallel world already ran it. Under it, one bar per decision
 *                   with what its experiment measured.
 * `CustomerWorlds`  the customers the picked strategy sent something to, seen in two worlds side by side.
 *
 * Reading rules are the dashboard's (AGENTS.md). Rows, totals, the largest day and which customers to show are the
 * engine's (`step.timeline` · `job.progress.history`); this file joins rows in step order and scales bars to the
 * engine's own maximum. A day without an amount is its own mark, not a zero-height bar (DG-19). Time is drawn as
 * bars, never a line. Days are net sales of observed purchases — profit is measured per decision window, and the
 * screen says so where the bars are (DG-14).
 */
import type { LabCustomerWorlds, LabHistoryProgress, LabLedger, LabMetric, LabStep } from "@/lib/artifacts/lab-types";
import { armTitle, strategyTitle, strategyWho } from "@/lib/format/lab";
import { LOOP, UNVERIFIED_REASON, blockReason, circled, eventOrder, eventWord, monthTicks, worldTimeline, type LoopStage, type TimelineMarker } from "@/lib/format/lab-timeline";
import { fmtDec, fmtInt, fmtKrw, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { LabeledBars, type LabeledBarRow } from "@/components/sprint/charts";
import { Section, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

const okValue = (m: LabMetric | undefined | null): number | null => (m && m.status === "ok" && isNum(m.value) ? m.value : null);
/** Share of a scale as a CSS width/height. Layout only — the number beside the bar is the value. */
const share = (value: number, of: number): number => (of > 0 ? (Math.min(Math.max(value, 0), of) / of) * 100 : 0);

/* ── 세계를 만드는 동안 ─────────────────────────────────────────────────────── */

/**
 * The past being recorded. One bar per stretch the engine has finished (a week; the first can be shorter), empty slots
 * for the ones still to come. Counts are the engine's running totals — the screen adds nothing.
 */
export function LiveHistory({ history }: { history: LabHistoryProgress | undefined }) {
  if (history === undefined) return null;
  const weeks = Array.isArray(history.weeks) ? history.weeks : [];
  const planned = isNum(history.weeks_total) && history.weeks_total >= weeks.length ? history.weeks_total : weeks.length;
  let top: number | null = null;
  for (const week of weeks) if (isNum(week.events) && (top === null || week.events > top)) top = week.events;
  const slots = Array.from({ length: planned }, (_, i) => (i < weeks.length ? weeks[i] : null));
  const done = isNum(history.days_done) && isNum(history.days_total) && history.days_done === history.days_total;
  const head = weeks.length > 0 && isNum(weeks[0].days) && weeks[0].days !== 7 ? weeks[0].days : null;
  return (
    <div className="flex flex-col gap-md rounded-lg border border-border bg-surface-muted px-base py-md" aria-label="가상 고객의 지난 생활이 기록되는 과정">
      <dl className="grid grid-cols-1 gap-md sm:grid-cols-3">
        <div>
          <dt className="text-label-md text-text-secondary">가상 고객</dt>
          <dd className="text-headline-lg text-text"><Val text={fmtInt(history.customers)} />명</dd>
        </div>
        <div>
          <dt className="text-label-md text-text-secondary">지난 생활 — 하루씩 살게 한 날</dt>
          <dd className="text-headline-lg text-text">
            <Val text={fmtInt(history.days_done)} /> <span className="text-body-md text-text-secondary">/ <Val text={fmtInt(history.days_total)} />일</span>
          </dd>
        </div>
        <div>
          <dt className="text-label-md text-text-secondary">기록된 행동(이벤트)</dt>
          <dd className="text-headline-lg text-text"><Val text={fmtInt(history.events)} />건</dd>
        </div>
      </dl>
      {planned === 0 ? null : (
        <div className="flex flex-col gap-xs">
          {/* 주마다 기록된 이벤트 수 — 끝난 주만 막대가 있다. 아직 살지 않은 주는 빈 자리다(0 이 아니다) */}
          <div className="flex h-24 items-end gap-px" aria-hidden="true">
            {slots.map((week, i) =>
              week === null || !isNum(week.events) || top === null ? (
                <span key={i} className="h-full min-w-0 flex-1 border-b border-dashed border-border-control" />
              ) : (
                <span key={i} className="obs-transition min-w-0 flex-1 rounded-t-sm bg-primary" style={{ height: `max(2px, ${share(week.events, top)}%)` }} />
              ),
            )}
          </div>
          <p className="flex flex-wrap justify-between gap-x-md text-body-sm text-text-secondary">
            <span>
              <Txt text={fmtStamp(weeks[0]?.start)} /> 부터 · 막대 하나가 한 주에 기록된 이벤트 수입니다
              {head === null ? "" : ` (첫 막대는 ${head}일)`}
            </span>
            <span>
              {done ? "지난 생활을 모두 기록했습니다" : "쇼핑몰과 같은 형식으로 기록하는 중"} · <Val text={fmtInt(weeks.length)} /> / <Val text={fmtInt(planned)} />구간
            </span>
          </p>
        </div>
      )}
    </div>
  );
}

/**
 * What the world has recorded, by event type — the record's own order, a missing count stays 계산 불가.
 * Once the world exists its own record is shown (`created`); until then the engine's running tally (`history.by_type`),
 * and when the engine could not keep that tally its reason is shown instead of numbers.
 */
export function RecordedEvents({ created, history }: { created: LabStep | null | undefined; history: LabHistoryProgress | undefined }) {
  const final = created?.metrics?.events_by_type;
  const live = history?.by_type;
  if (final === undefined && live !== undefined && live.status !== "ok") {
    return (
      <p className="text-body-sm text-text">
        <StateChip state="not_run" label="종류별 건수 — 세지 못함" /> <Txt text={live.reason} />
      </p>
    );
  }
  const counts = final ?? live?.counts ?? {};
  const types = eventOrder(Object.keys(counts)).map((name) => [name, counts[name]] as const);
  if (types.length === 0) return null;
  let top: number | null = null;
  for (const [, count] of types) if (isNum(count) && (top === null || count > top)) top = count;
  return (
    <div className="flex flex-col gap-sm">
      <p className="text-label-md text-text">
        {final === undefined ? "지금까지 남은 기록" : "이 고객들이 남긴 기록"} — 이벤트 <Val text={fmtInt(types.length)} />종, 쇼핑몰이 남기는 것과 같은 형식입니다
      </p>
      <ul className="grid grid-cols-1 gap-x-lg gap-y-xs sm:grid-cols-2 xl:grid-cols-4">
        {types.map(([name, count]) => (
          <li key={name} className="flex flex-col gap-xs border-b border-border py-xs">
            <span className="flex items-baseline justify-between gap-sm">
              <span className="min-w-0 truncate text-body-sm text-text">{eventWord(name)}</span>
              <span className="whitespace-nowrap text-body-sm"><Val text={fmtInt(count)} /></span>
            </span>
            <span className="relative block h-1" aria-hidden="true">
              {isNum(count) && top !== null ? <span className="absolute inset-y-0 left-0 rounded-full bg-primary" style={{ width: `max(2px, ${share(count, top)}%)` }} /> : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/* ── 반복하는 흐름 ─────────────────────────────────────────────────────────── */

/** 예측 · 자동 실험 → 결정 → 적용 · 시간 진행 → 다시 처음으로. Where the run is now is marked three ways (words, weight, surface). */
export function LoopStrip({ stage }: { stage: LoopStage }) {
  return (
    <ol className="flex flex-wrap items-stretch gap-sm" aria-label="이 제품이 반복하는 흐름">
      {LOOP.map((item, i) => {
        const on = item.key === stage;
        return (
          <li
            key={item.key}
            aria-current={on ? "step" : undefined}
            className={`flex min-w-0 flex-1 basis-40 items-center gap-sm rounded-lg border px-md py-sm ${on ? "border-primary bg-surface-selected" : "border-border bg-surface"}`}
          >
            <span aria-hidden="true" className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono text-body-sm ${on ? "bg-primary text-on-primary" : "border border-border-control text-text-secondary"}`}>
              {i + 1}
            </span>
            <span className="min-w-0">
              <span className={`block text-label-md ${on ? "text-primary" : "text-text"}`}>{item.title}{on ? " — 지금" : ""}</span>
              <span className="block text-body-sm text-text-secondary">{item.sub}</span>
            </span>
          </li>
        );
      })}
      <li className="flex items-center px-sm text-body-sm text-text-secondary">↺ 결과를 장부에 적고 다시 1번으로</li>
    </ol>
  );
}

/* ── 타임라인 ──────────────────────────────────────────────────────────────── */

function decisionRow(marker: TimelineMarker): LabeledBarRow {
  const entry = marker.entry;
  const applied = entry?.applied ?? null;
  const row = (marker.source?.strategies ?? []).find((s) => s.id === applied);
  const who = applied === "S0" ? "아무것도 보내지 않고 진행" : `${strategyWho(applied) ?? strategyTitle(applied)} ${fmtInt(entry?.measured?.n_targeted) ?? "수 미표기"}명에게 적용`;
  const gain = okValue(entry?.measured?.incremental_profit);
  const parts = [
    `아무것도 하지 않았을 때보다 ${fmtKrw(okValue(entry?.measured?.vs_no_action), true) ?? "계산 불가"}`,
    `쓴 마케팅비 1원당 ${fmtDec(okValue(row?.return_per_won), 2) ?? "계산 불가"}원`,
  ];
  if (entry?.conditions?.verified !== true) parts.push(entry?.conditions?.reason ?? "적용 조건을 그 실험과 대조하지 못했습니다");
  return {
    key: `applied-${marker.step.index}`,
    mark: circled(marker.number),
    title: `${fmtStamp(marker.step.at) ?? "시각 미표기"} · ${who}`,
    sub: parts.join(" · "),
    value: gain,
    display: fmtKrw(gain, true),
  };
}

function pendingRow(step: LabStep): LabeledBarRow | null {
  const pick = step.decision?.pick ?? null;
  if (pick === null) return null;
  const row = (step.strategies ?? []).find((s) => s.id === pick);
  const gain = okValue(row?.incremental_profit);
  return {
    key: `pending-${step.index}`,
    mark: "지금",
    highlight: true,
    title: `${fmtStamp(step.at) ?? "시각 미표기"} · 결정 대기 — ${strategyWho(pick) ?? strategyTitle(pick)} ${fmtInt(row?.n_targeted) ?? "수 미표기"}명`,
    sub: `평행 세계에서 미리 잰 값입니다 · 아무것도 하지 않았을 때보다 ${fmtKrw(okValue(row?.vs_no_action), true) ?? "계산 불가"} · 쓴 마케팅비 1원당 ${fmtDec(okValue(row?.return_per_won), 2) ?? "계산 불가"}원`,
    value: gain,
    display: fmtKrw(gain, true),
  };
}

/**
 * Every recorded day as a bar, decisions as numbered lines, the previewed stretch after "지금".
 * `stage` only moves the highlight of the loop strip above the chart.
 */
export function WorldTimeline({ steps, ledger, worldNow, stage }: { steps: LabStep[]; ledger: LabLedger | null | undefined; worldNow: unknown; stage: LoopStage }) {
  const explores = steps.filter((s) => s.kind === "explore");
  if (explores.length === 0) return null;
  const line = worldTimeline(steps, ledger, worldNow);
  const total = line.days.length;
  const at = (index: number) => `${(index / total) * 100}%`;
  // 결정을 처음 적용한 날의 자리 — 그날부터의 막대를 다른 색으로 그린다. 번호가 붙은 결정만 센다(직접 진행한 구간은 색을 바꾸지 않는다)
  const firstApplied = line.appliedFrom;
  const ticks = monthTicks(line.days);
  const pending = explores[explores.length - 1];
  const waiting = typeof worldNow === "string" && pending.at === worldNow && steps[steps.length - 1] === pending ? pendingRow(pending) : null;
  const rows: LabeledBarRow[] = [...line.markers.filter((m) => m.number !== null).map(decisionRow), ...(waiting === null ? [] : [waiting])];
  const previewBlock = line.preview?.timeline?.preview;
  return (
    <Section
      title="지금까지의 흐름 — 실험하고, 결정하고, 그 결과를 봅니다"
      note="이 가상 고객들의 하루하루를 처음부터 그렸습니다. 결정을 적용한 날마다 번호가 붙은 선이 생깁니다."
    >
      <LoopStrip stage={stage} />
      {total === 0 ? (
        <p className="text-body-md text-text">
          <StateChip state="not_run" label="타임라인 기록 없음" /> 이 세계의 자동 실험에는 날짜별 기록이 없습니다 — 다음 자동 실험부터 처음 날짜까지 한꺼번에 실립니다.
        </p>
      ) : (
        <div className="flex flex-col gap-sm">
          <div className="flex flex-wrap items-baseline justify-between gap-x-lg gap-y-xs">
            <p className="text-label-md text-text">
              날짜별 구매 금액(순매출) · <Txt text={fmtStamp(line.from)} /> ~ <Txt text={fmtStamp(line.to)} />
              {line.preview === null ? "" : " · 그 뒤는 미리 본 구간"}
            </p>
            <p className="text-body-sm text-text-secondary">막대 높이의 기준 — 그려진 날 가운데 가장 큰 금액 <Val text={fmtKrw(line.scale)} /></p>
          </div>
          <div className="relative pt-lg">
            <div className="relative h-44 rounded-md border border-border bg-surface" aria-hidden="true">
              {line.preview === null ? null : <span className="absolute inset-y-0 right-0 bg-surface-selected" style={{ left: at(line.mainDays) }} />}
              {/* 하루가 막대 하나 — 폭을 살짝 겹쳐 그려 막대 사이에 실금이 생기지 않게 한다. 높이는 가장 많이 팔린 날 대비 */}
              <svg className="absolute inset-0 h-full w-full" viewBox={`0 0 ${total} 100`} preserveAspectRatio="none">
                {line.days.map((day, i) =>
                  day.revenue === null || line.scale === null ? (
                    // 금액이 빈 날 · 근거 확인 전의 옛 기록뿐인 날 — 높이 0 인 막대가 아니라 다른 색의 짧은 표식이다(DG-19)
                    <rect key={i} x={i} y={95} width={1} height={5} className="fill-(--obs-notrun-border)" />
                  ) : (
                    <rect
                      key={i}
                      x={i}
                      y={100 - Math.max(share(day.revenue, line.scale), 0.6)}
                      width={1.06}
                      height={Math.max(share(day.revenue, line.scale), 0.6)}
                      className={day.kind === "preview" ? "fill-primary opacity-40" : firstApplied !== null && i >= firstApplied ? "fill-primary" : "fill-border-control"}
                    />
                  ),
                )}
              </svg>
              {line.markers.map((m) => (m.index < 0 ? null : <span key={m.step.index} className="absolute inset-y-0 w-px bg-text" style={{ left: at(m.index) }} />))}
              {line.behind ? null : <span className="absolute inset-y-0 w-0.5 bg-text" style={{ left: at(line.mainDays) }} />}
            </div>
            {/* 표시선의 이름표 — 번호는 아래 목록의 같은 번호다 */}
            {line.markers.map((m) =>
              m.index < 0 ? null : (
                <span key={m.step.index} className="absolute top-0 -translate-x-1/2 rounded-full bg-text px-sm text-body-sm font-semibold text-on-primary" style={{ left: at(m.index) }}>
                  {circled(m.number)}
                </span>
              ),
            )}
            {line.behind ? null : (
              <span
                className={`absolute top-0 rounded-full border border-text bg-surface px-sm text-body-sm font-semibold text-text ${line.preview === null ? "-translate-x-full" : "-translate-x-1/2"}`}
                style={{ left: at(line.mainDays) }}
              >
                지금
              </span>
            )}
          </div>
          <div className="relative h-5" aria-hidden="true">
            {ticks.map((tick) => (
              <span key={tick.index} className="absolute top-0 whitespace-nowrap border-l border-border-control pl-xs text-body-sm text-text-secondary" style={{ left: at(tick.index) }}>
                {tick.label}
              </span>
            ))}
          </div>
          <ul className="flex flex-wrap gap-x-lg gap-y-xs text-body-sm text-text-secondary">
            <li><span aria-hidden="true" className="mr-xs inline-block h-3 w-3 rounded-sm bg-border-control align-middle" />결정 전의 지난 기록</li>
            <li><span aria-hidden="true" className="mr-xs inline-block h-3 w-3 rounded-sm bg-primary align-middle" />결정을 적용해 진행한 날</li>
            {line.preview === null ? null : (
              <li><span aria-hidden="true" className="mr-xs inline-block h-3 w-3 rounded-sm bg-primary align-middle opacity-40" />미리 본 구간 — 고른 방법({strategyTitle(previewBlock?.strategy)})의 평행 세계, 아직 적용 전</li>
            )}
            <li><span aria-hidden="true" className="mr-xs inline-block h-3 w-px bg-text align-middle" />번호 선 — 그날 결정을 적용했습니다</li>
            {line.unverified.length === 0 ? null : (
              <li><span aria-hidden="true" className="mr-xs inline-block h-1 w-3 bg-(--obs-notrun-border) align-middle" />바닥의 짧은 표식 — 근거 확인 전에 저장된 날(값을 그리지 않습니다)</li>
            )}
            {line.manual ? <li><span aria-hidden="true" className="mr-xs inline-block h-3 w-px bg-text align-middle" />「직접」 선 — 결정 기록 없이 직접 실험에서 진행한 구간입니다(막대 색은 바꾸지 않습니다)</li> : null}
          </ul>
          {line.preview === null || previewBlock === undefined ? null : (
            <p className="text-body-sm text-text">
              <Txt text={previewBlock.note} /> 미리 본 구간의 구매 금액 합 <Val text={fmtKrw(previewBlock.revenue_total)} />
              {previewBlock.matches_window === true ? " — 그 평행 세계의 구간 매출과 같습니다." : previewBlock.matches_window === false ? "" : " — 구간 매출과는 대조하지 못했습니다."}
              {previewBlock.matches_window === false ? <> <StateChip state="violation" label="날짜별 합이 구간 매출과 다름" /></> : null}
            </p>
          )}
          {line.unknownDates.length === 0 ? null : (
            <p className="text-body-sm text-text">
              <StateChip state="not_run" label="금액이 빈 날" /> 막대 대신 바닥의 짧은 표식으로 그렸습니다 — {line.unknownDates.join(" · ")}
            </p>
          )}
          {/* 근거 확인 전 형식으로 저장된 조각 — 값은 그리지 않고 자리만 표식으로 둔다. 사유는 늘 보인다(DG-14) */}
          {line.unverified.map((seg) => (
            <p key={`unverified-${seg.step}`} className="text-body-sm text-text">
              <StateChip state="not_run" label="근거 확인 전 기록 — 값을 그리지 않음" /> 단계 <Val text={fmtInt(seg.step)} /> · <Txt text={fmtStamp(seg.from)} /> ~ <Txt text={fmtStamp(seg.to)} /> · {UNVERIFIED_REASON}
            </p>
          ))}
          {line.replaced.map((seg) => (
            <p key={`replaced-${seg.step}`} className="text-body-sm text-text-secondary">
              단계 <Val text={fmtInt(seg.step)} /> 이 <Txt text={fmtStamp(seg.from)} /> ~ <Txt text={fmtStamp(seg.to)} /> 을 근거를 확인해 다시 실었습니다 — 겹치는 날짜는 나중에 실은 값 하나만 그립니다.
            </p>
          ))}
          {line.behind ? (
            <p className="text-body-sm text-text">
              <StateChip state="provisional" label="타임라인이 지금보다 앞에서 끝남" /> 날짜별 기록은 <Txt text={fmtStamp(line.to)} /> 까지입니다. 그 뒤의 진행은 다음 자동 실험이 실어 줍니다.
            </p>
          ) : null}
          {line.gaps.map((gap) => (
            <p key={gap.next} className="text-body-sm text-text">
              <StateChip state="violation" label="기록이 이어지지 않음" /> <Txt text={fmtStamp(gap.after)} /> 다음 기록이 <Txt text={fmtStamp(gap.next)} /> 에서 시작합니다.
            </p>
          ))}
        </div>
      )}
      {line.problems.map((problem) => (
        <p key={`${problem.step}-${problem.block}`} className="text-body-sm text-text">
          <StateChip state="not_run" label={`${problem.block} — 만들지 못함`} /> 단계 <Val text={fmtInt(problem.step)} /> · {problem.reason}
        </p>
      ))}
      {rows.length === 0 ? null : (
        <div className="flex flex-col gap-xs">
          <h3 className="text-label-md text-text">결정마다 실험에서 잰 차이 — 기존 규칙보다 더 남긴 이익</h3>
          <LabeledBars rows={rows} ariaLabel="결정마다 기존 규칙보다 더 남긴 이익" />
        </div>
      )}
      <p className="text-body-sm text-text-secondary" role="note">
        <Txt text={pending.timeline?.note ?? explores.find((s) => s.timeline?.note)?.timeline?.note} />
      </p>
    </Section>
  );
}

/* ── 고객별 ────────────────────────────────────────────────────────────────── */

function PairBar({ value, scale, tone }: { value: number | undefined; scale: number | null | undefined; tone: "sent" | "unsent" }) {
  if (!isNum(value) || !isNum(scale)) return <span className="block h-2" />;
  return (
    <span className="relative block h-2" aria-hidden="true">
      <span className={`absolute inset-y-0 left-0 rounded-full ${tone === "sent" ? "bg-primary" : "bg-border-control"}`} style={{ width: value === 0 ? "2px" : `max(2px, ${share(value, scale)}%)` }} />
    </span>
  );
}

/**
 * The same customers in two worlds. Possible only because the customers are simulated — and the screen says so.
 * Counts and sums are the engine's; the rows are the ones it chose, in its order.
 */
export function CustomerWorlds({ step }: { step: LabStep }) {
  const view: LabCustomerWorlds | undefined = step.timeline?.customers;
  if (view === undefined) return null;
  // 만들지 못한 것도, 근거 확인 전 형식으로 저장된 것도 값을 그리지 않는다 — 사유를 그 자리에 적는다
  const why = blockReason(view);
  if (why !== null) {
    return (
      <Section title="고객별로 보기 — 같은 고객의 두 세계">
        <p className="text-body-md text-text"><StateChip state="not_run" label={view.status === "ok" ? "근거 확인 전 기록 — 값을 그리지 않음" : "만들지 못함"} /> <Txt text={why} /></p>
      </Section>
    );
  }
  const rows = Array.isArray(view.rows) ? view.rows : [];
  const tiles: { label: string; value: number | undefined; note: string }[] = [
    { label: "보냈을 때 더 산 고객", value: view.bought_more, note: "구매 금액이 늘었습니다" },
    { label: "두 세계에서 같은 고객", value: view.bought_same, note: "보내도 보내지 않아도 같았습니다" },
    { label: "보냈을 때 덜 산 고객", value: view.bought_less, note: "구매 금액이 줄었습니다" },
  ];
  return (
    <Section
      title="고객별로 보기 — 같은 고객의 두 세계"
      note={`고른 방법(${strategyTitle(view.strategy)})이 쿠폰이나 알림을 보낸 고객을, 보낸 세계와 아무것도 보내지 않은 세계에서 나란히 봅니다.`}
    >
      <div className="grid grid-cols-1 gap-md lg:grid-cols-2">
        <div className="flex flex-col gap-sm rounded-lg border border-border bg-surface-muted px-base py-md">
          <p className="text-label-md text-text">보낸 고객 <Val text={fmtInt(view.n_targeted)} />명 가운데, 그 기간에 구매한 고객</p>
          <div className="flex flex-col gap-xs">
            <p className="flex items-baseline justify-between gap-md text-body-md text-text">
              <span>보낸 세계</span>
              <span className="text-headline-sm"><Val text={fmtInt(view.buyers_with)} />명</span>
            </p>
            <PairBar value={view.buyers_with} scale={view.n_targeted} tone="sent" />
            <p className="mt-xs flex items-baseline justify-between gap-md text-body-md text-text">
              <span>아무것도 보내지 않은 세계</span>
              <span className="text-headline-sm"><Val text={fmtInt(view.buyers_without)} />명</span>
            </p>
            <PairBar value={view.buyers_without} scale={view.n_targeted} tone="unsent" />
          </div>
          <p className="text-body-sm text-text-secondary">
            주문은 보낸 세계 <Val text={fmtInt(view.orders_with)} />건 · 보내지 않은 세계 <Val text={fmtInt(view.orders_without)} />건입니다.
          </p>
        </div>
        <div className="flex flex-col gap-sm rounded-lg border border-border bg-surface-muted px-base py-md">
          <p className="text-label-md text-text">이 고객들의 구매 금액 합</p>
          <dl className="grid grid-cols-2 gap-md">
            <div>
              <dt className="text-body-sm text-text-secondary">보낸 세계</dt>
              <dd className="text-headline-sm text-text"><Val text={fmtKrw(view.revenue_with)} /></dd>
            </div>
            <div>
              <dt className="text-body-sm text-text-secondary">보내지 않은 세계</dt>
              <dd className="text-headline-sm text-text"><Val text={fmtKrw(view.revenue_without)} /></dd>
            </div>
          </dl>
          <p className="text-body-md text-text">두 세계의 차이 <span className="text-headline-sm text-primary"><Val text={fmtKrw(view.revenue_difference, true)} /></span></p>
          {typeof view.revenue_reason === "string" && view.revenue_reason.length > 0 ? <p className="text-body-sm text-text">{view.revenue_reason}</p> : null}
          <p className="text-body-sm text-text-secondary">구매 금액이고 이익이 아닙니다 — 원가와 쿠폰 비용을 뺀 이익은 위 결정 카드의 값입니다.</p>
        </div>
      </div>
      <dl className="grid grid-cols-1 gap-sm sm:grid-cols-3">
        {tiles.map((tile) => (
          <div key={tile.label} className="rounded-lg border border-border bg-surface px-base py-sm">
            <dt className="text-label-md text-text-secondary">{tile.label}</dt>
            <dd className="text-headline-sm text-text"><Val text={fmtInt(tile.value)} />명</dd>
            <dd className="text-body-sm text-text-secondary">{tile.note}</dd>
          </div>
        ))}
      </dl>
      {isNum(view.amount_unknown) && view.amount_unknown > 0 ? (
        <p className="text-body-sm text-text"><StateChip state="not_run" label="금액을 알 수 없는 고객" /> <Val text={fmtInt(view.amount_unknown)} />명은 위 세 칸에 넣지 않았습니다.</p>
      ) : null}
      {rows.length === 0 ? null : (
        <div className="flex flex-col gap-xs">
          <h3 className="text-label-md text-text">두 세계의 차이가 가장 큰 고객</h3>
          <TableWrap label="두 세계의 차이가 가장 큰 고객">
            <thead>
              <tr>
                <th className={TH}>고객</th>
                <th className={TH}>보낸 것</th>
                <th className={THR}>보낸 세계</th>
                <th className={THR}>보내지 않은 세계</th>
                <th className={THR}>차이</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={row.customer_id ?? i}>
                  <td className={TD}><code className="font-mono text-body-sm">{row.customer_id ?? "미표기"}</code></td>
                  <td className={TD}>{typeof row.treatment === "string" ? armTitle(row.treatment) : "미표기"}</td>
                  <td className={TDR}>
                    <Val text={fmtKrw(row.revenue_with)} /> <span className="text-body-sm text-text-secondary">· 주문 <Val text={fmtInt(row.orders_with)} />건</span>
                    <PairBar value={row.revenue_with} scale={view.row_scale} tone="sent" />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtKrw(row.revenue_without)} /> <span className="text-body-sm text-text-secondary">· 주문 <Val text={fmtInt(row.orders_without)} />건</span>
                    <PairBar value={row.revenue_without} scale={view.row_scale} tone="unsent" />
                  </td>
                  <td className={TDR}><Val text={fmtKrw(row.difference, true)} /></td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
          <p className="text-body-sm text-text-secondary"><Txt text={view.rows_order} /></p>
        </div>
      )}
      <p className="text-body-sm text-text" role="note">
        <Txt text={view.note} /> 아무것도 보내지 않은 고객 가운데 그 기간에 구매가 있던 <Val text={fmtInt(view.others?.n_with_purchases)} />명 중 두 세계의 구매가 달랐던 고객은{" "}
        <Val text={fmtInt(view.others?.changed)} />명입니다.
      </p>
    </Section>
  );
}
