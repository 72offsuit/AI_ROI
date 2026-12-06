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
import { LAB_ARMS, LAB_STRATEGIES, jobActive, restoreConditions, type RestoredConditions } from "@/lib/format/lab";
import { labEnabled } from "@/lib/lab/run";
import { fmtId, fmtInt, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { AgentButton, JobWatcher, StepForm, type StepDefaults } from "@/components/lab/controls";
import { AgentNote, JobBanner, LabFlow, LabHeader, StepCard, Timeline } from "@/components/lab/views";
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
    return (
      <div className="flex flex-col gap-lg">
        <JobWatcher running={jobActive(pending)} />
        <LabHeader title={worldId} description={jobActive(pending) ? "세계를 만드는 요청을 접수했습니다. 기록이 생기면 이 화면이 스스로 바뀝니다." : "이 세계는 만들어지지 않았습니다. 아래에 사유가 있습니다."}>
          <Link href="/lab" className="obs-transition inline-flex h-control-md shrink-0 items-center rounded-md border border-primary bg-surface px-base text-label-md text-primary hover:bg-surface-selected">
            실험 기록으로
          </Link>
        </LabHeader>
        <JobBanner job={pending} />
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
  const hasCompare = steps.some((s) => s.kind === "compare");

  return (
    <div className="flex flex-col gap-lg">
      <JobWatcher running={running} />
      <LabHeader title={typeof world.name === "string" && world.name.length > 0 ? world.name : worldId} description="이 세계에서 한 일이 단계로 쌓입니다. 오른쪽에서 다음 단계를 정해 실행하면 맨 위에 새 단계가 붙습니다.">
        <Link href="/lab" className="obs-transition inline-flex h-control-md shrink-0 items-center rounded-md border border-primary bg-surface px-base text-label-md text-primary hover:bg-surface-selected">
          실험 기록으로
        </Link>
      </LabHeader>
      <LabFlow current={steps.length <= 1 ? 1 : hasCompare && steps[steps.length - 1].kind === "compare" ? 3 : 4} />

      <section className="rounded-lg border border-border bg-surface px-base py-md">
        <dl className="grid grid-cols-2 gap-md md:grid-cols-5">
          <Fact label="가상 고객" strong><Val text={fmtInt(world.config?.num_customers)} />명</Fact>
          <Fact label="세계의 기간" strong><Txt text={fmtStamp(world.timeline?.start)} /> ~ <Txt text={fmtStamp(world.timeline?.now)} /></Fact>
          <Fact label="단계" strong><Val text={fmtInt(steps.length)} />개</Fact>
          <Fact label="seed"><Val text={fmtId(world.config?.seed)} /></Fact>
          <Fact label="예측 모델(학습한 실행)"><Txt text={world.models?.trained_run ?? null} /></Fact>
        </dl>
      </section>

      <JobBanner job={job} />
      {world.status === "failed" ? (
        <section className="rounded-lg border border-(--obs-notrun-border) bg-surface px-base py-md" role="alert">
          <StateChip state="violation" label="세계를 만들지 못했습니다" /> <Txt text={world.error} />
        </section>
      ) : null}

      {steps.length === 0 ? null : <Timeline world={world} />}

      <div className="grid grid-cols-1 items-start gap-lg xl:grid-cols-[minmax(0,1fr)_23rem]">
        <div className="flex min-w-0 flex-col gap-lg">
          {/* Newest first — the step that was just run is the one being read. The timeline above keeps time order. */}
          {[...steps].reverse().map((step) => (
            <StepCard key={step.index} step={step} worldId={worldId} canAct={ready && enabled} />
          ))}
        </div>
        <aside className="flex flex-col gap-lg xl:sticky xl:top-lg xl:max-h-[calc(100dvh-3rem)] xl:overflow-y-auto xl:overscroll-contain" id="next">
          <Section title="다음 단계" note={isNum(steps.length) && steps.length > 0 ? `지금 세계의 시각은 ${fmtStamp(world.timeline?.now) ?? "미표기"} 입니다.` : undefined}>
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
          </Section>
          <Section title="분석 에이전트" note="이 세계의 기록만 읽고 요약과 다음 실험을 제안합니다. 실행은 사람이 정합니다.">
            <AgentNote record={agent} worldId={worldId} />
            {enabled ? <AgentButton worldId={worldId} latestIndex={isNum(agent?.index) ? agent.index : null} disabled={!ready || steps.length < 2} /> : null}
          </Section>
        </aside>
      </div>
    </div>
  );
}
