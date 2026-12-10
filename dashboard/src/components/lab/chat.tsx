"use client";

/**
 * 「AI에게 묻기」 — the analysis agent as a conversation that can be opened from anywhere on a world's screen
 * (lead's decision 2026-12-10: the briefing that arrives by itself stays; next to it the agent has to be
 * something one can ask at any moment, not a box at the bottom of one section).
 *
 * What it is
 *   - A launcher fixed to the corner and a panel docked above it. It is NOT a modal: there is no backdrop, the
 *     page behind stays readable and usable, and the notice that this is an exploratory run on virtual
 *     customers is printed in the panel's head for as long as it is open (AGENTS.md §7 · DG-14).
 *   - The conversation is the agent's own records (`agent/NN.json` written for a question), passed in by the
 *     page — the panel keeps nothing of its own, so a reload shows the same conversation.
 *   - Asking posts to the one agent route and then re-reads the page until the answer's record shows up
 *     (the same pattern as every other lab control). Nothing is computed here and nothing is shown that the
 *     agent did not write.
 *   - Other parts of the screen ask through `askAgent()` — the suggested questions under the briefing and
 *     the one-line box there open this panel and send, so there is one conversation, not two.
 */
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import type { LabAgentRecord } from "@/lib/artifacts/lab-types";
import { fmtInt, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";

import { AgentAnswer } from "./agent";

const ASK_EVENT = "airoi-lab-ask";
const MAX_QUESTION = 300;
const POLL_MS = 2000;
const GIVE_UP_MS = 180000;

/** Opens the conversation panel; with a question, sends it. */
export function askAgent(question: string | null) {
  window.dispatchEvent(new CustomEvent<{ question: string | null }>(ASK_EVENT, { detail: { question } }));
}

async function post(url: string, body: unknown): Promise<{ ok: true } | { ok: false; message: string }> {
  try {
    const response = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) return { ok: false, message: typeof data.message === "string" ? data.message : `요청이 실패했습니다(${response.status})` };
    return { ok: true };
  } catch (error) {
    return { ok: false, message: `요청을 보내지 못했습니다 — ${(error as Error).message}` };
  }
}

const QUESTION_CHIP =
  "obs-transition inline-flex min-h-(--spacing-control-sm) items-center rounded-full border border-primary bg-surface px-md py-xs text-left text-body-sm text-primary hover:bg-surface-selected disabled:cursor-not-allowed disabled:border-border disabled:text-disabled-text";

