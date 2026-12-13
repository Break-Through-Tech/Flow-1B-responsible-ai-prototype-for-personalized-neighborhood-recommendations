"use client";

import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, matchCount, recommend, zipDetails } from "@/lib/api";
import type { Preset } from "@/lib/presets";
import {
  clearSurveyProgress,
  DEFAULT_PREFS,
  describePrefs,
  isSurveyDone,
  loadSurvey,
  loadSurveyProgress,
  markSurveyDone,
  prefsFromSearchParams,
  prefsToSearchParams,
  RETAKE_QUIZ_EVENT,
  saveSurvey,
  startSurvey,
  type SurveyProgress,
} from "@/lib/prefs";
import { makeScoreScale } from "@/lib/score";
import type { Preferences, RecommendResponse, ZipResult } from "@/lib/types";
import FilterPanel from "./FilterPanel";
import Legend from "./Legend";
import type { ZipGeo } from "./MapView";
import OnboardingSurvey from "./OnboardingSurvey";
import PresetButtons from "./PresetButtons";
import ZipCard from "./ZipCard";
import ZipDetailPanel from "./ZipDetailPanel";
import { DataNotes, EmptyResult, ErrorRetry, Spinner } from "./states";

// Leaflet needs `window`: never render it on the server (PRD risk mitigation).
const MapView = dynamic(() => import("./MapView"), {
  ssr: false,
  loading: () => (
    <div className="grid h-full w-full place-items-center bg-cream-2 text-sm text-muted">
      <span className="inline-flex items-center gap-2">
        <Spinner /> Loading map…
      </span>
    </div>
  ),
});

type Status = "idle" | "loading" | "ok" | "error";
interface Detail {
  result: ZipResult | null;
  loading: boolean;
  error: string | null;
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return "Unexpected error.";
}

