/**
 * Renders the non-success outcomes of a load, so that seven pages do not each
 * reimplement five branches and drift apart on the wording.
 *
 * Each branch states a different fact, and collapsing any two of them would lose
 * information the reader needs:
 *   missing           — nothing has been published yet
 *   contract-mismatch — published against a contract this build cannot read (R-6)
 *   run-id-mismatch   — two files from two different runs (never mix them)
 *   violation         — the publisher broke its own contract
 *
 * ★ None of these render partial data. Drawing "whatever parsed" next to a warning is
 *   how a wrong number reaches a screenshot.
 */
import Link from "next/link";

import type { IndexLoadResult, LoadResult } from "@/lib/artifacts/read";
import { StateChip } from "./StateChip";

type AnyFailure = Exclude<LoadResult<unknown> | IndexLoadResult, { kind: "ok" }>;

export function ArtifactGate({ result }: { result: AnyFailure }) {
  switch (result.kind) {
    case "missing":
      return <EmptyState resultsDir={result.resultsDir} />;
    case "contract-mismatch":
      return (
        <Refusal
          title="계약 버전 불일치"
          lines={[
            `이 화면이 읽을 수 있는 계약은 ${result.expected} 입니다.`,
            `게시물이 선언한 계약은 ${result.found} 입니다.`,
            "필드 이름이 같아도 의미가 다를 수 있으므로 값을 렌더링하지 않습니다.",
          ]}
        />
      );
    case "run-id-mismatch":
      return (
        <Refusal
          title="게시가 진행 중이거나 불일치"
          lines={[
            `index.json 의 run_id 는 ${result.indexRunId} 입니다.`,
            `${result.artifactName} 의 run_id 는 ${result.artifactRunId} 입니다.`,
            "서로 다른 실행의 값을 섞어 표시하지 않습니다. 게시가 끝난 뒤 새로고침하십시오.",
          ]}
        />
      );
    case "violation":
      return <Refusal title="계약 위반 — 렌더링을 중단했습니다" lines={[result.message]} />;
  }
}

function Refusal({ title, lines }: { title: string; lines: string[] }) {
  return (
    <section className="rounded-lg border border-border bg-surface px-base py-lg">
      <StateChip state="violation" label={title} />
      <ul className="mt-sm flex flex-col gap-xs text-body-sm text-text">
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p className="mt-sm text-caption text-text-secondary">
        0 으로 채워진 값을 화면에 올리느니 화면이 비는 편이 낫습니다.
      </p>
    </section>
  );
}

/**
 * No artifacts at all.
 *
 * DB-013 requires telling the reader how to produce results; AGENTS.md forbids
 * writing commands that do not exist. The publish entry point now exists
 * (`python3 -m src.measurement.publish`, README "실행"), so the guidance names it.
 *
 * This state is about the measurement-layer screens only. A run started with
 * `docker compose up` writes sprint results and no measurement publish, so the reader
 * lands here first and needs to be told where the results they just produced are.
 */
function EmptyState({ resultsDir }: { resultsDir: string }) {
  return (
    <section className="rounded-lg border border-border bg-surface px-base py-lg">
      <StateChip state="unconnected" label="게시물이 없습니다" />
      <p className="mt-sm text-body-sm text-text">
        측정 계층이 아직 산출물을 게시하지 않았습니다. 게시가 필요합니다.
      </p>
      <p className="mt-xs text-body-sm text-text">
        게시 명령: <code>python3 -m src.measurement.publish</code> (저장소 루트에서 실행 — README 「실행」).
      </p>
      <p className="mt-xs text-body-sm text-text">
        예측 · 전략 비교 같은 스프린트 실행 결과는 이 게시물과 별개입니다 —{" "}
        <Link href="/sprint" className="text-primary underline">
          스프린트 결과 화면
        </Link>
        에서 봅니다.
      </p>
      <p className="mt-sm text-caption text-text-secondary">
        읽는 위치: <code>{resultsDir}</code> · 환경변수 <code>AIROI_RESULTS_DIR</code> 로 바꿉니다.
      </p>
    </section>
  );
}
