/**
 * Global navigation — two groups, both real links: the observability screens (measurement
 * layer) and the sprint result screens (pipeline results).
 *
 * ★ There is no disabled "results" group any more (2026-12-06). It listed the screens first
 *   planned as a separate view group (DB-003~DB-010) as a planned absence (lead ruling J-2).
 *   The project ends with the 12/10 presentation, so "later cycle" no longer describes
 *   anything; and what those screens were for is shown by the sprint result screens —
 *   이탈 예측 · CLV (`/sprint/churn`), Uplift, 세그먼트, 최적화 (`/sprint/strategy`),
 *   실험 (`/sprint/ab`), 대상 고객 (`/sprint/customers` · strategy). A greyed list next to
 *   working screens read as "unfinished", not as a design decision.
 */
import Image from "next/image";
import Link from "next/link";

import { SPRINT_ROUTES } from "@/components/sprint/routes";
import { SPRINT_GROUP_CAPTION } from "@/lib/format/sprint-seal";

/** C1 — the observability group. Routes are owned by index.json `views`/`static_views`. */
const OBSERVABILITY = [
  { href: "/", label: "개요" },
  { href: "/ingestion", label: "수집 현황" },
  { href: "/rejections", label: "계약 위반" },
  { href: "/coverage", label: "필드 충족률" },
  { href: "/kpi", label: "KPI" },
  { href: "/quality", label: "데이터 품질" },
  { href: "/freeze", label: "봉인 상태" },
  { href: "/triggers", label: "모니터링 트리거" },
];

export function Sidebar() {
  return (
    <nav
      aria-label="화면 이동"
      className="w-(--container-dashboard-sidebar) shrink-0 border-r border-border bg-surface px-base py-lg"
    >
      {/* Service logo slot. Swap public/brand/service-logo.svg for the Figma export —
          no code change needed. `unoptimized` because next/image refuses SVG otherwise. */}
      <Link href="/" className="mb-lg block" aria-label="서비스 홈">
        <Image
          src="/brand/service-logo.svg"
          alt="서비스 로고"
          width={32}
          height={32}
          unoptimized
          priority
          className="h-8 w-auto"
        />
      </Link>

      <p className="text-label-md text-text">관측 화면군</p>
      <p className="mt-xs text-caption text-text-muted">측정 계층 게시물</p>
      <ul className="mt-md flex flex-col gap-xs">
        {OBSERVABILITY.map((item) => (
          <li key={item.href}>
            <Link
              href={item.href}
              className="obs-transition block rounded-md px-sm py-sm text-body-sm text-text hover:bg-surface-selected"
            >
              {item.label}
            </Link>
          </li>
        ))}
      </ul>

      {/* Sprint result screens (issue 147). Read results/sprint-v0/latest/, or the
          mock fixtures when AIROI_SPRINT_SOURCE=mock — every screen then says so. */}
      <p className="mt-xl text-label-md text-text">스프린트 결과</p>
      <p className="mt-xs text-caption text-text-muted">{SPRINT_GROUP_CAPTION}</p>
      <ul className="mt-md flex flex-col gap-xs">
        {SPRINT_ROUTES.map((item) => (
          <li key={item.href}>
            <Link
              href={item.href}
              className="obs-transition block rounded-md px-sm py-sm text-body-sm text-text hover:bg-surface-selected"
            >
              {item.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
