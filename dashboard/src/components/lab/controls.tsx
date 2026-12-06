"use client";

/**
 * The lab's controls — the only client components on these screens.
 *
 * Each form posts JSON to a route under /api/lab and then re-reads the page; nothing is computed in
 * the browser and no result is ever shown that did not come back from the engine's record. A
 * refusal from the engine (out-of-range value, reserved seed, a step already running) is shown as
 * the engine wrote it, next to the button — there is no toast to miss (AGENTS.md §7).
 */
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AUTO_SIZES, LAB_ARMS, LAB_STRATEGIES, armTitle, strategyTitle } from "@/lib/format/lab";

const FIELD = "h-control-md rounded-md border border-border-control bg-surface px-md text-body-md text-text";
const LABEL = "text-label-md text-text";
const HELP = "text-body-sm text-text-secondary";
const PRIMARY =
  "obs-transition inline-flex h-control-md items-center justify-center rounded-md bg-primary px-lg text-label-md text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:bg-disabled-background disabled:text-disabled-text";
const CHIP = "obs-transition inline-flex min-h-(--spacing-control-sm) cursor-pointer items-center gap-xs rounded-md border px-md text-body-sm";
const chip = (on: boolean) => `${CHIP} ${on ? "border-primary bg-surface-selected font-semibold text-primary" : "border-border-control bg-surface text-text hover:bg-surface-muted"}`;

/** Digits only → integer, anything else → null. `parseInt("12abc")` would quietly accept 12. */
function toInt(text: string): number | null {
  return /^\d{1,12}$/.test(text.trim()) ? parseInt(text.trim(), 10) : null;
}

async function post(url: string, body: unknown): Promise<{ ok: true; data: Record<string, unknown> } | { ok: false; message: string }> {
  try {
    const response = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) return { ok: false, message: typeof data.message === "string" ? data.message : `요청이 실패했습니다(${response.status})` };
    return { ok: true, data };
  } catch (error) {
    return { ok: false, message: `요청을 보내지 못했습니다 — ${(error as Error).message}` };
  }
}

function Refusal({ message }: { message: string | null }) {
  if (message === null) return null;
  return (
    <p role="alert" className="rounded-md border border-(--obs-notrun-border) bg-surface px-md py-sm text-body-sm text-(--obs-notrun-ink)">
      실행하지 않았습니다 — {message}
    </p>
  );
}

/** Re-reads the page while a step is running, so the stage line and the finished record appear by themselves. */
export function JobWatcher({ running }: { running: boolean }) {
  const router = useRouter();
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => router.refresh(), 1500);
    return () => clearInterval(timer);
  }, [running, router]);
  return null;
}

export function CreateWorldForm({ disabled }: { disabled: boolean }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [customers, setCustomers] = useState("2000");
  const [days, setDays] = useState("312");
  const [seed, setSeed] = useState("7");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const [n, d, s] = [toInt(customers), toInt(days), toInt(seed)];
    if (n === null || d === null || s === null) {
      setRefusal("고객 수 · 과거 기간 · seed 는 숫자로 적습니다");
      return;
    }
    setBusy(true);
    setRefusal(null);
    const result = await post("/api/lab/worlds", { name, customers: n, warmup_days: d, seed: s });
    if (!result.ok) {
      setBusy(false);
      setRefusal(result.message);
      return;
    }
    router.push(`/lab/${String(result.data.world_id)}`);
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-md">
      <div className="grid grid-cols-1 gap-md md:grid-cols-2 xl:grid-cols-4">
        <label className="flex flex-col gap-xs">
          <span className={LABEL}>이름</span>
          <input className={FIELD} value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 12월 2천 명" maxLength={60} />
          <span className={HELP}>비워 두면 ID 가 이름입니다</span>
        </label>
        <label className="flex flex-col gap-xs">
          <span className={LABEL}>고객 수(명)</span>
          <input className={FIELD} inputMode="numeric" value={customers} onChange={(e) => setCustomers(e.target.value)} />
          <span className="flex flex-wrap gap-xs">
            {["1000", "2000", "5000"].map((v) => (
              <button key={v} type="button" className={chip(customers === v)} onClick={() => setCustomers(v)}>
                {v === "1000" ? "1,000" : v === "2000" ? "2,000" : "5,000"}
              </button>
            ))}
          </span>
        </label>
        <label className="flex flex-col gap-xs">
          <span className={LABEL}>과거 기간(일)</span>
          <input className={FIELD} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
          <span className="flex flex-wrap gap-xs">
            {["180", "312", "365"].map((v) => (
              <button key={v} type="button" className={chip(days === v)} onClick={() => setDays(v)}>
                {v}일
              </button>
            ))}
          </span>
        </label>
        <label className="flex flex-col gap-xs">
          <span className={LABEL}>seed</span>
          <input className={FIELD} inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value)} />
          <span className={HELP}>같은 seed · 인원 · 기간이면 같은 세계가 다시 만들어집니다</span>
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-md">
        <button type="submit" className={PRIMARY} disabled={busy || disabled}>
          {busy ? "만드는 중…" : "세계 만들기"}
        </button>
        <span className={HELP}>2,000명 · 312일이면 30초쯤 걸립니다. 만든 뒤 예측과 전략 비교를 이어서 합니다.</span>
      </div>
      <Refusal message={refusal} />
    </form>
  );
}

