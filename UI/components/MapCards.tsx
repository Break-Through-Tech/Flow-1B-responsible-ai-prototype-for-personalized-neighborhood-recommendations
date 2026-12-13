"use client";

// Cards for the top results, drawn ON the map beside their zips (inside MapContainer).
//
// Layout: cards sit in two columns along the map's left and right edges, each card on the side
// of its zip and at the height of its zip, then nudged apart so no two cards overlap. A thin
// leader line joins each card to its zip's marker. Positions are recomputed on pan/zoom/resize.
// When the detail panel is open on the right, every card moves to the left column.

import L from "leaflet";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useMap } from "react-leaflet";
import { formatUsd, medianRent } from "@/lib/prefs";
import type { ScoreScale } from "@/lib/score";
import type { ZipResult } from "@/lib/types";

export const CARD_W = 232;
const CARD_H = 112;
const GAP = 8;
const EDGE = 12;
const BOTTOM_RESERVE_LEFT = 92; // the colour legend sits bottom-left

/** On a narrow map, one column of cards (if they all fit) leaves more room to zoom in on the zips. */
export function fitsOneColumn(width: number, height: number, count: number): boolean {
  return width < 1100 && count * (CARD_H + GAP) <= height - BOTTOM_RESERVE_LEFT - EDGE;
}

/** The first concrete reason ("it is in Coconut Grove", "14% commute by bus or rail ..."). */
export function shortReason(reason?: string | null): string {
  if (!reason) return "";
  const sentence =
    reason.split(/(?<=\.)\s+/).find((s) => s.startsWith("For what you asked") || s.startsWith("Why it scores")) ??
    reason.split(/(?<=\.)\s+/)[0];
  const body = sentence.replace(/^(For what you asked|Why it scores here):\s*/, "");
  const first = body.split(";")[0].replace(/\.$/, "");
  return first.charAt(0).toUpperCase() + first.slice(1);
}

interface Placed {
  result: ZipResult;
  side: "left" | "right";
  x: number;
  y: number;
  anchor: L.Point;
}

/** Stack cards in one column: keep each near its zip's height, never overlapping. */
function stack(items: { y: number }[], top: number, bottom: number): number[] {
  const ys = items.map((it) => Math.min(Math.max(it.y - CARD_H / 2, top), bottom - CARD_H));
  for (let i = 1; i < ys.length; i++) ys[i] = Math.max(ys[i], ys[i - 1] + CARD_H + GAP); // push down
  if (ys.length && ys[ys.length - 1] > bottom - CARD_H) {
    ys[ys.length - 1] = bottom - CARD_H; // then push back up from the bottom
    for (let i = ys.length - 2; i >= 0; i--) ys[i] = Math.min(ys[i], ys[i + 1] - CARD_H - GAP);
  }
  return ys.map((y) => Math.max(y, top));
}

interface Props {
  results: ZipResult[];
  centroids: Map<string, [number, number]>;
  selectedZip: string | null;
  onSelect: (zip: string) => void;
  scale: ScoreScale;
  /** Space taken at the bottom-right by the "more options" list, so cards avoid it. */
  bottomRightReserve: number;
}

