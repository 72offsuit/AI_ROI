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
 *
 * ★ Fixed in place (2026-12-06): from 1024px up the nav is sticky at the viewport height and
 *   scrolls on its own when it is taller than the window, so the list of screens never leaves
 *   while the main column scrolls. The current screen is marked by `NavLink`. Below 1024px the
 *   nav is a block above the content and its rows wrap.
 */
import Image from "next/image";
import Link from "next/link";

import { NavLink } from "@/components/NavLink";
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

const GROUP_TITLE = "px-md text-label-md text-text";
const GROUP_CAPTION = "mt-xs px-md text-caption text-text-secondary";
const GROUP_LIST = "mt-sm flex flex-row flex-wrap gap-xs lg:flex-col lg:flex-nowrap";

export function Sidebar() {
  return (
    <nav
      aria-label="화면 이동"
      className="flex w-full shrink-0 flex-col gap-lg border-b border-border bg-surface px-sm py-base lg:sticky lg:top-0 lg:h-dvh lg:w-(--spacing-dashboard-sidebar) lg:self-start lg:overflow-y-auto lg:overscroll-contain lg:border-b-0 lg:border-r lg:py-lg"
    >
      {/* Service logo slot. Swap public/brand/service-logo.svg for the Figma export —
          no code change needed. `unoptimized` because next/image refuses SVG otherwise. */}
      <Link href="/" className="flex items-center gap-sm px-md" aria-label="서비스 홈">
        <Image
          src="/brand/service-logo.svg"
          alt="서비스 로고"
          width={32}
          height={32}
          unoptimized
          priority
          className="h-8 w-auto"
        />
        <span className="text-label-md text-text">AI 리텐션 ROI</span>
      </Link>

      {/* The lab comes first: it is where a run is made. The two groups below show what was made. */}
      <div role="group" aria-labelledby="nav-group-lab">
        <p id="nav-group-lab" className={GROUP_TITLE}>
          실험실
        </p>
        <p className={GROUP_CAPTION}>자동 실험 · 결정 · 기록</p>
        <ul className={GROUP_LIST}>
          <li>
            <NavLink href="/lab" label="자동 실험 · 결정" nested />
          </li>
        </ul>
      </div>

      {/* Sprint result screens (issue 147). Read results/sprint-v0/latest/, or the
          mock fixtures when AIROI_SPRINT_SOURCE=mock — every screen then says so. */}
      <div role="group" aria-labelledby="nav-group-sprint">
        <p id="nav-group-sprint" className={GROUP_TITLE}>
          스프린트 결과
        </p>
        <p className={GROUP_CAPTION}>{SPRINT_GROUP_CAPTION}</p>
        <ul className={GROUP_LIST}>
          {SPRINT_ROUTES.map((item) => (
            <li key={item.href}>
              <NavLink href={item.href} label={item.label} />
            </li>
          ))}
        </ul>
      </div>

      <div role="group" aria-labelledby="nav-group-observability">
        <p id="nav-group-observability" className={GROUP_TITLE}>
          관측 화면군
        </p>
        <p className={GROUP_CAPTION}>측정 계층 게시물</p>
        <ul className={GROUP_LIST}>
          {OBSERVABILITY.map((item) => (
            <li key={item.href}>
              <NavLink href={item.href} label={item.label} />
            </li>
          ))}
        </ul>
      </div>
    </nav>
  );
}