/**
 * One-click start: the button is the screen. A size is already picked; the engine makes the customers, lets them
 * live through twelve months, runs the seven strategies in parallel worlds and writes what it would pick.
 * Name, seed and the length of the past are one small step down for whoever wants them — not in the way.
 */
export function AutoStartForm({ disabled }: { disabled: boolean }) {
  const router = useRouter();
  const [customers, setCustomers] = useState<number>(2000);
  const [name, setName] = useState("");
  const [days, setDays] = useState("365");
  const [seed, setSeed] = useState("7");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const size = AUTO_SIZES.find((item) => item.customers === customers);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const [d, s] = [toInt(days), toInt(seed)];
    if (d === null || s === null) return setRefusal("과거 기간 · seed 는 숫자로 적습니다");
    setBusy(true);
    setRefusal(null);
    // 이름을 비워 두면 ID 대신 읽을 수 있는 이름을 붙인다 — 고른 인원과 기간을 그대로 적은 것이다.
    const label = name.trim().length > 0 ? name.trim() : `가상 고객 ${size?.people ?? `${customers}명`} · ${d === 365 ? "12개월" : `${d}일`}`;
    const result = await post("/api/lab/worlds", { auto: true, name: label, customers, warmup_days: d, seed: s });
    if (!result.ok) {
      setBusy(false);
      return setRefusal(result.message);
    }
    router.push(`/lab/${String(result.data.world_id)}`);
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-md">
      {/* `max-w-xl` 은 이 토큰 체계에서 간격 값(xl)이라 쓰지 않는다 — 폭은 rem 으로 적는다 */}
      <button type="submit" className={`${PRIMARY} h-16 w-full max-w-[36rem] px-xl text-headline-sm`} disabled={busy || disabled}>
        {busy ? "시작하는 중…" : `자동 실험 시작 — ${size?.people ?? `${customers}명`} · ${size?.time ?? "시간 미측정"}`}
      </button>
      <fieldset className="flex flex-wrap items-center gap-sm">
        <legend className="sr-only">가상 고객 수</legend>
        <span className={LABEL}>고객 수</span>
        {AUTO_SIZES.map((item) => {
          const on = customers === item.customers;
          return (
            <label key={item.customers} className={chip(on)}>
              <input type="radio" name="size" className="sr-only" checked={on} onChange={() => setCustomers(item.customers)} />
              {item.people}
              {item.customers === 20000 ? <span className="ml-xs text-body-sm">과제 규모</span> : null}
            </label>
          );
        })}
        <span className={HELP}>{days === "365" ? "12개월의 생활 기록을 만듭니다(기본값)." : `과거 ${days}일의 생활 기록을 만듭니다(직접 정한 값).`}</span>
      </fieldset>
      <details className="text-body-sm text-text-secondary">
        <summary className="cursor-pointer">직접 정하기</summary>
        <div className="mt-sm grid max-w-[48rem] grid-cols-1 gap-md md:grid-cols-3">
          <label className="flex flex-col gap-xs">
            <span className={LABEL}>이름</span>
            <input className={FIELD} value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 12월 발표용" maxLength={60} />
          </label>
          <label className="flex flex-col gap-xs">
            <span className={LABEL}>과거 기간(일)</span>
            <input className={FIELD} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
          </label>
          <label className="flex flex-col gap-xs">
            <span className={LABEL}>seed</span>
            <input className={FIELD} inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value)} />
          </label>
        </div>
        <p className={`${HELP} mt-sm`}>seed 는 가상 고객을 만드는 난수의 시작값입니다. 같은 seed · 인원 · 기간이면 같은 고객들이 다시 만들어집니다.</p>
      </details>
      <Refusal message={refusal} />
    </form>
  );
}

