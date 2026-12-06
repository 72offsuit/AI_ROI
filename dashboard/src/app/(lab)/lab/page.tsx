/**
 * Experiment lab — the start.
 *
 * The product's question is the deck's: "쿠폰, 누구에게 보내야 남을까요?" The answer starts with one button. The engine
 * makes the customers, lets them live through the past months, runs the seven ways of sending in parallel worlds and
 * writes what it would pick; the person decides. Designing an experiment by hand is still possible, one step down —
 * it is the exception, not the way in.
 *
 * Below the button: every world made so far, each with the decision it is waiting on or the last one it took.
 */
import type { Metadata } from "next";
import Link from "next/link";

import { listWorlds } from "@/lib/artifacts/lab";
import type { LabStep, LabWorld } from "@/lib/artifacts/lab-types";
import { pendingDecision, strategyTitle, verdictWords } from "@/lib/format/lab";
import { labEnabled } from "@/lib/lab/run";
import { fmtInt, fmtKrw, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { AutoStartForm, CreateWorldForm } from "@/components/lab/controls";
import { LabHeader } from "@/components/lab/views";
import { Section } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "실험실" };

const HOW = [
  { n: "1", title: "가상 고객을 만듭니다", body: "고른 인원의 고객이 장보기몰에서 12개월 생활한 기록이 생깁니다." },
  { n: "2", title: "일곱 가지 방법을 한꺼번에 실험합니다", body: "같은 고객 · 같은 시점에서 세계를 갈라, 보내는 방법마다 따로 42일을 돌립니다." },
  { n: "3", title: "무엇을 고를지 정리해 드립니다", body: "가장 많이 남긴 방법, 그 근거 네 가지, 보낼 고객 목록. 고르는 것은 사람입니다." },
] as const;

/** The most recent automatic experiment of a world, newest first — as recorded. */
function lastExplore(steps: LabStep[]): LabStep | null {
  for (let i = steps.length - 1; i >= 0; i -= 1) if (steps[i].kind === "explore") return steps[i];
  return null;
}

function WorldCard({ worldId, world }: { worldId: string; world: LabWorld }) {
  const steps = world.steps ?? [];
  const pending = pendingDecision(steps, world.timeline?.now);
  const last = pending ?? lastExplore(steps);
  const words = last === null ? null : verdictWords(last.decision);
  const pick = last?.decision?.pick ?? null;
  const row = (last?.strategies ?? []).find((r) => r.id === pick);
  const gain = row?.incremental_profit?.status === "ok" && isNum(row.incremental_profit.value) ? row.incremental_profit.value : null;
  return (
    <li className="flex flex-col gap-sm rounded-lg border border-border bg-surface p-base">
      <div className="flex flex-wrap items-start justify-between gap-sm">
        <div className="min-w-0">
          <Link href={`/lab/${worldId}`} className="text-headline-sm text-primary underline">
            {typeof world.name === "string" && world.name.length > 0 ? world.name : worldId}
          </Link>
          <p className="text-body-sm text-text-secondary">
            가상 고객 <Val text={fmtInt(world.config?.num_customers)} />명 · <Txt text={fmtStamp(world.timeline?.start)} /> ~ <Txt text={fmtStamp(world.timeline?.now)} />
          </p>
        </div>
        {world.status === "ready" ? (
          pending !== null ? <StateChip state="provisional" label="결정 대기" /> : <StateChip state="planned" label="대기 중인 결정 없음" />
        ) : world.status === "running" ? (
          <StateChip state="provisional" label="만드는 중" />
        ) : (
          <StateChip state="violation" label={`실패 · ${world.error ?? "사유 미표기"}`} />
        )}
      </div>
      {last === null || words === null ? (
        <p className="text-body-sm text-text-secondary">아직 자동 실험을 돌리지 않았습니다.</p>
      ) : (
        <p className="text-body-sm text-text">
          <span className="text-text-secondary"><Txt text={fmtStamp(last.at)} /> 시점 · </span>
          {pick === null ? "선택 없음" : strategyTitle(pick)} · 기존 규칙 대비 <Val text={fmtKrw(gain, true)} />
          <span className="block text-text-secondary">{words.title}</span>
        </p>
      )}
      {isNum(world.ledger?.n_decisions) && world.ledger.n_decisions > 0 ? (
        <p className="text-body-sm text-text">
          내린 결정 <Val text={fmtInt(world.ledger.n_decisions)} />번 · 기존 규칙보다 더 남긴 이익{" "}
          <Val text={fmtKrw(world.ledger.totals?.vs_rule?.status === "ok" && isNum(world.ledger.totals.vs_rule.value) ? world.ledger.totals.vs_rule.value : null, true)} />
        </p>
      ) : null}
      <Link href={`/lab/${worldId}`} className="text-label-md text-primary underline">
        {pending !== null ? "결정하러 가기" : "열어 보기"}
      </Link>
    </li>
  );
}