export default function MapPage() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const [geo, setGeo] = useState<ZipGeo | null>(null);
  const [geoError, setGeoError] = useState(false);
  const [prefs, setPrefs] = useState<Preferences>(DEFAULT_PREFS);
  const [status, setStatus] = useState<Status>("idle");
  const [response, setResponse] = useState<RecommendResponse | null>(null);
  const [error, setError] = useState("");
  const [selectedZip, setSelectedZip] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail>({ result: null, loading: false, error: null });
  // null = quiz closed; otherwise where the quiz opens (resumed after a refresh, or step 1).
  const [survey, setSurvey] = useState<SurveyProgress | null>(null);
  // False until the first-load check has run, so a refresh mid-quiz never flashes the map.
  const [checked, setChecked] = useState(false);

  // Live "N matches" while the user adjusts filters (debounced; the latest request wins).
  const [matches, setMatches] = useState<{ matched: number; total: number } | null>(null);
  const [counting, setCounting] = useState(false);
  const countId = useRef(0);
  useEffect(() => {
    const id = ++countId.current;
    setCounting(true);
    const timer = setTimeout(() => {
      matchCount(prefs)
        .then((m) => id === countId.current && setMatches(m))
        .catch(() => id === countId.current && setMatches(null))
        .finally(() => id === countId.current && setCounting(false));
    }, 300);
    return () => clearTimeout(timer);
  }, [prefs]);

  // How many ranked zips to show: the top results plus "more options" from the slider.
  const [showN, setShowN] = useState(5);
  // Wide screens: the top results are cards ON the map. Narrow screens keep them in the panel.
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1100px)");
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  // The collapsible "more options" list at the map's bottom-right, and the height it takes.
  const [moreOpen, setMoreOpen] = useState(true);
  const [moreHeight, setMoreHeight] = useState(0);
  const moreRef = useRef<HTMLDivElement>(null);

  const requestId = useRef(0);
  const detailRequestId = useRef(0);
  const lastRequest = useRef<{ prefs: Preferences; presetId?: string; zip?: string } | null>(null);
  const results = useMemo(() => response?.results ?? [], [response]);
  const others = useMemo(() => response?.others ?? [], [response]);
  const maxShown = results.length + others.length;
  const extra = useMemo(() => others.slice(0, Math.max(0, showN - results.length)), [others, showN, results.length]);
  // Everything drawn on the map and listed in the panel.
  const visible = useMemo(() => [...results, ...extra], [results, extra]);
  const scale = useMemo(() => makeScoreScale(visible.map((r) => r.score)), [visible]);

  useEffect(() => {
    const el = moreRef.current;
    if (!el) {
      setMoreHeight(0);
      return;
    }
    const observer = new ResizeObserver(() => setMoreHeight(el.offsetHeight + 12));
    observer.observe(el);
    return () => observer.disconnect();
  }, [extra.length, moreOpen, selectedZip, wide]);

  // MAP-1: zip boundaries are a static asset, drawn before any API call.
  useEffect(() => {
    fetch("/geo/miami-zctas.geojson")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setGeo)
      .catch(() => setGeoError(true));
  }, []);

  const zipName = useCallback(
    (zip: string) => geo?.features.find((f) => f.properties.zip === zip)?.properties.name ?? zip,
    [geo],
  );

  const syncUrl = (p: Preferences | null, zip?: string | null) => {
    const qs = p ? `?${prefsToSearchParams(p, zip ?? undefined)}` : "";
    window.history.replaceState(null, "", `/${qs}`);
  };

  const apply = useCallback(async (p: Preferences, opts: { presetId?: string; zip?: string } = {}) => {
    const id = ++requestId.current;
    lastRequest.current = { prefs: p, ...opts };
    setStatus("loading");
    setError("");
    setShowN(5);
    setSelectedZip(null);
    setDetail({ result: null, loading: false, error: null });
    try {
      const res = await recommend(p, { presetId: opts.presetId });
      if (id !== requestId.current) return; // a newer Apply superseded this one
      setResponse(res);
      setStatus("ok");
      syncUrl(p, opts.zip);
      if (opts.zip) {
        const hit = [...res.results, ...(res.others ?? [])].find((r) => r.zip === opts.zip);
        setSelectedZip(opts.zip);
        if (hit) setDetail({ result: hit, loading: false, error: null });
        else loadDetail(opts.zip, p);
      }
    } catch (err) {
      if (id !== requestId.current) return;
      setResponse(null);
      setStatus("error");
      setError(errorMessage(err));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadDetail = useCallback(async (zip: string, p: Preferences) => {
    const id = ++detailRequestId.current;
    setDetail({ result: null, loading: true, error: null });
    try {
      const result = await zipDetails(zip, p);
      if (id === detailRequestId.current) setDetail({ result, loading: false, error: null });
    } catch (err) {
      if (id === detailRequestId.current) setDetail({ result: null, loading: false, error: errorMessage(err) });
    }
  }, []);

  // First load: an unfinished quiz always comes first (a refresh resumes it where the user
  // stopped); then URL filters (from "View on map"); otherwise maybe show the quiz.
  useEffect(() => {
    const inProgress = loadSurveyProgress();
    const fromUrl = prefsFromSearchParams(new URLSearchParams(searchParams.toString()));
    if (inProgress) {
      setPrefs(fromUrl ?? loadSurvey() ?? inProgress.prefs);
      setSurvey(inProgress);
    } else if (fromUrl) {
      setPrefs(fromUrl);
      apply(fromUrl, { zip: searchParams.get("zip") ?? undefined });
    } else {
      const saved = loadSurvey();
      if (saved) setPrefs(saved);
      if (!isSurveyDone()) openSurvey(saved ?? DEFAULT_PREFS);
    }
    setChecked(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const openSurvey = useCallback((from: Preferences) => {
    startSurvey(from);
    setSurvey(loadSurveyProgress() ?? { step: 0, prefs: from, pet: from.petFriendly ? "dog" : "none" });
  }, []);

  // "Retake quiz" in the top bar (works from any page; see TopNav).
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  useEffect(() => {
    const onRetake = () => openSurvey(prefsRef.current);
    window.addEventListener(RETAKE_QUIZ_EVENT, onRetake);
    return () => window.removeEventListener(RETAKE_QUIZ_EVENT, onRetake);
  }, [openSurvey]);

  const closeSurvey = () => {
    clearSurveyProgress();
    markSurveyDone();
    setSurvey(null);
  };

  const select = (zip: string) => {
    setSelectedZip(zip);
    const hit = [...results, ...others].find((r) => r.zip === zip);
    if (hit) {
      detailRequestId.current++; // drop any in-flight detail fetch
      setDetail({ result: hit, loading: false, error: null });
    } else {
      loadDetail(zip, (response?.appliedFilters as Preferences | undefined) ?? prefs);
    }
  };

  const pickPreset = (preset: Preset) => {
    setPrefs(preset.prefs);
    apply(preset.prefs, { presetId: preset.id });
  };

  const reset = () => {
    requestId.current++;
    setPrefs(DEFAULT_PREFS);
    setResponse(null);
    setStatus("idle");
    setError("");
    setSelectedZip(null);
    syncUrl(null);
  };

  const finishSurvey = (p: Preferences) => {
    saveSurvey(p);
    closeSurvey();
    setPrefs(p);
    apply(p);
  };

  return (
    // Desktop: exactly the viewport under the nav, so the panel scrolls and the map never grows.
    <div className="flex min-h-0 flex-1 flex-col md:h-[calc(100dvh-3.5rem)] md:flex-none md:flex-row">
      {!checked && <div aria-hidden className="fixed inset-0 z-[2000] bg-cream" />}
      {survey && (
        <OnboardingSurvey
          initial={survey.prefs}
          initialStep={survey.step}
          initialPet={survey.pet}
          onComplete={finishSurvey}
          onSkip={closeSurvey}
          onContinueInChat={(p) => {
            saveSurvey(p);
            closeSurvey();
            router.push("/chat");
          }}
        />
      )}

      {/* Filter panel: left on desktop, stacked above the map on phones */}
      <aside className="space-y-6 border-sand bg-cream p-4 md:w-[380px] md:shrink-0 md:overflow-y-auto md:border-r md:p-5">
        <div>
          <h1 className="font-display text-2xl leading-tight text-ink">Where in Miami fits you?</h1>
          <p className="mt-1 text-sm text-muted">
            <button type="button" onClick={() => openSurvey(prefs)} className="underline underline-offset-2 hover:text-ink">
              Retake the quick quiz
            </button>
          </p>
        </div>

        <PresetButtons onPick={pickPreset} disabled={status === "loading"} />

        <FilterPanel
          prefs={prefs}
          onChange={setPrefs}
          onApply={() => apply(prefs)}
          onReset={reset}
          loading={status === "loading"}
          matches={matches}
          counting={counting}
        />

        <section aria-live="polite" className="space-y-2">
          {status === "loading" && (
            <div className="space-y-2" aria-label="Loading results">
              {[0, 1, 2].map((i) => (
                <div key={i} className="h-16 animate-pulse rounded-xl bg-sand/50" />
              ))}
            </div>
          )}
          {status === "error" && (
            <ErrorRetry
              message={error}
              onRetry={() => lastRequest.current && apply(lastRequest.current.prefs, lastRequest.current)}
            />
          )}
          {status === "ok" && results.length === 0 && <EmptyResult />}
          {status === "ok" && results.length > 0 && (
            <>
              <div className="flex items-baseline justify-between">
                <h2 className="text-xs font-medium uppercase tracking-wide text-muted">Your top {results.length}</h2>
                {response?.meta && (
                  <span className="text-xs text-faint">
                    {response.meta.matched} of {response.meta.zipsScored} zips matched
                  </span>
                )}
              </div>
              <p className="text-xs text-faint">{describePrefs(response?.appliedFilters ?? prefs).join(" · ")}</p>
              {!!response?.meta.drivers?.length && (
                <div className="rounded-lg bg-paper/60 px-3 py-2 text-xs">
                  <span className="text-muted">What shaped these results: </span>
                  <span className="text-ink">{response.meta.drivers.join(" · ")}</span>
                  <p className="mt-1 text-faint">
                    To see different areas, change the vibe, lower transit/walkability, or name a neighborhood in the
                    chatbot.
                  </p>
                </div>
              )}
              <DataNotes warnings={response?.meta.warnings} />

              {wide ? (
                <p className="text-sm text-muted">Your top {results.length} are on the map, beside each zip. Click a card for the full details.</p>
              ) : (
                /* Narrow screens: top results stacked in the panel, already open */
                <ol className="space-y-3">
                  {results.map((r) => (
                    <li key={r.zip}>
                      <ZipCard result={r} variant="open" selected={r.zip === selectedZip} onSelect={select}
                        swatch={scale.color(r.score)} />
                    </li>
                  ))}
                </ol>
              )}

              {/* Explore beyond the top results: real ranks and scores from the engine */}
              {others.length > 0 && (
                <div className="space-y-2 rounded-xl border border-sand bg-paper/60 p-3">
                  <label htmlFor="show-more" className="flex items-baseline justify-between text-sm text-ink">
                    <span className="font-medium">Show more options</span>
                    <span className="text-xs text-muted tabular-nums">
                      top {Math.min(showN, maxShown)} of {response?.meta.matched ?? maxShown} in budget
                    </span>
                  </label>
                  <input
                    id="show-more"
                    type="range"
                    min={results.length}
                    max={maxShown}
                    step={1}
                    value={Math.min(showN, maxShown)}
                    onChange={(e) => {
                      setShowN(Number(e.target.value));
                      setMoreOpen(true);
                    }}
                    className="w-full accent-[var(--color-ink)]"
                  />
                  <p className="text-xs text-faint">
                    Adds the next-best zips to the map{wide ? ", listed at the bottom right" : ""}. Hover or click any
                    zip on the map to see its rank and why.
                  </p>
                  {!wide && extra.length > 0 && (
                    <ol className="space-y-2">
                      {extra.map((r) => (
                        <li key={r.zip}>
                          <ZipCard result={r} selected={r.zip === selectedZip} onSelect={select} swatch={scale.color(r.score)} />
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      </aside>

      <section className="relative min-h-[420px] flex-1 max-md:h-[70vh]">
        {geo ? (
          <MapView
            geo={geo}
            results={visible}
            allScores={response?.allScores}
            selectedZip={selectedZip}
            onSelect={select}
            scale={scale}
            cards={wide && status === "ok" ? results : []}
            bottomRightReserve={wide && extra.length > 0 && !selectedZip ? moreHeight : 0}
          />
        ) : (
          <div className="grid h-full place-items-center bg-cream-2 text-sm text-muted">
            {geoError ? "Couldn't load zip boundaries. Refresh to try again." : "Loading map…"}
          </div>
        )}

        {visible.length > 0 && (
          <div className="pointer-events-none absolute bottom-4 left-3 z-[500]">
            <div className="pointer-events-auto">
              <Legend scale={scale} />
            </div>
          </div>
        )}

        {wide && extra.length > 0 && !selectedZip && (
          <div
            ref={moreRef}
            className="absolute right-3 bottom-3 z-[600] flex max-h-[45%] w-[300px] flex-col overflow-hidden rounded-2xl border border-sand bg-paper/95 shadow-[0_10px_40px_rgba(61,61,61,0.15)] backdrop-blur"
          >
            <button
              type="button"
              onClick={() => setMoreOpen((o) => !o)}
              aria-expanded={moreOpen}
              className="flex items-center justify-between px-4 py-2.5 text-left text-sm"
            >
              <span>
                <span className="font-medium text-ink">More options</span>
                <span className="ml-2 text-xs text-muted">
                  #{results.length + 1}–#{results.length + extra.length}
                </span>
              </span>
              <span className={`text-muted transition ${moreOpen ? "rotate-180" : ""}`} aria-hidden>
                ⌃
              </span>
            </button>
            {moreOpen && (
              <ol className="min-h-0 space-y-2 overflow-y-auto border-t border-sand p-2">
                {extra.map((r) => (
                  <li key={r.zip}>
                    <ZipCard result={r} selected={r.zip === selectedZip} onSelect={select} swatch={scale.color(r.score)} />
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}

        {status === "loading" && (
          <div className="absolute top-3 left-1/2 z-[500] -translate-x-1/2 rounded-full border border-sand bg-paper px-4 py-1.5 text-xs text-muted shadow-sm">
            <span className="inline-flex items-center gap-2">
              <Spinner /> Scoring Miami zips…
            </span>
          </div>
        )}

        {selectedZip && (
          <div className="absolute inset-x-3 bottom-3 z-[600] max-h-[75%] md:inset-x-auto md:top-3 md:right-3 md:bottom-3 md:max-h-none md:w-[380px]">
            <ZipDetailPanel
              zip={selectedZip}
              name={zipName(selectedZip)}
              result={detail.result}
              swatch={detail.result && detail.result.rank > 0 ? scale.color(detail.result.score) : undefined}
              loading={detail.loading}
              error={detail.error}
              onClose={() => setSelectedZip(null)}
              onRetry={() => loadDetail(selectedZip, prefs)}
            />
          </div>
        )}
      </section>
    </div>
  );
}