/**
 * The decision: one press applies a strategy to the main line, lets the weeks pass and runs the next automatic
 * experiment. Nothing is decided here — the button sends the step number the decision rests on and the strategy id.
 */
export function DecideButton({
  worldId,
  from,
  strategy,
  label,
  tone = "primary",
  disabled,
}: {
  worldId: string;
  from: number;
  strategy: string | null;
  label: string;
  tone?: "primary" | "secondary" | "quiet";
  disabled: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setRefusal(null);
    const result = await post(`/api/lab/worlds/${worldId}/steps`, { command: "cycle", from, strategy });
    setBusy(false);
    if (!result.ok) return setRefusal(result.message);
    router.replace(`/lab/${worldId}`);
    router.refresh();
  }

  const look =
    tone === "primary"
      ? `${PRIMARY} h-control-lg px-xl text-body-md font-semibold`
      : tone === "secondary"
        ? "obs-transition inline-flex h-control-lg items-center justify-center rounded-md border border-primary bg-surface px-lg text-label-md text-primary hover:bg-surface-selected disabled:cursor-not-allowed disabled:border-border disabled:text-disabled-text"
        : "obs-transition inline-flex h-control-sm items-center justify-center rounded-md border border-border-control bg-surface px-md text-body-sm text-text hover:bg-surface-muted disabled:cursor-not-allowed disabled:text-disabled-text";
  return (
    <span className="inline-flex flex-col gap-xs">
      <button type="button" className={look} onClick={go} disabled={busy || disabled}>
        {busy ? "시작하는 중…" : label}
      </button>
      <Refusal message={refusal} />
    </span>
  );
}

/** Runs the standard portfolio at the present time without moving the world — for a world that has no pending decision. */
/**
 * Asks the engine to compare the world record with the main line's own run records (`check`). The engine decides:
 * equal → it lifts the hold; ahead or inconsistent → the hold stays and the refusal says why. Nothing is judged here.
 */
export function CheckButton({ worldId, disabled }: { worldId: string; disabled: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setRefusal(null);
    const result = await post(`/api/lab/worlds/${worldId}/steps`, { command: "check" });
    setBusy(false);
    if (!result.ok) return setRefusal(result.message);
    router.replace(`/lab/${worldId}`);
    router.refresh();
  }

  return (
    <span className="inline-flex flex-col gap-xs">
      <button type="button" className={`${PRIMARY} h-control-md px-base text-body-md font-semibold`} onClick={go} disabled={busy || disabled}>
        {busy ? "확인하는 중…" : "본선 상태 확인"}
      </button>
      <Refusal message={refusal} />
    </span>
  );
}

export function ExploreButton({ worldId, disabled, label = "지금 자동 실험 돌리기" }: { worldId: string; disabled: boolean; label?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setRefusal(null);
    const result = await post(`/api/lab/worlds/${worldId}/steps`, { command: "explore" });
    setBusy(false);
    if (!result.ok) return setRefusal(result.message);
    router.replace(`/lab/${worldId}`);
    router.refresh();
  }

  return (
    <span className="inline-flex flex-col gap-xs">
      <button type="button" className={`${PRIMARY} h-control-lg px-xl text-body-md font-semibold`} onClick={go} disabled={busy || disabled}>
        {busy ? "시작하는 중…" : label}
      </button>
      <Refusal message={refusal} />
    </span>
  );
}

/**
 * Asks the briefing agent once, without a click, for the automatic experiment that was just finished — then re-reads
 * the page until its record shows up. The page renders this only when the key is configured and no briefing exists
 * for the current step count; `sessionStorage` keeps a reload (or the dev double-mount) from asking twice.
 */
