/**
 * The hold notice: shown above the decision card whenever the engine left `hold.json` on this world (#381 re-review).
 *
 * A command stopped after it had started changing the main line and before the world record was saved, so nobody can
 * say whether its application is in the main line. Until the engine's own check finds the main line equal to the
 * record, the buttons that would change the main line are locked (the page turns `ready` off) and this notice says
 * why — always visible, never folded (AGENTS.md DG-14). The screen judges nothing: it prints the hold record and
 * offers the one request that lets the engine look again.
 */
import Link from "next/link";

import type { LabHold } from "@/lib/artifacts/lab-types";
import { holdNotice } from "@/lib/format/lab";
import { StateChip } from "@/components/StateChip";
import { CheckButton } from "@/components/lab/controls";

export function HoldNotice({ hold, worldId, enabled, busy }: { hold: LabHold; worldId: string; enabled: boolean; busy: boolean }) {
  const words = holdNotice(hold);
  if (words === null) return null;
  return (
    <section className="flex flex-col gap-sm rounded-lg border border-(--obs-notrun-border) bg-surface px-base py-md" role="alert" aria-label="진행 보류">
      <StateChip state={words.unusable ? "violation" : "not_run"} label={words.title} />
      <ul className="flex flex-col gap-xs text-body-sm text-text">
        {words.lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-md">
        {enabled ? <CheckButton worldId={worldId} disabled={busy} /> : <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다" />}
        {words.unusable ? (
          <Link href="/lab" className="obs-transition inline-flex h-control-md items-center rounded-md border border-border-control bg-surface px-base text-body-md text-text hover:bg-surface-muted">
            새 가상 고객으로 시작하기
          </Link>
        ) : null}
      </div>
    </section>
  );
}
