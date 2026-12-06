"use client";

/**
 * One sidebar row. A client component only because "which screen am I on" is the address,
 * and the address is known to the browser — the sidebar itself stays a server component.
 *
 * ★ The current screen is marked three ways at once — `aria-current="page"`, weight, and the
 *   selected tint — so it is never colour alone (AGENTS.md §8).
 */
import Link from "next/link";
import { usePathname } from "next/navigation";

export function NavLink({ href, label }: { href: string; label: string }) {
  const current = usePathname() === href;
  return (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      className={`obs-transition flex min-h-(--spacing-control-sm) items-center rounded-md px-md py-xs text-body-sm ${
        current ? "bg-surface-selected font-semibold text-primary" : "text-text hover:bg-surface-muted"
      }`}
    >
      {label}
    </Link>
  );
}