export function AutoBrief({ worldId, stepCount }: { worldId: string; stepCount: number }) {
  const router = useRouter();
  const [state, setState] = useState<"asking" | "waiting" | "stopped">("asking");
  const [refusal, setRefusal] = useState<string | null>(null);

  useEffect(() => {
    const mark = `airoi-brief:${worldId}:${stepCount}`;
    let alive = true;
    const run = async () => {
      let asked = false;
      try {
        asked = window.sessionStorage.getItem(mark) !== null;
        if (!asked) window.sessionStorage.setItem(mark, "1");
      } catch {
        asked = false;
      }
      if (!asked) {
        const result = await post(`/api/lab/worlds/${worldId}/agent`, {});
        if (!alive) return;
        if (!result.ok) {
          setRefusal(result.message);
          return setState("stopped");
        }
      }
      setState("waiting");
    };
    void run();
    const timer = setInterval(() => router.refresh(), 2500);
    const stop = setTimeout(() => {
      clearInterval(timer);
      if (alive) setState("stopped");
    }, 150000);
    return () => {
      alive = false;
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [worldId, stepCount, router]);

  if (state === "stopped") {
    return (
      <p className="text-body-sm text-text-secondary">
        브리핑이 아직 오지 않았습니다{refusal === null ? "" : ` — ${refusal}`}. 아래 「분석 요청」으로 다시 요청할 수 있습니다.
      </p>
    );
  }
  return (
    <p className="text-body-md text-text" aria-live="polite">
      <span className="mr-sm inline-block h-2 w-2 animate-pulse rounded-full bg-primary" aria-hidden="true" />
      이 결정을 풀어 쓰는 중입니다… 결과는 이미 위에 있습니다 — 브리핑을 기다릴 필요는 없습니다.
    </p>
  );
}

export interface StepDefaults {
  mode: "compare" | "advance" | "schedule";
  strategies: string[];
  strategy: string | null;
  days: number;
  budgetKrw: number | null;
  arms: string[];
  churnModel: "hist_gb" | "lstm";
  rule: { lo: number; hi: number; orders: number; action: string };
}

/** Conditions read back from the comparison step that "이걸로 진행" came from — shown so they are confirmed before running. */
export interface StepRestored {
  stepIndex: number;
  lines: string[];
  moved: string | null;
}

export function StepForm({ worldId, disabled, defaults, restored = null }: { worldId: string; disabled: boolean; defaults: StepDefaults; restored?: StepRestored | null }) {
  const router = useRouter();
  const [mode, setMode] = useState<"compare" | "advance" | "schedule">(defaults.mode);
  const [plan, setPlan] = useState<{ days: string; strategy: string }[]>([
    { days: "30", strategy: "" },
    { days: "60", strategy: "S1" },
    { days: "60", strategy: "S5" },
  ]);
  const [picked, setPicked] = useState<string[]>(defaults.strategies);
  const [single, setSingle] = useState<string>(defaults.strategy === null ? "" : defaults.strategy);
  const [days, setDays] = useState(String(defaults.days));
  const [budgetMode, setBudgetMode] = useState<"c_rule" | "explicit">(defaults.budgetKrw === null ? "c_rule" : "explicit");
  const [budget, setBudget] = useState(defaults.budgetKrw === null ? "" : String(defaults.budgetKrw));
  const [arms, setArms] = useState<string[]>(defaults.arms);
  const [churnModel, setChurnModel] = useState<"hist_gb" | "lstm">(defaults.churnModel);
  const [lo, setLo] = useState(String(defaults.rule.lo));
  const [hi, setHi] = useState(String(defaults.rule.hi));
  const [orders, setOrders] = useState(String(defaults.rule.orders));
  const [action, setAction] = useState(defaults.rule.action);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  const usesRule = mode === "compare" ? picked.includes("RULE") : mode === "advance" ? single === "RULE" : plan.some((r) => r.strategy === "RULE");
  const usesStrategy = mode === "compare" || (mode === "advance" ? single !== "" : plan.some((r) => r.strategy !== ""));
  const setRow = (i: number, patch: Partial<{ days: string; strategy: string }>) => setPlan(plan.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const toggle = (list: string[], set: (v: string[]) => void, id: string, order: readonly string[]) =>
    set(order.filter((x) => (x === id ? !list.includes(x) : list.includes(x))));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const body: Record<string, unknown> = { command: mode };
    if (mode === "schedule") {
      const steps: { days: number; strategy: string | null }[] = [];
      for (const row of plan) {
        const n = toInt(row.days);
        if (n === null) return setRefusal("일정의 기간(일)은 숫자로 적습니다");
        steps.push({ days: n, strategy: row.strategy === "" ? null : row.strategy });
      }
      body.steps = steps;
    } else {
      const d = toInt(days);
      if (d === null) return setRefusal("기간(일)은 숫자로 적습니다");
      body.days = d;
    }
    if (note.trim().length > 0) body.note = note.trim();
    if (mode === "compare") body.strategies = picked;
    else if (mode === "advance" && single !== "") body.strategy = single;
    if (usesStrategy) {
      body.arms = arms;
      body.churn_model = churnModel;
      if (budgetMode === "explicit") {
        const b = toInt(budget);
        if (b === null) return setRefusal("예산(원)은 숫자로 적습니다");
        body.budget_krw = b;
      }
      if (usesRule) {
        const [a, b, c] = [toInt(lo), toInt(hi), toInt(orders)];
        if (a === null || b === null || c === null) return setRefusal("사용자 규칙의 값은 숫자로 적습니다");
        body.rule = { min_days_since_last_purchase: a, max_days_since_last_purchase: b, min_lifetime_order_count: c, action };
      }
    }
    setBusy(true);
    setRefusal(null);
    const result = await post(`/api/lab/worlds/${worldId}/steps`, body);
    setBusy(false);
    if (!result.ok) return setRefusal(result.message);
    router.replace(`/lab/${worldId}`);
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-md">
      <fieldset className="flex flex-col gap-xs">
        <legend className={LABEL}>무엇을 할까요</legend>
        <div className="mt-xs grid grid-cols-3 gap-xs">
          <label className={chip(mode === "compare")}>
            <input type="radio" name="mode" className="sr-only" checked={mode === "compare"} onChange={() => setMode("compare")} />
            전략 비교
          </label>
          <label className={chip(mode === "advance")}>
            <input type="radio" name="mode" className="sr-only" checked={mode === "advance"} onChange={() => setMode("advance")} />
            기간 진행
          </label>
          <label className={chip(mode === "schedule")}>
            <input type="radio" name="mode" className="sr-only" checked={mode === "schedule"} onChange={() => setMode("schedule")} />
            일정 실행
          </label>
        </div>
        <p className={HELP}>
          {mode === "compare"
            ? "지금 시점에서 세계를 갈라 전략마다 따로 돌려 봅니다. 본선의 시간은 그대로입니다."
            : mode === "advance"
              ? "본선의 시간을 보냅니다. 전략을 고르면 지금 예측으로 대상을 정해 적용한 뒤 진행합니다."
              : "구간을 차례로 진행합니다 — 구간마다 그 시점의 예측으로 대상을 다시 정합니다."}
        </p>
      </fieldset>

      {mode === "compare" ? (
        <fieldset className="flex flex-col gap-xs">
          <legend className={LABEL}>비교할 전략 (둘 이상)</legend>
          <div className="mt-xs flex flex-col gap-xs">
            {LAB_STRATEGIES.map((id) => (
              <label key={id} className={chip(picked.includes(id))}>
                <input type="checkbox" className="sr-only" checked={picked.includes(id)} onChange={() => toggle(picked, setPicked, id, LAB_STRATEGIES)} />
                {strategyTitle(id)}
              </label>
            ))}
          </div>
        </fieldset>
      ) : mode === "schedule" ? (
        <fieldset className="flex flex-col gap-xs">
          <legend className={LABEL}>구간 (위에서부터 차례로)</legend>
          <ol className="mt-xs flex flex-col gap-xs">
            {plan.map((row, i) => (
              <li key={i} className="grid grid-cols-[4.5rem_minmax(0,1fr)_2.25rem] items-center gap-xs">
                <input className={FIELD} inputMode="numeric" value={row.days} onChange={(e) => setRow(i, { days: e.target.value })} aria-label={`구간 ${i + 1} 기간(일)`} />
                <select className={FIELD} value={row.strategy} onChange={(e) => setRow(i, { strategy: e.target.value })} aria-label={`구간 ${i + 1} 전략`}>
                  <option value="">처치 없이</option>
                  {LAB_STRATEGIES.filter((id) => id !== "S0").map((id) => (
                    <option key={id} value={id}>
                      {strategyTitle(id)}
                    </option>
                  ))}
                </select>
                <button type="button" className={`${chip(false)} justify-center px-0`} onClick={() => setPlan(plan.filter((_, k) => k !== i))} disabled={plan.length <= 1} aria-label={`구간 ${i + 1} 빼기`}>
                  −
                </button>
              </li>
            ))}
          </ol>
          <button type="button" className={`${chip(false)} justify-center`} onClick={() => setPlan([...plan, { days: "42", strategy: "" }])} disabled={plan.length >= 12}>
            구간 더하기
          </button>
          <p className={HELP}>왼쪽은 기간(일)입니다. 예: 30일은 그대로 두고, 다음 60일은 기존 규칙, 그다음 60일은 AI ④.</p>
        </fieldset>
      ) : (
        <label className="flex flex-col gap-xs">
          <span className={LABEL}>적용할 전략</span>
          <select className={FIELD} value={single} onChange={(e) => setSingle(e.target.value)}>
            <option value="">처치 없이 진행</option>
            {LAB_STRATEGIES.filter((id) => id !== "S0").map((id) => (
              <option key={id} value={id}>
                {strategyTitle(id)}
              </option>
            ))}
          </select>
        </label>
      )}

      {mode === "schedule" ? null : (
      <label className="flex flex-col gap-xs">
        <span className={LABEL}>기간(일)</span>
        <input className={FIELD} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
        <span className="flex flex-wrap gap-xs">
          {["30", "42", "60"].map((v) => (
            <button key={v} type="button" className={chip(days === v)} onClick={() => setDays(v)}>
              {v}일
            </button>
          ))}
        </span>
        <span className={HELP}>쿠폰 · 알림의 효과는 보낸 날부터 42일 동안 이어집니다.</span>
      </label>
      )}

      {usesStrategy ? (
        <>
          <fieldset className="flex flex-col gap-xs">
            <legend className={LABEL}>예산 상한</legend>
            <div className="mt-xs grid grid-cols-2 gap-xs">
              <label className={chip(budgetMode === "c_rule")}>
                <input type="radio" name="budget" className="sr-only" checked={budgetMode === "c_rule"} onChange={() => setBudgetMode("c_rule")} />
                기존 규칙의 비용
              </label>
              <label className={chip(budgetMode === "explicit")}>
                <input type="radio" name="budget" className="sr-only" checked={budgetMode === "explicit"} onChange={() => setBudgetMode("explicit")} />
                직접 입력
              </label>
            </div>
            {budgetMode === "explicit" ? (
              <input className={FIELD} inputMode="numeric" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="원" aria-label="예산(원)" />
            ) : (
              <p className={HELP}>기존 규칙(S1)이 지금 대상 전원에게 쓰는 계획 비용을 모든 전략의 상한으로 씁니다.</p>
            )}
          </fieldset>

          <fieldset className="flex flex-col gap-xs">
            <legend className={LABEL}>AI 가 고를 수 있는 처치</legend>
            <div className="mt-xs grid grid-cols-2 gap-xs">
              {LAB_ARMS.map((arm) => (
                <label key={arm} className={chip(arms.includes(arm))}>
                  <input type="checkbox" className="sr-only" checked={arms.includes(arm)} onChange={() => toggle(arms, setArms, arm, LAB_ARMS)} />
                  {armTitle(arm)}
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset className="flex flex-col gap-xs">
            <legend className={LABEL}>이탈 예측 모델</legend>
            <div className="mt-xs grid grid-cols-2 gap-xs">
              <label className={chip(churnModel === "hist_gb")}>
                <input type="radio" name="churn" className="sr-only" checked={churnModel === "hist_gb"} onChange={() => setChurnModel("hist_gb")} />
                기본 모델
              </label>
              <label className={chip(churnModel === "lstm")}>
                <input type="radio" name="churn" className="sr-only" checked={churnModel === "lstm"} onChange={() => setChurnModel("lstm")} />
                딥러닝(LSTM)
              </label>
            </div>
            <p className={HELP}>
              {churnModel === "lstm"
                ? "이 세계의 과거 기록으로 그 자리에서 학습합니다(40초쯤 더 걸립니다). 떠날 확률이 쓰이는 S2 · S3 의 순서가 달라집니다."
                : "개발 세계에서 학습해 고정해 둔 모델(HistGB)을 불러와 씁니다."}
            </p>
          </fieldset>
        </>
      ) : null}

      {usesRule ? (
        <fieldset className="flex flex-col gap-xs rounded-md border border-border bg-surface-muted p-md">
          <legend className={LABEL}>사용자 규칙</legend>
          <div className="grid grid-cols-2 gap-sm">
            <label className="flex flex-col gap-xs">
              <span className={HELP}>마지막 구매 후 최소(일)</span>
              <input className={FIELD} inputMode="numeric" value={lo} onChange={(e) => setLo(e.target.value)} />
            </label>
            <label className="flex flex-col gap-xs">
              <span className={HELP}>최대(일)</span>
              <input className={FIELD} inputMode="numeric" value={hi} onChange={(e) => setHi(e.target.value)} />
            </label>
            <label className="flex flex-col gap-xs">
              <span className={HELP}>누적 구매 최소(회)</span>
              <input className={FIELD} inputMode="numeric" value={orders} onChange={(e) => setOrders(e.target.value)} />
            </label>
            <label className="flex flex-col gap-xs">
              <span className={HELP}>보낼 것</span>
              <select className={FIELD} value={action} onChange={(e) => setAction(e.target.value)}>
                {LAB_ARMS.map((arm) => (
                  <option key={arm} value={arm}>
                    {armTitle(arm)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className={HELP}>기존 규칙(S1)은 28~90일 · 2회 이상 · T3 입니다. 값을 바꿔 견줘 볼 수 있습니다.</p>
        </fieldset>
      ) : null}

      <label className="flex flex-col gap-xs">
        <span className={LABEL}>메모 (선택)</span>
        <input className={FIELD} value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="이 단계에서 확인하려는 것" />
      </label>

      {restored !== null && mode === "advance" ? (
        <div className="flex flex-col gap-xs rounded-md border border-primary bg-surface-selected p-md" role="note">
          <p className={LABEL}>단계 {restored.stepIndex} 비교의 조건을 불러왔습니다</p>
          <ul className="flex list-disc flex-col gap-xs pl-lg text-body-sm text-text">
            {restored.lines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {restored.moved === null ? null : (
            <p className="rounded-md border border-(--obs-provisional-border) bg-(--obs-gap-surface) px-md py-sm text-body-sm text-text">{restored.moved}</p>
          )}
          <p className={HELP}>위 값이 아래 칸에 채워져 있습니다. 확인하고 진행을 누르세요 — 칸을 바꾸면 바꾼 값으로 실행됩니다.</p>
        </div>
      ) : null}

      <button type="submit" className={PRIMARY} disabled={busy || disabled}>
        {busy ? "시작하는 중…" : mode === "compare" ? "비교 실행" : mode === "advance" ? "진행" : "일정 실행"}
      </button>
      {disabled ? <p className={HELP}>지금 다른 단계가 돌고 있거나 세계가 준비되지 않았습니다.</p> : null}
      <Refusal message={refusal} />
    </form>
  );
}

/** Asks the analysis agent. While it works the page is re-read until a newer record shows up. */
export function AgentButton({ worldId, latestIndex, disabled }: { worldId: string; latestIndex: number | null; disabled: boolean }) {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [waitingFrom, setWaitingFrom] = useState<number | null | undefined>(undefined);
  const [refusal, setRefusal] = useState<string | null>(null);
  const waiting = waitingFrom !== undefined && waitingFrom === latestIndex;

  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => router.refresh(), 2000);
    const stop = setTimeout(() => setWaitingFrom(undefined), 120000);
    return () => {
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [waiting, router]);

  async function ask() {
    setRefusal(null);
    const result = await post(`/api/lab/worlds/${worldId}/agent`, { question });
    if (!result.ok) return setRefusal(result.message);
    setWaitingFrom(latestIndex);
    router.refresh();
  }

  return (
    <div className="flex flex-col gap-sm">
      <input className={FIELD} value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={300} placeholder="묻고 싶은 것 (선택) — 예: 예산을 줄이면?" aria-label="에이전트에게 물을 것" />
      {/* 화면의 주 버튼은 「결정」 하나다 — 브리핑 요청은 테두리 버튼으로 둔다. */}
      <button
        type="button"
        className="obs-transition inline-flex h-control-md items-center justify-center rounded-md border border-primary bg-surface px-lg text-label-md text-primary hover:bg-surface-selected disabled:cursor-not-allowed disabled:border-border disabled:text-disabled-text"
        onClick={ask}
        disabled={disabled || waiting}
      >
        {waiting ? "분석하는 중…" : "분석 요청"}
      </button>
      <Refusal message={refusal} />
    </div>
  );
}
