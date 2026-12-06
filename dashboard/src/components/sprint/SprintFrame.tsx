/**
 * Shared chrome of the sprint-v0 result screens: title, source badge, run identity and
 * the seal chip (`sealNotice` — "no seal verdict in this record" when `sealed` is not true),
 * plus the gate shown when a file cannot be drawn.
 *
 * ★ The source badge is decided by how the loader was configured, not by anything in
 *   the file — a mock file that forgot to say so is still badged.
 */
import Link from "next/link";

import type { SprintLoad, SprintSource } from "@/lib/artifacts/sprint";
import type { SprintFileName, SprintHeader as Header } from "@/lib/artifacts/sprint-types";
import { fmtStamp } from "@/lib/format/sprint";
import { sealNotice } from "@/lib/format/sprint-seal";
import { MockBadge, StateChip } from "@/components/StateChip";
import { Txt } from "@/components/sprint/Value";

export function SprintHeader({
  title,
  description,
  source,
  header,
}: {
  title: string;
  description: string;
  source: SprintSource;
  header: Header | null;
}) {
  const seal = header === null ? null : sealNotice(header.sealed, source).chip;
  return (
    <header className="flex flex-col gap-md">
      <div className="flex flex-wrap items-end justify-between gap-md">
        <div className="min-w-0">
          <p className="text-label-md text-text-secondary">스프린트 결과</p>
          <h1 className="mt-xs text-headline-lg text-text">{title}</h1>
        </div>
        <Link
          href="?"
          prefetch={false}
          className="obs-transition inline-flex h-control-md shrink-0 items-center rounded-md border border-primary bg-surface px-base text-label-md text-primary hover:bg-surface-selected"
        >
          새로고침
        </Link>
      </div>
      <p className="max-w-[80ch] text-body-md text-text-secondary">{description}</p>
      {/* Run identity as label/value pairs. One mono line of ids read as noise; nothing was removed. */}
      <div className="flex flex-wrap items-center gap-x-lg gap-y-sm rounded-lg border border-border bg-surface px-base py-md">
        {source === "mock" ? <MockBadge /> : null}
        {header === null || seal === null ? null : <StateChip state={seal.state} label={seal.label} />}
        <dl className="flex flex-wrap gap-x-lg gap-y-sm">
          {source === "mock" ? null : (
            <div className="min-w-0">
              <dt className="text-caption text-text-secondary">출처</dt>
              <dd className="font-mono text-body-sm text-text">results/sprint-v0/latest/</dd>
            </div>
          )}
          {header === null || seal === null ? null : (
            <>
              <div className="min-w-0">
                <dt className="text-caption text-text-secondary">스프린트</dt>
                <dd className="font-mono text-body-sm text-text">{header.sprint}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-caption text-text-secondary">run_id</dt>
                <dd className="font-mono text-body-sm break-all text-text">{header.run_id}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-caption text-text-secondary">생성</dt>
                <dd className="text-body-sm text-text">
                  <Txt text={fmtStamp(header.generated_at)} />
                </dd>
              </div>
            </>
          )}
        </dl>
      </div>
    </header>
  );
}

/** The one rendering of "this file cannot be drawn", with its reason always visible. */
export function SprintGate({ result }: { result: Exclude<SprintLoad<SprintFileName>, { kind: "ok" }> }) {
  return (
    <section className="rounded-lg border border-border bg-surface px-base py-md" aria-live="polite">
      {result.kind === "missing" ? (
        <>
          <StateChip state="not_run" label="미생성 · 파일이 아직 없습니다" />
          <p className="mt-sm text-body-sm text-text">
            <code className="font-mono">{result.path}</code> 가 없습니다. 값을 0 으로 채우지 않고 이 화면을 비워 둡니다.
          </p>
          <p className="mt-xs text-caption text-text-secondary">
            스프린트 파이프라인이 이 파일을 쓰면 새로고침으로 표시됩니다. 목업으로 화면만 확인하려면{" "}
            <code className="font-mono">npm run dev:sprint-mock</code> 으로 실행하십시오 (목업 배지가 붙습니다).
          </p>
        </>
      ) : result.kind === "run-id-mismatch" ? (
        <>
          <StateChip state="violation" label="run_id 불일치 · 두 실행의 값을 섞지 않습니다" />
          <p className="mt-sm text-body-sm text-text">
            <code className="font-mono">{result.path}</code> 의 run_id{" "}
            <code className="font-mono">{result.found}</code> 가 run_meta.json 의{" "}
            <code className="font-mono">{result.expected}</code> 와 다릅니다. 게시가 진행 중이거나 파일이 섞였습니다.
          </p>
        </>
      ) : (
        <>
          <StateChip state="violation" label="읽을 수 없음 · 형식 위반" />
          <p className="mt-sm text-body-sm text-text">
            <code className="font-mono">{result.path}</code> — {result.message}
          </p>
        </>
      )}
    </section>
  );
}

export function Section({
  title,
  note,
  children,
}: {
  title: string;
  note?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-md rounded-lg border border-border bg-surface p-base lg:p-lg">
      <div>
        <h2 className="text-headline-sm text-text">{title}</h2>
        {note === undefined ? null : <p className="mt-xs max-w-[88ch] text-body-sm text-text-secondary">{note}</p>}
      </div>
      {children}
    </section>
  );
}

/**
 * One labelled value in a `<dl>` — the label above, the value below at reading size.
 * `strong` is for the two or three figures a section is about; the rest stay body size so a
 * run id or a model name does not shout as loudly as a number.
 */
export function Fact({ label, strong = false, children }: { label: string; strong?: boolean; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-xs">
      <dt className="text-label-md text-text-secondary">{label}</dt>
      <dd className={`${strong ? "text-headline-sm" : "text-body-md"} text-text`}>{children}</dd>
    </div>
  );
}

/** Horizontal scroll for wide tables, never hidden columns (dashboard/AGENTS.md §8). */
export function TableWrap({ children, label }: { children: React.ReactNode; label: string }) {
  return (
    <div className="overflow-x-auto rounded-md border border-border" role="region" aria-label={label} tabIndex={0}>
      <table className="obs-table w-full min-w-max border-collapse text-body-sm">{children}</table>
    </div>
  );
}

export const TH = "px-md py-sm text-left align-bottom text-label-md text-text-secondary";
export const THR = "px-md py-sm text-right align-bottom text-label-md text-text-secondary";
export const TD = "border-t border-border px-md py-md text-left align-top text-text";
export const TDR = "border-t border-border px-md py-md text-right align-top";