export default async function LabPage() {
  const worlds = await listWorlds();
  const enabled = labEnabled();
  return (
    <div className="flex flex-col gap-lg">
      <LabHeader title="쿠폰, 누구에게 보내야 남을까요?" description="버튼 한 번이면 가상 고객을 만들고, 보내는 방법 일곱 가지를 한꺼번에 실험해, 무엇을 고를지까지 정리합니다." />

      <section className="flex flex-col gap-lg rounded-lg border border-primary bg-surface p-lg">
        <ol className="grid grid-cols-1 gap-sm md:grid-cols-3" aria-label="자동 실험이 하는 일">
          {HOW.map((step) => (
            <li key={step.n} className="flex gap-md rounded-lg border border-border bg-surface-muted px-base py-md">
              <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary font-mono text-label-md text-on-primary">{step.n}</span>
              <span className="min-w-0">
                <span className="block text-label-md text-text">{step.title}</span>
                <span className="mt-xs block text-body-sm text-text-secondary">{step.body}</span>
              </span>
            </li>
          ))}
        </ol>
        {enabled ? <AutoStartForm disabled={false} /> : <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다 — 기록은 아래에서 볼 수 있습니다" />}
      </section>

      <Section title="만들어 둔 가상 고객" note="최근 것이 위입니다. 결정을 기다리는 것은 열어서 한 번 누르면 42일 뒤로 넘어갑니다.">
        {worlds.length === 0 ? (
          <p className="text-body-md text-text">아직 없습니다. 위의 버튼으로 처음 만듭니다.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-md lg:grid-cols-2">
            {worlds.map(({ worldId, load }) =>
              load.kind === "ok" ? (
                <WorldCard key={worldId} worldId={worldId} world={load.record} />
              ) : (
                <li key={worldId} className="rounded-lg border border-border bg-surface p-base">
                  <code className="font-mono">{worldId}</code> <StateChip state="violation" label="기록을 읽을 수 없습니다" /> {load.kind === "unreadable" ? load.message : ""}
                </li>
              ),
            )}
          </ul>
        )}
      </Section>

      <details className="rounded-lg border border-border bg-surface px-lg py-md">
        <summary className="cursor-pointer text-label-md text-text-secondary">직접 실험하기 — 고객만 만들고 조건을 손으로 정하기 · 두 실험 나란히 보기</summary>
        <p className="mt-sm text-body-sm text-text-secondary">방법 · 예산 · 쿠폰 종류 · 사용자 규칙 · 예측 모델을 직접 골라 실험하려면 고객만 만든 뒤, 그 화면의 「직접 실험」에서 조건을 정합니다.</p>
        <div className="mt-md">{enabled ? <CreateWorldForm disabled={false} /> : <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다" />}</div>
        <p className="mt-md text-body-sm text-text">
          <Link href="/lab/compare" className="text-primary underline">두 실험 나란히 보기</Link>
        </p>
      </details>
    </div>
  );
}