export default function MapCards({ results, centroids, selectedZip, onSelect, scale, bottomRightReserve }: Props) {
  const map = useMap();
  const [placed, setPlaced] = useState<Placed[]>([]);
  const [size, setSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const layerRef = useRef<HTMLDivElement>(null);

  const layout = useCallback(() => {
    const { x: w, y: h } = map.getSize();
    setSize({ w, h });
    const points = results
      .map((result) => {
        const c = centroids.get(result.zip);
        return c ? { result, anchor: map.latLngToContainerPoint(c) } : null;
      })
      .filter((p): p is { result: ZipResult; anchor: L.Point } => p !== null);

    // Side: the half of the map the zip is in; everything left while the detail panel is open;
    // everything right on a narrow map where one column fits (more room to zoom in).
    const allLeft = selectedZip !== null;
    const allRight = !allLeft && fitsOneColumn(w, h - bottomRightReserve, points.length);
    let left = points.filter((p) => allLeft || (!allRight && p.anchor.x < w / 2));
    let right = points.filter((p) => !allLeft && (allRight || p.anchor.x >= w / 2));
    // Balance the columns so neither runs out of height (move the zips nearest the middle).
    const byCentre = (a: { anchor: L.Point }, b: { anchor: L.Point }) =>
      Math.abs(a.anchor.x - w / 2) - Math.abs(b.anchor.x - w / 2);
    while (!allLeft && !allRight && left.length > right.length + 1) {
      const mover = [...left].sort(byCentre)[0];
      left = left.filter((p) => p !== mover);
      right = [...right, mover];
    }
    while (!allLeft && !allRight && right.length > left.length + 1) {
      const mover = [...right].sort(byCentre)[0];
      right = right.filter((p) => p !== mover);
      left = [...left, mover];
    }

    const column = (items: typeof points, side: "left" | "right", bottom: number): Placed[] => {
      const sorted = [...items].sort((a, b) => a.anchor.y - b.anchor.y);
      const ys = stack(sorted.map((p) => ({ y: p.anchor.y })), EDGE, bottom);
      return sorted.map((p, i) => ({
        result: p.result,
        side,
        x: side === "left" ? EDGE : w - CARD_W - EDGE,
        y: ys[i],
        anchor: p.anchor,
      }));
    };
    setPlaced([
      ...column(left, "left", h - BOTTOM_RESERVE_LEFT),
      ...column(right, "right", h - Math.max(EDGE, bottomRightReserve + EDGE)),
    ]);
  }, [map, results, centroids, selectedZip, bottomRightReserve]);

  useLayoutEffect(() => {
    layout();
  }, [layout]);

  useEffect(() => {
    map.on("move zoom resize", layout);
    return () => {
      map.off("move zoom resize", layout);
    };
  }, [map, layout]);

  // Clicks, drags and wheel scrolls on a card must not pan or zoom the map underneath.
  useEffect(() => {
    if (!layerRef.current) return;
    L.DomEvent.disableClickPropagation(layerRef.current);
    L.DomEvent.disableScrollPropagation(layerRef.current);
  }, []);

  return (
    <div ref={layerRef} className="pointer-events-none absolute inset-0 z-[450]">
      <svg className="absolute inset-0" width={size.w} height={size.h} aria-hidden>
        {placed.map((p) => {
          const x2 = p.side === "left" ? p.x + CARD_W : p.x;
          const y2 = p.y + CARD_H / 2;
          const on = p.result.zip === selectedZip;
          return (
            <g key={p.result.zip}>
              <line x1={p.anchor.x} y1={p.anchor.y} x2={x2} y2={y2} stroke={on ? "#a75f48" : "#3d3d3d"}
                strokeOpacity={on ? 0.9 : 0.45} strokeWidth={on ? 2 : 1.25} strokeDasharray={on ? undefined : "4 3"} />
              <circle cx={x2} cy={y2} r={3} fill={on ? "#a75f48" : "#3d3d3d"} fillOpacity={0.6} />
            </g>
          );
        })}
      </svg>
      {placed.map((p) => {
        const r = p.result;
        const rent = medianRent(r.features);
        const on = r.zip === selectedZip;
        return (
          <button
            key={r.zip}
            type="button"
            onClick={() => onSelect(r.zip)}
            aria-pressed={on}
            aria-label={`#${r.rank} ${r.zip} ${r.neighborhood}, score ${Math.round(r.score)}. Show details`}
            className={`pointer-events-auto absolute flex flex-col overflow-hidden rounded-xl border bg-paper/95 p-2.5 text-left shadow-[0_6px_24px_rgba(61,61,61,0.14)] backdrop-blur transition ${
              on
                ? "border-clay ring-2 ring-clay/30"
                : r.rank === 1
                  ? "border-[var(--color-top)] ring-2 ring-[var(--color-top)]/25 hover:border-ink"
                  : "border-sand hover:border-ink"
            }`}
            style={{ left: p.x, top: p.y, width: CARD_W, height: CARD_H }}
          >
            <span className="flex items-center gap-2">
              <span
                className={`grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-semibold text-paper ${
                  r.rank === 1 ? "bg-[var(--color-top)]" : "bg-ink"
                }`}
              >
                {r.rank}
              </span>
              <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink">{r.neighborhood || r.zip}</span>
              <span className="font-display text-lg leading-none text-ink">{Math.round(r.score)}</span>
            </span>
            <span className="mt-0.5 pl-8 text-xs text-muted">
              {r.zip}
              {rent !== null && <> · Rent ~{formatUsd(rent)}/mo</>}
            </span>
            <span className="mt-1 line-clamp-2 text-xs leading-snug text-ink/85">{shortReason(r.reason)}</span>
          </button>
        );
      })}
    </div>
  );
}
