// Shared contract (PRD "API and MCP tool contracts"). Mirrored in api/_lib/models.py —
// change both together and tell the other person.

export type HousingType = "apartment" | "house" | "condo" | "any";
/** 0 = studio, 3 = 3+ */
export type Bedrooms = 0 | 1 | 2 | 3;
export type Vibe = 1 | 2 | 3 | 4 | 5;
export type Match = "yes" | "partial" | "no";

export interface Weights {
  safety: number;
  transit: number;
  schools: number;
  amenities: number;
}

export interface Preferences {
  budgetMax: number;
  housingType: HousingType;
  bedrooms: Bedrooms;
  petFriendly: boolean;
  vibe: Vibe;
  weights: Weights;
  topN: number;
  /** Optional context from the onboarding survey (not part of the PRD's core filters). */
  householdSize?: number;
  bathrooms?: number;
  /** Neighborhood names to be close to, e.g. ["Coconut Grove"] (up to 3). */
  near?: string[];
}

export interface ScoreEntry {
  rank: number;
  score: number;
}

export interface ZipFeature {
  key: string;
  label: string;
  value: number | string | null;
  unit?: string | null;
  match: Match;
  contribution: number;
}

export interface ZipResult {
  zip: string;
  neighborhood: string;
  rank: number;
  score: number;
  centroid: [number, number] | null;
  features: ZipFeature[];
  reason: string;
}

export interface Meta {
  zipsScored: number;
  matched: number;
  /** What the engine ranked on, e.g. "Transit · nice to have", "Rent for a 2-bedroom". */
  drivers?: string[];
  /** The engine's caveats for this search (rent basis, proxies, demo text). */
  warnings?: string[];
}

export interface RecommendResponse {
  results: ZipResult[];
  appliedFilters: Partial<Preferences>;
  meta: Meta;
  /** In-budget zips ranked after the top results (ranks 6..25), with data and reasons. */
  others?: ZipResult[];
  /** Rank and score of every in-budget zip (for map tooltips). Missing = over budget / unscored. */
  allScores?: Record<string, ScoreEntry>;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatResponse {
  reply: string;
  understoodFilters: Partial<Preferences>;
  results: ZipResult[];
  meta?: Meta;
  /** "llm" when Groq handled this turn, otherwise the rule-based / template fallback. */
  parsedBy?: string | null;
  writtenBy?: string | null;
}
