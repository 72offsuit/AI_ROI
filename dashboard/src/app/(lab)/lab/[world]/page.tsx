/**
 * One world: its timeline, every step in order with the prediction and the result it produced,
 * and — fixed beside them — the controls for the next step and the analysis agent's note. The agent can also
 * be asked at any moment: the 「AI에게 묻기」 panel is on this screen in every state (`components/lab/chat.tsx`).
 *
 * The page reads `world.json` and `job.json` on every request. While a step is running the small
 * client watcher re-requests the page, so the stage line moves and the new step appears without
 * anyone reloading. Nothing here is computed from results; "best" is not decided on this page.
 */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { isWorldId, loadAgents, loadHold, loadJob, loadWorld } from "@/lib/artifacts/lab";
import type { LabStep } from "@/lib/artifacts/lab-types";
import { LAB_ARMS, LAB_STRATEGIES, autoEstimate, jobActive, pendingDecision, restoreConditions, standingHold, type RestoredConditions } from "@/lib/format/lab";
import { agentThread, nextQuestions } from "@/lib/format/lab-agent";
import { loopStage } from "@/lib/format/lab-timeline";
import { agentKeyPresent, autoBrief, labEnabled } from "@/lib/lab/run";
import { fmtId, fmtInt, fmtStamp } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { AutoProgress, BudgetScenarios, DecisionHero, DecisionLogLine, LedgerStrip, TargetList } from "@/components/lab/auto";
import { AgentNote } from "@/components/lab/agent";
import { AskBox, AskChips, ChatDock, RebriefButton } from "@/components/lab/chat";
import { AutoBrief, ExploreButton, JobWatcher, StepForm, type StepDefaults } from "@/components/lab/controls";
import { CustomerWorlds, WorldTimeline } from "@/components/lab/timeline";
import { JobBanner, LabHeader, LabNotice, StepCard, Timeline } from "@/components/lab/views";
import { Fact, Section } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";
import { HoldNotice } from "@/components/lab/hold";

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
  const [loaded, jobLoad, agentRecords, holdLoad] = await Promise.all([loadWorld(worldId), loadJob(worldId), loadAgents(worldId), loadHold(worldId)]);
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
  // 에이전트의 기록 — 질문 없이 쓴 최신 것이 브리핑이고, 질문에 답한 것들이 대화다. 질문이 브리핑을 밀어내지 않는다.
  const thread = agentThread(agentRecords);
  const agent = thread.brief;
  const running = jobActive(job) || world.status === "running";
  // 보류 — 지난 명령의 적용이 저장됐는지 확인되지 않아 엔진이 남긴 기록. 읽지 못하는 보류 기록도 보류다(풀렸다고 볼 근거가 없다).
  const holdFile = holdLoad.kind === "ok" ? holdLoad.record : holdLoad.kind === "unreadable" ? { status: "held", unreadable: holdLoad.message } : null;
  // 보류 기록이 없어도 지난 명령의 진행 기록이 「적용 불명」이면 보류다 — 같은 결정을 바로 누를 수 없게 한다(#381 4차 리뷰 P2).
  // 돌고 있는 명령이 본선을 바꾸기 전에 남긴 자기 기록은 아직 보류가 아니다(그 명령이 도는 동안 버튼은 어차피 잠긴다).
  const hold = standingHold(holdFile, job);
  // 보류 중에는 결정 · 진행 · 실험 버튼을 모두 잠근다 — 푸는 것은 엔진의 본선 확인뿐이다.
  const ready = world.status === "ready" && !running && hold === null;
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
  // 자동 실험 계열 명령(auto · explore · cycle)은 엔진이 단계 판을 쓰기 전(접수 직후)에도 같은 진행 화면으로 보인다.
  const autoRunning = jobActive(job) && (job?.progress?.kind === "auto" || job?.command === "auto" || job?.command === "explore" || job?.command === "cycle");
  const explores = steps.filter((s) => s.kind === "explore");
  const manualOpen = one(query.do) !== null || one(query.from) !== null || one(query.strategies) !== null;
  // 브리핑 — 지금 단계 수를 읽고 쓴 것이 최신이다. 키가 있으면 결정이 나올 때 누르지 않아도 한 번 요청한다.
  const briefCurrent = agent !== null && agent.based_on_steps === steps.length;
  const briefAuto = pending !== null && !briefCurrent && ready && enabled && autoBrief();
  const keyless = enabled && !autoBrief() && !agentKeyPresent();
  // 물을 수 있는가 — 키가 이 서버에 있고 실험이 한 번은 돌았을 때. 기록은 엔진이 통째로 바꿔 쓰므로 단계가 도는 중에도 읽을 수 있다.
  const askable = enabled && agentKeyPresent();
  const canAsk = askable && steps.length >= 2;
  const questions = nextQuestions(thread, pending !== null);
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
      {agent === null && briefAuto ? null : <AgentNote record={agent} worldId={worldId} />}
      {askable ? (
        <div className="flex flex-col gap-sm border-t border-border pt-md">
          <p className="text-label-md text-text">이어서 물어보기</p>
          <AskChips questions={questions} disabled={!canAsk} />
          <AskBox disabled={!canAsk} />
          <RebriefButton worldId={worldId} latestIndex={thread.latestIndex} disabled={!ready || steps.length < 2} />
        </div>
      ) : null}
    </Section>
  );
  // 키가 없고 브리핑 기록도 없으면 이 절을 그리지 않는다 — 누를 수 없는 상자와 환경 변수 이름을 결정 화면에 두지 않는다.
  const briefShown = !(agent === null && keyless);
  // 타임라인 — 날짜별 구매와 결정 표시선. 반복하는 흐름의 어디에 있는지는 진행 기록과 결정 대기 여부에서 읽는다(계산이 아니다).
  const runningPhase = (job?.progress?.phases ?? []).find((phase) => phase.status === "running")?.key;
  const timeline = (
    <WorldTimeline steps={steps} ledger={world.ledger} worldNow={world.timeline?.now} stage={loopStage(job?.command, runningPhase, autoRunning, pending !== null)} />
  );
  // 이 규모가 보통 얼마나 걸리는지 — 시작 화면의 표(같은 값)에서 읽는다. 표에 없는 규모는 적지 않는다.
  const estimate = job?.command === "auto" ? autoEstimate(world.config?.num_customers) : null;
  return (
    <div className="flex flex-col gap-lg">
      <JobWatcher running={running} />
      <header className="flex flex-col gap-sm">
        <div className="flex flex-wrap items-center justify-between gap-md">
          <p className="min-w-0 text-body-md text-text-secondary">
            <Link href="/lab" className="text-primary underline">실험실</Link> ·{" "}
            <span className="text-label-md text-text">{typeof world.name === "string" && world.name.length > 0 ? world.name : worldId}</span>
            {world.status === "running" && typeof world.timeline?.now !== "string" ? null : (
              <> · <Txt text={fmtStamp(world.timeline?.start)} /> ~ <Txt text={fmtStamp(world.timeline?.now)} /></>
            )}
          </p>
          <Link href="/lab" className="obs-transition inline-flex h-control-sm shrink-0 items-center rounded-md border border-border-control bg-surface px-md text-body-sm text-text hover:bg-surface-muted">
            실험실 처음으로
          </Link>
        </div>
        <LabNotice />
      </header>

      <LedgerStrip ledger={world.ledger} />

      {autoRunning && job !== null ? <AutoProgress job={job} estimate={estimate} created={steps.find((s) => s.kind === "create") ?? null} /> : <JobBanner job={job} world={world} held={hold !== null} />}
      {world.status === "failed" ? (
        <section className="rounded-lg border border-(--obs-notrun-border) bg-surface px-base py-md" role="alert">
          <StateChip state="violation" label="세계를 만들지 못했습니다" /> <Txt text={world.error} />
        </section>
      ) : null}
      {hold !== null ? <HoldNotice hold={hold} worldId={worldId} enabled={enabled} busy={running} /> : null}

      {pending !== null ? (
        <>
          <DecisionHero step={pending} worldId={worldId} canAct={ready && enabled} />
          {timeline}
          {briefShown ? briefing : null}
          <BudgetScenarios step={pending} />
          <TargetList step={pending} />
          <CustomerWorlds step={pending} />
        </>
      ) : running || world.status !== "ready" ? null : (
        <section className="flex flex-col gap-md rounded-lg border border-primary bg-surface p-lg">
          <div>
            <h2 className="text-headline-sm text-text">지금 시점의 자동 실험이 없습니다</h2>
            <p className="mt-xs text-body-md text-text-secondary">
              이 가상 고객들의 지금은 <Txt text={fmtStamp(world.timeline?.now)} /> 입니다. 이 시점에서 일곱 가지 방법을 한꺼번에 실험하면 무엇을 고를지 정리해 드립니다.
            </p>
          </div>
          {enabled ? <ExploreButton worldId={worldId} disabled={!ready} /> : <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다" />}
        </section>
      )}

      {pending === null ? timeline : null}

      {explores.length === 0 ? null : (
        <Section title="지금까지의 결정" note="자동 실험마다 한 줄입니다. 최근 것이 위입니다.">
          <ul className="flex flex-col">
            {[...explores].reverse().map((step) => {
              // 결정에서 나온 진행 단계는 자기 출처(`decided.from_step`)를 적어 둔다 — 시각이 같다는 것만으로 잇지 않는다.
              const applied = steps.find((s) => s.kind === "advance" && s.decided?.from_step === step.index) ?? null;
              const entry = applied === null ? null : ((world.ledger?.entries ?? []).find((e) => e.advance_step === applied.index) ?? null);
              return <DecisionLogLine key={step.index} step={step} applied={applied} entry={entry} />;
            })}
          </ul>
        </Section>
      )}

      {pending === null && !running && steps.length >= 2 && briefShown ? briefing : null}

      {askable || thread.turns.length > 0 ? (
        <ChatDock
          worldId={worldId}
          turns={thread.turns}
          briefLine={agent !== null && agent.status === "ok" && typeof agent.headline === "string" && agent.headline.length > 0 ? agent.headline : null}
          suggestions={questions}
          canAsk={canAsk}
          blocked={askable ? "실험을 한 번 이상 돌린 뒤에 물을 수 있습니다." : "이 배치에서는 에이전트를 부를 수 없습니다 — 지난 대화만 볼 수 있습니다."}
          stepCount={steps.length}
        />
      ) : null}

      {running ? null : (
        <>
          <details id="next" className="scroll-mt-lg rounded-lg border border-border bg-surface px-lg py-md" open={manualOpen}>
            <summary className="cursor-pointer text-label-md text-text-secondary">직접 실험 — 표준 묶음에 없는 조건을 손으로 정하기</summary>
            <p className="mt-sm text-body-sm text-text-secondary">
              사용자 규칙, 쿠폰 종류 제한, 다른 예산 · 기간, 딥러닝 예측처럼 자동 실험이 돌리지 않는 조건을 견줄 때 씁니다. 지금은 <Txt text={fmtStamp(world.timeline?.now)} /> 입니다.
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

          <details className="rounded-lg border border-border bg-surface px-lg py-md">
            <summary className="cursor-pointer text-label-md text-text-secondary">모든 단계 기록 — 타임라인과 단계별 상세</summary>
            <div className="mt-md flex flex-col gap-lg">
              <dl className="grid grid-cols-2 gap-md md:grid-cols-4">
                <Fact label="세계 ID"><code className="font-mono text-body-sm">{worldId}</code></Fact>
                <Fact label="seed"><Val text={fmtId(world.config?.seed)} /></Fact>
                <Fact label="과거 기간(일)"><Val text={fmtInt(world.config?.warmup_days)} /></Fact>
                <Fact label="예측 모델(학습한 실행)"><Txt text={world.models?.trained_run ?? null} /></Fact>
              </dl>
              {steps.length === 0 ? null : <Timeline world={world} />}
              {/* Newest first — the step that was just run is the one being read. The timeline above keeps time order. */}
              {[...steps].reverse().map((step) => (
                <StepCard key={step.index} step={step} worldId={worldId} canAct={ready && enabled} />
              ))}
            </div>
          </details>
        </>
      )}
    </div>
  );
}
