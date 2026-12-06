/**
 * One world: its timeline, every step in order with the prediction and the result it produced,
 * and — fixed beside them — the controls for the next step and the analysis agent's note.
 *
 * The page reads `world.json` and `job.json` on every request. While a step is running the small
 * client watcher re-requests the page, so the stage line moves and the new step appears without
 * anyone reloading. Nothing here is computed from results; "best" is not decided on this page.
 */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { isWorldId, loadJob, loadLatestAgent, loadWorld } from "@/lib/artifacts/lab";
import type { LabStep } from "@/lib/artifacts/lab-types";
import { LAB_ARMS, LAB_STRATEGIES, jobActive, pendingDecision, restoreConditions, type RestoredConditions } from "@/lib/format/lab";
import { agentKeyPresent, autoBrief, labEnabled } from "@/lib/lab/run";
import { fmtId, fmtInt, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { AutoProgress, BudgetScenarios, DecisionChecks, DecisionHero, DecisionLogLine, StrategyBoard, TargetList } from "@/components/lab/auto";
import { AgentButton, AutoBrief, ExploreButton, JobWatcher, StepForm, type StepDefaults } from "@/components/lab/controls";
import { AgentNote, JobBanner, LabHeader, Prediction, StepCard, Timeline } from "@/components/lab/views";
import { Fact, Section } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "실험실 · 세계" };

type Query = { [key: string]: string | string[] | undefined };
const one = (value: string | string[] | undefined): string | null => (typeof value === "string" && value.length > 0 ? value : null);
const digits = (text: string | null): number | null => (text !== null && /^\d{1,12}$/.test(text) ? parseInt(text, 10) : null);

/**
 * "이걸로 진행" names the comparison step it came from (`from=<step index>`). The conditions are read back from
 * that step's record — not carried in the address — so the next step runs with what the comparison actually used.
 */
function restoredFrom(query: Query, steps: LabStep[], worldNow: unknown): RestoredConditions | null {
  const index = digits(one(query.from));
  return index === null ? null : restoreConditions(steps.find((s) => s.index === index), worldNow);
}

/** Form defaults from the address — set by the agent's proposal link. Unknown values are dropped. */
function defaultsFrom(query: Query): StepDefaults {
  const known = (list: readonly string[], text: string | null) => (text === null ? [] : text.split(",").filter((x) => list.includes(x)));
  const strategies = known(LAB_STRATEGIES, one(query.strategies));
  const arms = known(LAB_ARMS, one(query.arms));
  const strategy = known(LAB_STRATEGIES, one(query.strategy))[0];
  const rule = (one(query.rule) ?? "").split(",");
  const [lo, hi, orders] = [digits(rule[0] ?? null), digits(rule[1] ?? null), digits(rule[2] ?? null)];
  const action = LAB_ARMS.find((a) => a === rule[3]);
  const days = digits(one(query.days));
  return {
    mode: one(query.do) === "advance" ? "advance" : one(query.do) === "schedule" ? "schedule" : "compare",
    strategies: strategies.length >= 2 ? strategies : ["S0", "S1", "S5"],
    strategy: strategy === undefined || strategy === "S0" ? null : strategy,
    days: days === null ? 42 : days,
    budgetKrw: digits(one(query.budget)),
    arms: arms.length > 0 ? arms : [...LAB_ARMS],
    churnModel: one(query.churn) === "lstm" ? "lstm" : "hist_gb",
    rule: lo !== null && hi !== null && orders !== null && action !== undefined ? { lo, hi, orders, action } : { lo: 28, hi: 90, orders: 2, action: "T3" },
  };
}

