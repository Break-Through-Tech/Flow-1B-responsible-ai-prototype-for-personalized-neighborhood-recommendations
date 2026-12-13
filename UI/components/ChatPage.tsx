"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, chat } from "@/lib/api";
import { completePrefs, describePrefs, loadSurvey, prefsToSearchParams } from "@/lib/prefs";
import type { ChatMessage, ChatResponse, Preferences } from "@/lib/types";
import ZipCard from "./ZipCard";
import { DataNotes, TypingIndicator } from "./states";

interface Turn {
  role: "user" | "assistant";
  content: string;
  response?: ChatResponse;
  failed?: boolean;
}

// CHAT-2
const EXAMPLES = [
  "Quiet area under $2,000 that allows dogs",
  "Lively spot near the Metrorail, studio, about $2,500",
  "Just me, near Coconut Grove, about $3,000",
];

function UnderstoodFilters({ filters }: { filters: Partial<Preferences> }) {
  const chips = describePrefs(filters);
  if (!chips.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-xs text-faint">I understood:</span>
      {chips.map((chip) => (
        <span key={chip} className="rounded-full border border-sand bg-cream px-2.5 py-0.5 text-xs text-ink">
          {chip}
        </span>
      ))}
    </div>
  );
}

function AssistantTurn({ turn, onRetry }: { turn: Turn; onRetry: () => void }) {
  if (turn.failed) {
    return (
      <div className="max-w-[90%] rounded-2xl rounded-bl-sm border border-clay/30 bg-clay/5 px-4 py-3 text-sm">
        <p className="text-clay">{turn.content}</p>
        <button type="button" onClick={onRetry} className="mt-2 rounded-full bg-ink px-3 py-1 text-xs text-paper">
          Try again
        </button>
      </div>
    );
  }
  const res = turn.response;
  const full = res ? completePrefs(res.understoodFilters) : null;
  return (
    <div className="w-full space-y-3">
      <div className="inline-block max-w-[90%] rounded-2xl rounded-bl-sm border border-sand bg-paper px-4 py-3 text-sm text-ink">
        {turn.content}
      </div>
      {res && <UnderstoodFilters filters={res.understoodFilters} />}
      {res && full && res.results.length > 0 && (
        <div className="grid gap-3">
          {res.results.map((r) => (
            <ZipCard key={r.zip} result={r} variant="full" mapHref={`/?${prefsToSearchParams(full, r.zip)}`} />
          ))}
          <DataNotes warnings={res.meta?.warnings} />
        </div>
      )}
    </div>
  );
}

function NewChatIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2}
      strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </svg>
  );
}