/** Suggested questions as buttons — pressing one opens the panel and asks it. */
export function AskChips({ questions, disabled }: { questions: string[]; disabled: boolean }) {
  if (questions.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-xs" aria-label="물어볼 만한 질문">
      {questions.map((question) => (
        <li key={question}>
          <button type="button" className={QUESTION_CHIP} disabled={disabled} onClick={() => askAgent(question)}>
            {question}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** A one-line box under the briefing — what is typed here is asked in the conversation panel. */
export function AskBox({ disabled }: { disabled: boolean }) {
  const [text, setText] = useState("");
  function submit(event: React.FormEvent) {
    event.preventDefault();
    const question = text.trim();
    askAgent(question.length > 0 ? question : null);
    setText("");
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-sm">
      <input
        className="h-control-md min-w-0 flex-1 rounded-md border border-border-control bg-surface px-md text-body-md text-text"
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={MAX_QUESTION}
        placeholder="직접 묻기 — 예: 예산을 절반으로 줄이면?"
        aria-label="에이전트에게 물을 것"
        disabled={disabled}
      />
      <button
        type="submit"
        className="obs-transition inline-flex h-control-md shrink-0 items-center justify-center rounded-md border border-primary bg-surface px-lg text-label-md text-primary hover:bg-surface-selected disabled:cursor-not-allowed disabled:border-border disabled:text-disabled-text"
        disabled={disabled}
      >
        AI에게 묻기
      </button>
    </form>
  );
}

/** Asks for a fresh briefing (no question). While it works the page is re-read until a newer record shows up. */
export function RebriefButton({ worldId, latestIndex, disabled }: { worldId: string; latestIndex: number | null; disabled: boolean }) {
  const router = useRouter();
  const [waitingFrom, setWaitingFrom] = useState<number | null | undefined>(undefined);
  const [refusal, setRefusal] = useState<string | null>(null);
  const waiting = waitingFrom !== undefined && waitingFrom === latestIndex;

  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => router.refresh(), POLL_MS);
    const stop = setTimeout(() => setWaitingFrom(undefined), GIVE_UP_MS);
    return () => {
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [waiting, router]);

  async function ask() {
    setRefusal(null);
    const result = await post(`/api/lab/worlds/${worldId}/agent`, {});
    if (!result.ok) return setRefusal(result.message);
    setWaitingFrom(latestIndex);
    router.refresh();
  }

  return (
    <span className="inline-flex flex-col gap-xs">
      <button type="button" className="obs-transition self-start text-body-sm text-text-secondary underline hover:text-text disabled:cursor-not-allowed disabled:text-disabled-text disabled:no-underline" onClick={ask} disabled={disabled || waiting}>
        {waiting ? "브리핑을 다시 쓰는 중…" : "브리핑 다시 받기"}
      </button>
      {refusal === null ? null : (
        <span role="alert" className="text-body-sm text-(--obs-notrun-ink)">실행하지 않았습니다 — {refusal}</span>
      )}
    </span>
  );
}

function Dots() {
  return (
    <span className="inline-flex items-center gap-xs" aria-hidden="true">
      {[0, 1, 2].map((i) => (
        <span key={i} className="h-2 w-2 animate-pulse rounded-full bg-primary motion-reduce:animate-none" style={{ animationDelay: `${i * 200}ms` }} />
      ))}
    </span>
  );
}

const USER_BUBBLE = "ml-auto max-w-[85%] rounded-lg rounded-br-sm bg-primary px-md py-sm text-body-sm text-on-primary";
const AGENT_BUBBLE = "mr-auto w-full max-w-[94%] rounded-lg rounded-bl-sm border border-border bg-surface px-md py-sm";

interface Pending {
  question: string;
  /** The newest turn index on disk when this was asked (−1 when there was none) — the answer is a turn after it. */
  from: number;
  askedAt: number;
}

export function ChatDock({
  worldId,
  turns,
  briefLine,
  suggestions,
  canAsk,
  blocked,
  stepCount,
}: {
  worldId: string;
  /** The conversation — the agent's records written for a question, oldest first. */
  turns: LabAgentRecord[];
  /** The briefing's one-line conclusion, when there is one — the panel's opening line. */
  briefLine: string | null;
  suggestions: string[];
  canAsk: boolean;
  /** Why asking is off, in the screen's words — shown where the box would be. */
  blocked: string | null;
  stepCount: number;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [gaveUp, setGaveUp] = useState(false);
  const [now, setNow] = useState(0);
  const [seen, setSeen] = useState(turns.length);
  const scroller = useRef<HTMLDivElement | null>(null);
  const latest = useRef<HTMLDivElement | null>(null);
  const field = useRef<HTMLTextAreaElement | null>(null);

  const newest = turns.reduce((max, turn) => (isNum(turn.index) && turn.index > max ? turn.index : max), -1);
  const answered = pending !== null && newest > pending.from;
  const waiting = pending !== null && !answered && !gaveUp;
  const unread = !open && turns.length > seen;

  // 답을 기다리는 동안만 화면을 다시 읽는다 — 답의 기록이 생기면 멈춘다(상시 폴링은 없다).
  useEffect(() => {
    if (!waiting) return;
    const poll = setInterval(() => router.refresh(), POLL_MS);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const stop = setTimeout(() => setGaveUp(true), GIVE_UP_MS);
    return () => {
      clearInterval(poll);
      clearInterval(tick);
      clearTimeout(stop);
    };
  }, [waiting, router]);

  // 새 말이 생기면 그 문답의 처음(질문)이 보이게 한다 — 긴 답의 끝이 아니라 결론부터 읽히도록.
  useEffect(() => {
    if (!open || scroller.current === null) return;
    scroller.current.scrollTop = latest.current === null ? scroller.current.scrollHeight : latest.current.offsetTop - 8;
  }, [open, turns.length, waiting]);

  async function ask(raw: string) {
    const question = raw.trim().slice(0, MAX_QUESTION);
    if (question.length === 0 || !canAsk || waiting) return;
    setRefusal(null);
    setGaveUp(false);
    setDraft("");
    setNow(Date.now());
    setPending({ question, from: newest, askedAt: Date.now() });
    const result = await post(`/api/lab/worlds/${worldId}/agent`, { question });
    if (!result.ok) {
      setPending(null);
      setRefusal(result.message);
      return;
    }
    router.refresh();
  }

  // 화면의 다른 곳(브리핑 아래의 질문 버튼 · 한 줄 상자)이 여기로 묻는다 — 대화는 하나다.
  useEffect(() => {
    const onAsk = (event: Event) => {
      const question = (event as CustomEvent<{ question: string | null }>).detail?.question ?? null;
      setOpen(true);
      if (question !== null) void ask(question);
      else setTimeout(() => field.current?.focus(), 0);
    };
    window.addEventListener(ASK_EVENT, onAsk);
    return () => window.removeEventListener(ASK_EVENT, onAsk);
  });

  function close() {
    setOpen(false);
    setSeen(turns.length);
  }

  const elapsed = pending === null || now < pending.askedAt ? null : fmtInt(Math.floor((now - pending.askedAt) / 1000));
  const shownPending = pending !== null && !answered;

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-expanded={false}
        aria-label={unread ? "AI에게 묻기 — 새 답이 있습니다" : waiting ? "AI에게 묻기 — 답을 쓰는 중" : "AI에게 묻기"}
        className="obs-transition fixed bottom-lg right-lg z-popover inline-flex h-control-lg items-center gap-sm rounded-full bg-primary px-lg text-label-md text-on-primary shadow-dialog hover:bg-primary-hover print:hidden"
      >
        <svg aria-hidden="true" viewBox="0 0 20 20" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M4 4.5h12a1.5 1.5 0 0 1 1.5 1.5v6.5A1.5 1.5 0 0 1 16 14H9.5L6 17v-3H4a1.5 1.5 0 0 1-1.5-1.5V6A1.5 1.5 0 0 1 4 4.5Z" />
          <path d="M6.5 8h7M6.5 10.5h4.5" />
        </svg>
        <span>AI에게 묻기</span>
        {waiting ? <Dots /> : null}
        {unread ? <span className="rounded-full bg-surface px-sm text-caption text-primary">새 답</span> : null}
      </button>
    );
  }

  return (
    <aside
      aria-label="AI 분석 도우미와의 대화"
      onKeyDown={(event) => {
        if (event.key === "Escape") close();
      }}
      className="fixed bottom-lg right-lg z-popover flex h-[min(44rem,calc(100dvh-3rem))] w-[28rem] max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-lg border border-border bg-surface shadow-dialog print:hidden"
    >
      <header className="flex flex-col gap-xs border-b border-border px-base py-md">
        <div className="flex items-center justify-between gap-md">
          <h2 className="text-headline-sm text-text">AI에게 묻기</h2>
          <button type="button" onClick={close} className="obs-transition inline-flex h-control-sm items-center rounded-md border border-border-control bg-surface px-md text-body-sm text-text hover:bg-surface-muted">
            닫기
          </button>
        </div>
        <p className="flex flex-wrap items-center gap-xs text-caption text-text-secondary" role="note">
          <StateChip state="provisional" label="탐색 실행" />
          <span>이 세계의 실험 기록(가상 고객의 집계)만 읽고 답합니다. 제안은 사람이 승인해야 실행됩니다.</span>
        </p>
      </header>

      <div ref={scroller} className="relative flex min-h-0 flex-1 flex-col gap-md overflow-y-auto overscroll-contain bg-surface-muted px-base py-md" aria-live="polite">
        <div className={AGENT_BUBBLE}>
          <p className="text-body-sm text-text">
            {briefLine === null ? "이 세계의 실험 기록을 읽고 답합니다. 궁금한 것을 물어보세요." : "이 세계의 실험 기록을 읽어 두었습니다. 지금 결정을 한 줄로 줄이면 —"}
          </p>
          {briefLine === null ? null : <p className="mt-xs text-label-md text-text">{briefLine}</p>}
          {briefLine === null ? null : <p className="mt-xs text-body-sm text-text-secondary">왜 그런지, 조건을 바꾸면 어떤지 물어보세요. 기록에 있는 숫자로만 답합니다.</p>}
        </div>

        {turns.map((turn, i) => (
          <div key={isNum(turn.index) ? turn.index : `t${i}`} ref={!shownPending && i === turns.length - 1 ? latest : undefined} className="flex flex-col gap-sm">
            <p className={USER_BUBBLE}>{turn.question}</p>
            <div className={AGENT_BUBBLE}>
              {isNum(turn.based_on_steps) && turn.based_on_steps !== stepCount ? (
                <p className="mb-xs"><StateChip state="planned" label="이전 단계 기준의 답" /></p>
              ) : null}
              <AgentAnswer record={turn} worldId={worldId} variant="turn" />
            </div>
          </div>
        ))}

        {shownPending ? (
          <div ref={latest} className="flex flex-col gap-sm">
            <p className={USER_BUBBLE}>{pending.question}</p>
            <div className={AGENT_BUBBLE}>
              {gaveUp ? (
                <p className="text-body-sm text-text"><StateChip state="not_run" label="답이 아직 없음" /> 답이 오지 않았습니다. 잠시 뒤 화면을 새로 열거나 다시 물어보세요.</p>
              ) : (
                <p className="flex flex-wrap items-center gap-sm text-body-sm text-text-secondary">
                  <Dots />
                  <span>기록을 읽고 답을 쓰는 중입니다{elapsed === null ? "" : ` · ${elapsed}초`}</span>
                </p>
              )}
            </div>
          </div>
        ) : null}
      </div>

      <footer className="flex flex-col gap-sm border-t border-border px-base py-md">
        {canAsk ? (
          <>
            {waiting ? null : <AskChipsInline questions={suggestions} onAsk={(q) => void ask(q)} />}
            <form
              className="flex items-end gap-sm"
              onSubmit={(event) => {
                event.preventDefault();
                void ask(draft);
              }}
            >
              <textarea
                ref={field}
                rows={2}
                value={draft}
                maxLength={MAX_QUESTION}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(event) => {
                  // 한글 조합 중의 Enter 는 글자를 확정하는 키다 — 보내지 않는다.
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void ask(draft);
                  }
                }}
                placeholder="예: 예산을 절반으로 줄이면 어떻게 되나요?"
                aria-label="에이전트에게 물을 것"
                className="min-h-0 min-w-0 flex-1 resize-none rounded-md border border-border-control bg-surface px-md py-sm text-body-md text-text"
              />
              <button
                type="submit"
                disabled={waiting || draft.trim().length === 0}
                className="obs-transition inline-flex h-control-md shrink-0 items-center justify-center rounded-md bg-primary px-lg text-label-md text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:bg-disabled-background disabled:text-disabled-text"
              >
                {waiting ? "답하는 중" : "보내기"}
              </button>
            </form>
            <p className="text-caption text-text-secondary">Enter 로 보내고, Shift + Enter 로 줄을 바꿉니다.</p>
          </>
        ) : (
          <p className="text-body-sm text-text"><StateChip state="env_blocked" label="지금은 물을 수 없습니다" /> {blocked}</p>
        )}
        {refusal === null ? null : (
          <p role="alert" className="rounded-md border border-(--obs-notrun-border) bg-surface px-md py-sm text-body-sm text-(--obs-notrun-ink)">
            묻지 못했습니다 — {refusal}
          </p>
        )}
      </footer>
    </aside>
  );
}

function AskChipsInline({ questions, onAsk }: { questions: string[]; onAsk: (question: string) => void }) {
  if (questions.length === 0) return null;
  return (
    <ul className="-mx-base flex gap-xs overflow-x-auto px-base [scrollbar-width:none]" aria-label="물어볼 만한 질문 — 옆으로 넘겨 더 봅니다">
      {questions.map((question) => (
        <li key={question} className="shrink-0">
          <button type="button" className={`${QUESTION_CHIP} whitespace-nowrap`} onClick={() => onAsk(question)}>
            {question}
          </button>
        </li>
      ))}
    </ul>
  );
}