export default async function WorldPage({ params, searchParams }: { params: Promise<{ world: string }>; searchParams: Promise<Query> }) {
  const { world: worldId } = await params;
  const query = await searchParams;
  if (!isWorldId(worldId)) notFound();
  const [loaded, jobLoad, agentLoad] = await Promise.all([loadWorld(worldId), loadJob(worldId), loadLatestAgent(worldId)]);
  if (loaded.kind === "missing") {
    // 세계 기록은 아직 없는데 접수 기록은 있다 — 만들기를 접수했고 엔진이 뜨는 중이거나, 뜨다가 실패 · 거절된 것이다.
    // 「없는 세계」로 돌려보내지 않고 그 기록을 보인다(PR #380 리뷰 P2).
    if (jobLoad.kind !== "ok") notFound();
    const pending = jobLoad.record;
    const autoStart = jobActive(pending) && pending.command === "auto";
    return (
      <div className="flex flex-col gap-lg">
        <JobWatcher running={jobActive(pending)} />
        <LabHeader
          title={autoStart ? "새 세계를 만드는 중" : worldId}
          description={jobActive(pending) ? "세계를 만드는 요청을 접수했습니다. 기록이 생기면 이 화면이 스스로 바뀝니다." : "이 세계는 만들어지지 않았습니다. 아래에 사유가 있습니다."}
        >
          <Link href="/lab" className="obs-transition inline-flex h-control-md shrink-0 items-center rounded-md border border-primary bg-surface px-base text-label-md text-primary hover:bg-surface-selected">
            실험실 처음으로
          </Link>
        </LabHeader>
        {autoStart ? <AutoProgress job={pending} /> : <JobBanner job={pending} />}
      </div>
    );
  }
  if (loaded.kind === "unreadable") {
    return (
      <div className="flex flex-col gap-lg">
        <LabHeader title="세계" description="이 세계의 기록을 읽을 수 없습니다." />
        <section className="rounded-lg border border-border bg-surface p-base"><StateChip state="violation" label="읽을 수 없음 · 형식 위반" /> {loaded.message}</section>
      </div>
    );
  }
  const world = loaded.record;
  const job = jobLoad.kind === "ok" ? jobLoad.record : null;
  const agent = agentLoad.kind === "ok" ? agentLoad.record : null;
  const running = jobActive(job) || world.status === "running";
  const ready = world.status === "ready" && !running;
  const enabled = labEnabled();
  const steps = world.steps ?? [];
  const restored = restoredFrom(query, steps, world.timeline?.now);
  const base = defaultsFrom(query);
  // 비교 단계에서 넘어왔으면 그 단계가 기록한 조건이 주소의 값보다 먼저다.
  const defaults: StepDefaults =
    restored === null
      ? base
      : {
          ...base,
          mode: "advance",
          days: restored.days === null ? base.days : restored.days,
          budgetKrw: restored.budgetKrw,
          arms: restored.arms,
          churnModel: restored.churnModel,
          rule: restored.rule === null ? base.rule : restored.rule,
        };
  const formKey = JSON.stringify([defaults, restored?.stepIndex ?? null, steps.length]);
  // 결정을 기다리는 자동 실험 — 세계의 지금 시각에서 돌린 가장 최근 것. 그 뒤로 세계가 진행됐으면 없다.
  const pending = running ? null : pendingDecision(steps, world.timeline?.now);
  const autoRunning = jobActive(job) && job?.progress?.kind === "auto";
  const explores = steps.filter((s) => s.kind === "explore");
  const manualOpen = one(query.do) !== null || one(query.from) !== null || one(query.strategies) !== null;
  // 브리핑 — 지금 단계 수를 읽고 쓴 것이 최신이다. 키가 있으면 결정이 나올 때 누르지 않아도 한 번 요청한다.
  const briefCurrent = agent !== null && agent.based_on_steps === steps.length;
  const briefAuto = pending !== null && !briefCurrent && ready && enabled && autoBrief();
  const keyless = enabled && !autoBrief() && !agentKeyPresent();
  const briefing = (
    <Section
      title="AI 브리핑 — 이 결정을 풀어 읽기"
      note="에이전트가 이 세계의 기록만 읽고, 왜 이 방법이 나왔는지 · 조심할 점 · 표준 묶음 밖에서 해 볼 실험을 적습니다. 판정은 엔진의 규칙이 냈고, 에이전트는 바꾸지 않습니다."
    >
      {briefAuto ? <AutoBrief key={steps.length} worldId={worldId} stepCount={steps.length} /> : null}
      {agent !== null && !briefCurrent ? (
        <p className="text-body-sm text-text-secondary">
          <StateChip state="planned" label="이전 단계 기준" /> 아래 브리핑은 단계 <Val text={fmtInt(agent.based_on_steps)} />개일 때 쓴 것입니다. 지금은 <Val text={fmtInt(steps.length)} />개입니다.
        </p>
      ) : null}
      {agent === null && (briefAuto || keyless) ? null : <AgentNote record={agent} worldId={worldId} />}
      {agent === null && keyless ? (
        <p className="text-body-sm text-text-secondary">
          <StateChip state="planned" label="키 없음" /> 이 서버에 API 키(<code className="font-mono">ANTHROPIC_API_KEY</code>)를 두면, 자동 실험이 끝날 때마다 브리핑이 누르지 않아도 여기 붙습니다.
        </p>
      ) : null}
      {enabled && !(agent === null && keyless) ? <AgentButton worldId={worldId} latestIndex={isNum(agent?.index) ? agent.index : null} disabled={!ready || steps.length < 2} /> : null}
    </Section>
  );

  return (
    <div className="flex flex-col gap-lg">
      <JobWatcher running={running} />
      <LabHeader
        title={typeof world.name === "string" && world.name.length > 0 ? world.name : worldId}
        description="자동 실험이 끝나면 맨 위에 「결정할 것」이 나옵니다. 한 번 누르면 고른 방법을 적용해 시간을 보내고, 다음 실험까지 이어서 돕니다."
      >
        <Link href="/lab" className="obs-transition inline-flex h-control-md shrink-0 items-center rounded-md border border-primary bg-surface px-base text-label-md text-primary hover:bg-surface-selected">
          실험실 처음으로
        </Link>
      </LabHeader>

      <section className="rounded-lg border border-border bg-surface px-base py-md">
        <dl className="grid grid-cols-2 gap-md md:grid-cols-[1fr_2fr_1fr_1fr_2fr]">
          <Fact label="가상 고객" strong><Val text={fmtInt(world.config?.num_customers)} />명</Fact>
          <Fact label="세계의 기간" strong>
            {world.status === "running" && typeof world.timeline?.now !== "string" ? (
              <span className="text-text-secondary">만드는 중</span>
            ) : (
              <><Txt text={fmtStamp(world.timeline?.start)} /> ~ <Txt text={fmtStamp(world.timeline?.now)} /></>
            )}
          </Fact>
          <Fact label="내린 결정" strong><Val text={fmtInt(steps.filter((s) => s.kind === "advance").length)} />번</Fact>
          <Fact label="seed"><Val text={fmtId(world.config?.seed)} /></Fact>
          <Fact label="예측 모델(학습한 실행)">
            {world.status === "running" && typeof world.models?.trained_run !== "string" ? <span className="text-text-secondary">불러오는 중</span> : <Txt text={world.models?.trained_run ?? null} />}
          </Fact>
        </dl>
      </section>

      {autoRunning && job !== null ? <AutoProgress job={job} /> : <JobBanner job={job} />}
      {world.status === "failed" ? (
        <section className="rounded-lg border border-(--obs-notrun-border) bg-surface px-base py-md" role="alert">
          <StateChip state="violation" label="세계를 만들지 못했습니다" /> <Txt text={world.error} />
        </section>
      ) : null}

      {pending !== null ? (
        <>
          <DecisionHero step={pending} worldId={worldId} canAct={ready && enabled} />
          <DecisionChecks step={pending} />
          {briefing}
          <StrategyBoard step={pending} worldId={worldId} canAct={ready && enabled} />
          <BudgetScenarios step={pending} />
          <TargetList step={pending} />
          <Section title="예측은 어땠나" note="이 결정에 쓴 예측입니다. 세계를 가르기 전에 AI 가 본 것이고, 「예측이 실제와 맞았나」 확인의 재료입니다.">
            <Prediction step={pending} />
          </Section>
        </>
      ) : running || world.status !== "ready" ? null : (
        <section className="flex flex-col gap-md rounded-lg border border-primary bg-surface p-lg">
          <div>
            <h2 className="text-headline-sm text-text">지금 시점의 자동 실험이 없습니다</h2>
            <p className="mt-xs text-body-md text-text-secondary">
              세계의 시각은 <Txt text={fmtStamp(world.timeline?.now)} /> 입니다. 이 시점에서 일곱 가지 방법을 한꺼번에 실험하면 무엇을 고를지 정리해 드립니다.
            </p>
          </div>
          {enabled ? <ExploreButton worldId={worldId} disabled={!ready} /> : <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다" />}
        </section>
      )}

      {explores.length === 0 ? null : (
        <Section title="지금까지의 결정" note="자동 실험마다 엔진이 고른 것과, 그 뒤 실제로 진행한 것입니다. 최근 것이 위입니다.">
          <ul className="flex flex-col">
            {[...explores].reverse().map((step) => (
              <DecisionLogLine key={step.index} step={step} applied={steps.find((s) => s.kind === "advance" && s.at === step.at && s.index > step.index) ?? null} />
            ))}
          </ul>
        </Section>
      )}

      {pending === null && !running && steps.length >= 2 ? briefing : null}

      <details id="next" className="scroll-mt-lg rounded-lg border border-border bg-surface p-lg" open={manualOpen}>
        <summary className="cursor-pointer text-headline-sm text-text">직접 실험 — 전략 · 예산 · 처치 · 규칙 · 모델을 손으로 정하기</summary>
        <p className="mt-sm text-body-sm text-text-secondary">
          표준 묶음에 없는 조건을 견주고 싶을 때 씁니다(예: 사용자 규칙, 3,000원 쿠폰만, 딥러닝 예측). 지금 세계의 시각은 <Txt text={fmtStamp(world.timeline?.now)} /> 입니다.
        </p>
        <div className="mt-md max-w-[34rem]">
          {enabled ? (
            <StepForm
              key={formKey}
              worldId={worldId}
              disabled={!ready}
              defaults={defaults}
              restored={restored === null ? null : { stepIndex: restored.stepIndex, lines: restored.lines, moved: restored.moved }}
            />
          ) : (
            <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다" />
          )}
        </div>
      </details>

      <details className="rounded-lg border border-border bg-surface p-lg">
        <summary className="cursor-pointer text-headline-sm text-text">모든 단계 기록 — 타임라인과 단계별 상세</summary>
        <div className="mt-md flex flex-col gap-lg">
          {steps.length === 0 ? null : <Timeline world={world} />}
          {/* Newest first — the step that was just run is the one being read. The timeline above keeps time order. */}
          {[...steps].reverse().map((step) => (
            <StepCard key={step.index} step={step} worldId={worldId} canAct={ready && enabled} />
          ))}
        </div>
      </details>
    </div>
  );
}