export default function ChatPage() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [survey, setSurvey] = useState<Preferences | null>(null);
  // The user can start this chat without their quiz answers ("Start from scratch").
  const [useSurvey, setUseSurvey] = useState(true);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Continue from the onboarding survey, if the user took it.
  useEffect(() => setSurvey(loadSurvey()), []);
  const context = useSurvey ? survey : null;

  // "New chat": clear the conversation (and any half-typed message) and start over.
  const newChat = () => {
    if (waiting) return;
    setTurns([]);
    setInput("");
    inputRef.current?.focus();
  };

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns, waiting]);

  const run = async (history: Turn[]) => {
    setTurns(history);
    setWaiting(true);
    // Stateless backend: send the whole conversation (CHAT-4) + survey answers as the starting point.
    const messages: ChatMessage[] = history
      .filter((t) => !t.failed)
      .map((t) => ({ role: t.role, content: t.content }));
    try {
      const response = await chat(messages, context ?? undefined);
      setTurns([...history, { role: "assistant", content: response.reply, response }]);
    } catch (err) {
      const reason = err instanceof ApiError ? err.message : "";
      setTurns([
        ...history,
        { role: "assistant", content: `Sorry — I couldn't reach the recommendation engine. ${reason}`.trim(), failed: true },
      ]);
    } finally {
      setWaiting(false);
      inputRef.current?.focus();
    }
  };

  const send = (text: string) => {
    const content = text.trim();
    if (!content || waiting) return;
    setInput("");
    run([...turns, { role: "user", content }]);
  };

  const retry = () => {
    const history = turns.slice(0, -1); // drop the failed assistant turn
    run(history);
  };

  return (
    <div className="mx-auto flex h-[calc(100dvh-3.5rem)] w-full max-w-3xl flex-none flex-col px-4">
      {/* Header with "New chat", where chat apps usually put it (top right) */}
      <div className="flex items-center justify-end border-b border-sand py-2">
        <button
          type="button"
          onClick={newChat}
          disabled={waiting || turns.length === 0}
          title="Start a new conversation"
          className="inline-flex items-center gap-1.5 rounded-full border border-sand bg-paper px-3 py-1.5 text-sm text-ink transition hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
        >
          <NewChatIcon />
          New chat
        </button>
      </div>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto py-6" aria-live="polite">
        {/* Welcome (always shown) */}
        <div className="space-y-3">
          <h1 className="font-display text-3xl text-ink">Tell me what you&apos;re looking for</h1>
          <p className="text-muted">
            Tired of filtering and deciding yourself? Describe your budget, pets, vibe or commute in plain English.
          </p>
          {survey && useSurvey && (
            <div className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-sand bg-paper/70 p-3 text-sm">
              <div>
                <span className="text-muted">Starting from your quiz answers: </span>
                <span className="text-ink">{describePrefs(survey).join(" · ")}</span>
                <p className="mt-1 text-xs text-faint">
                  Anything you type updates these, e.g. “budget $3,000” or “just me, no roommates”.
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setUseSurvey(false);
                  newChat();
                }}
                className="shrink-0 rounded-full px-2 py-1 text-xs text-muted underline underline-offset-2 hover:text-ink"
              >
                Start from scratch
              </button>
            </div>
          )}
          {survey && !useSurvey && (
            <p className="text-xs text-faint">
              Not using your quiz answers.{" "}
              <button
                type="button"
                onClick={() => {
                  setUseSurvey(true);
                  newChat();
                }}
                className="underline underline-offset-2 hover:text-ink"
              >
                Use them again
              </button>
            </p>
          )}
          {turns.length === 0 && (
            <div className="flex flex-col gap-2 pt-2 sm:flex-row sm:flex-wrap">
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => send(example)}
                  className="rounded-2xl border border-sand bg-paper px-4 py-2.5 text-left text-sm text-ink transition hover:border-ink"
                >
                  “{example}”
                </button>
              ))}
            </div>
          )}
        </div>

        {turns.map((turn, i) =>
          turn.role === "user" ? (
            <div key={i} className="flex justify-end">
              <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-ink px-4 py-2.5 text-sm text-paper">{turn.content}</div>
            </div>
          ) : (
            <AssistantTurn key={i} turn={turn} onRetry={retry} />
          ),
        )}
        {waiting && <TypingIndicator />}
        <div ref={bottomRef} />
      </div>

      {/* CHAT-1: input + Send; Enter sends, Shift+Enter adds a line */}
      <form
        className="sticky bottom-0 flex items-end gap-2 border-t border-sand bg-cream py-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <textarea
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send(input);
            }
          }}
          rows={1}
          maxLength={2000}
          placeholder={turns.length ? "Refine it — e.g. “make it livelier”" : "e.g. Quiet place under 2k that allows dogs"}
          aria-label="Message"
          className="max-h-40 min-h-[44px] flex-1 resize-none rounded-2xl border border-sand bg-paper px-4 py-2.5 text-sm text-ink placeholder:text-faint focus:border-ink focus:outline-none"
        />
        <button
          type="submit"
          disabled={waiting || !input.trim()}
          className="h-[44px] rounded-full bg-ink px-5 text-sm font-medium text-paper transition hover:bg-ink-2 disabled:opacity-50"
        >
          Send
        </button>
      </form>
    </div>
  );
}
