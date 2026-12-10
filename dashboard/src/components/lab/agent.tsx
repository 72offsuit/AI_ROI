/**
 * How one record of the analysis agent is drawn — the briefing on the decision screen and each answer in the
 * conversation panel use the same parts, so the two never say the same thing in two shapes.
 *
 * Reading order (lead's rule: the conclusion first): one-line conclusion → the answer → the figures it rests on
 * and what to be careful about, side by side → the proposed next experiment as labelled facts with one button.
 * Everything is on the page at once: cautions are never folded or put behind a hover (DG-11 · DG-14).
 *
 * The words are the agent's. This file only lays them out — a figure the agent wrote is printed heavier where
 * it stands in its sentence (`emphasize`), and nothing is added, summed or re-ranked (DG-3).
 */
import Link from "next/link";

import type { LabAgentRecord } from "@/lib/artifacts/lab-types";
import { emphasize, proposalFacts, proposalQuery } from "@/lib/format/lab-agent";
import { fmtInt, fmtStamp } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { Txt, Val } from "@/components/sprint/Value";

/** A sentence of the agent's with its figures printed heavier. The characters are unchanged. */
export function Figures({ text }: { text: string | null | undefined }) {
  const pieces = emphasize(text);
  if (pieces.length === 0) return <Txt text={text} />;
  return (
    <>
      {pieces.map((piece, i) => (piece.strong ? <strong key={i} className="font-semibold text-text">{piece.text}</strong> : <span key={i}>{piece.text}</span>))}
    </>
  );
}

function Proposal({ record, worldId, dense }: { record: LabAgentRecord; worldId: string; dense: boolean }) {
  const p = record.proposal;
  const query = proposalQuery(p);
  if (p === null || p === undefined || query === null) {
    // 대화의 답에는 제안이 없는 것이 보통이다 — 버려진 제안(사유가 있다)만 적는다. 브리핑은 없다는 사실도 적는다.
    if (dense && (record.proposal_rejected_reason === null || record.proposal_rejected_reason === undefined)) return null;
    return (
      <p className="text-body-sm text-text">
        <StateChip state="not_run" label="제안 없음" /> <Txt text={record.proposal_rejected_reason ?? "제안을 내지 않았습니다"} />
      </p>
    );
  }
  return (
    <div className={`rounded-md border border-primary bg-surface-selected ${dense ? "p-sm" : "p-md"}`}>
      <p className="text-label-md text-primary">다음 실험 제안</p>
      <ul className="mt-sm flex flex-wrap gap-xs" aria-label="제안의 조건">
        {proposalFacts(p).map((fact, i) => (
          <li key={i} className="inline-flex items-baseline gap-xs rounded-md border border-border bg-surface px-sm py-xs text-body-sm">
            <span className="shrink-0 whitespace-nowrap text-text-secondary">{fact.label}</span>
            <span className="font-semibold text-text">{fact.value}</span>
          </li>
        ))}
      </ul>
      <p className="mt-sm text-body-sm text-text"><Figures text={p.rationale} /></p>
      <div className="mt-md flex flex-wrap items-center gap-x-md gap-y-xs">
        <Link
          href={`/lab/${worldId}?${query}#next`}
          prefetch={false}
          className="obs-transition inline-flex h-control-md items-center justify-center rounded-md bg-primary px-lg text-label-md text-on-primary hover:bg-primary-hover"
        >
          이 제안으로 다음 단계 채우기
        </Link>
        <span className="text-body-sm text-text-secondary">채우기만 합니다 — 실행은 사람이 버튼을 눌러야 됩니다.</span>
      </div>
    </div>
  );
}

function Points({ heading, items, dense, chip }: { heading: string; items: string[]; dense: boolean; chip?: boolean }) {
  if (items.length === 0) return null;
  return (
    <div className={dense ? "" : "rounded-md border border-border bg-surface-muted p-md"}>
      {chip === true ? <StateChip state="provisional" label={heading} /> : <p className="text-label-md text-text-secondary">{heading}</p>}
      <ol className={`flex flex-col ${dense ? "mt-xs gap-xs" : "mt-sm gap-sm"}`}>
        {items.map((item, i) => (
          <li key={i} className="flex gap-sm text-body-sm text-text">
            <span aria-hidden="true" className="mt-[0.15em] inline-flex h-[1.4em] min-w-[1.4em] shrink-0 items-center justify-center rounded-full border border-border bg-surface text-caption text-text-secondary">
              {fmtInt(i + 1)}
            </span>
            <span className="min-w-0"><Figures text={item} /></span>
          </li>
        ))}
      </ol>
    </div>
  );
}

/**
 * One record of the agent. `brief` is the decision screen's briefing (roomy, two columns from 1024px);
 * `turn` is an answer inside the conversation panel (the same parts, tighter, in one column).
 */
export function AgentAnswer({ record, worldId, variant }: { record: LabAgentRecord; worldId: string; variant: "brief" | "turn" }) {
  const dense = variant === "turn";
  if (record.status !== "ok") {
    return (
      <div className="flex flex-col gap-xs">
        <StateChip state="not_run" label={record.status === "failed" ? "분석 실패" : "분석 미실행"} />
        <p className="text-body-sm text-text"><Txt text={record.reason} /></p>
      </div>
    );
  }
  const headline = typeof record.headline === "string" && record.headline.length > 0 ? record.headline : null;
  const findings = record.findings ?? [];
  const cautions = record.cautions ?? [];
  return (
    <div className={`flex flex-col ${dense ? "gap-sm" : "gap-md"}`}>
      {headline === null ? null : <p className={dense ? "text-label-md text-text" : "text-headline-sm text-text"}><Figures text={headline} /></p>}
      <p className={`${dense ? "text-body-sm" : "max-w-[88ch] text-body-md"} text-text`}><Figures text={record.summary} /></p>
      {findings.length === 0 && cautions.length === 0 ? null : (
        <div className={dense ? "flex flex-col gap-sm" : "grid gap-md lg:grid-cols-2"}>
          <Points heading={dense ? "근거" : "관찰 — 기록에서 읽힌 것"} items={findings} dense={dense} />
          <Points heading={dense ? "주의" : "읽을 때 주의"} items={cautions} dense={dense} chip />
        </div>
      )}
      <Proposal record={record} worldId={worldId} dense={dense} />
      <p className="text-caption text-text-secondary">
        모델 <Txt text={record.model} /> · 단계 <Val text={fmtInt(record.based_on_steps)} />개 기준 · <Txt text={fmtStamp(record.created_at)} />
      </p>
    </div>
  );
}

/** The decision screen's briefing — the newest record written without a question. */
export function AgentNote({ record, worldId }: { record: LabAgentRecord | null; worldId: string }) {
  if (record === null) {
    return <p className="text-body-sm text-text-secondary">아직 브리핑이 없습니다. 단계를 한 번 이상 실행한 뒤 요청하면, 기록을 읽고 요약과 다음 실험을 제안합니다.</p>;
  }
  return <AgentAnswer record={record} worldId={worldId} variant="brief" />;
}
