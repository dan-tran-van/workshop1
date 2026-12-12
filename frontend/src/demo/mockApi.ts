import type { Analysis, AnalysisHistoryEntry, AnalysisResult, Aspect } from "../types/analysis";
import type { ChatResponse } from "../types/chat";
import type { CompetitiveSet, GapExplanation, GapRow, GapTable } from "../types/market";
import type { ReviewSearchResponse } from "../types/reviewSearch";
import { getDemoAccount, recordReviewsAnalyzed, type DemoAccount } from "./accounts";
import { assertCanAddLocation, assertCanAnalyze, assertMarketComparison, PLAN_LIMITS } from "./quota";

/**
 * In-browser stand-in for the backend, used only while a demo account is signed in.
 * Each demo account gets its own workspace persisted in localStorage.
 */

type DemoReview = {
  id: number;
  restaurant_id: number;
  author_name: string;
  author_uri: string | null;
  rating: number;
  text: string;
  published_at: string;
};

type DemoRestaurant = {
  id: number;
  google_place_id: string;
  name: string;
  address: string | null;
  google_rating: number | null;
  user_rating_count: number | null;
  last_synced_at: string | null;
  updated_at: string | null;
};

type Workspace = {
  nextId: number;
  restaurants: DemoRestaurant[];
  reviews: DemoReview[];
  analyses: Analysis[];
  history: AnalysisHistoryEntry[];
};

export const DEMO_REVIEWS_PER_LOCATION = 40;

const AUTHORS = ["Linh T.", "Marcus B.", "Priya K.", "Jonah W.", "Mai N.", "Sofia R.", "Daniel O.", "Hana S.", "Tom A.", "Grace L."];
const SNIPPETS: Array<{ aspect: string; positive: string; negative: string }> = [
  { aspect: "food", positive: "The food was fresh and full of flavor, easily the best dish we had this month.", negative: "The food came out lukewarm and a bit bland." },
  { aspect: "service", positive: "Our server was warm, attentive and gave great recommendations.", negative: "Service was slow and we had to flag someone down twice." },
  { aspect: "wait_time", positive: "We were seated right away and the kitchen was quick.", negative: "We waited over 40 minutes for a table on Saturday night." },
  { aspect: "hygiene", positive: "Everything was spotless, including the restrooms.", negative: "Our table was sticky and the floor needed a sweep." },
  { aspect: "ambience", positive: "Lovely cozy atmosphere with great music at the right volume.", negative: "It was very loud and hard to have a conversation." },
  { aspect: "price", positive: "Generous portions and fair prices for the quality.", negative: "Felt overpriced for the portion size." },
];

function storageKey(accountId: number): string {
  return `gather-demo-workspace:${accountId}`;
}

function seededRandom(seed: number): () => number {
  let state = seed % 2_147_483_647 || 1;
  return () => {
    state = (state * 16_807) % 2_147_483_647;
    return (state - 1) / 2_147_483_646;
  };
}

function generateReviews(workspace: Workspace, restaurantId: number, count: number): DemoReview[] {
  const random = seededRandom(restaurantId * 97 + count);
  const reviews: DemoReview[] = [];
  for (let index = 0; index < count; index += 1) {
    const first = SNIPPETS[Math.floor(random() * SNIPPETS.length)];
    const second = SNIPPETS[Math.floor(random() * SNIPPETS.length)];
    const rating = Math.max(1, Math.min(5, Math.round(2.6 + random() * 2.6)));
    const positive = rating >= 4;
    const text = positive
      ? `${first.positive} ${second.aspect === first.aspect ? "" : random() > 0.6 ? second.negative : second.positive}`.trim()
      : `${first.negative} ${random() > 0.5 ? second.positive : second.negative}`;
    reviews.push({
      id: workspace.nextId++,
      restaurant_id: restaurantId,
      author_name: AUTHORS[Math.floor(random() * AUTHORS.length)],
      author_uri: null,
      rating,
      text,
      published_at: new Date(Date.now() - (index * 2 + random() * 2) * 86_400_000).toISOString(),
    });
  }
  return reviews;
}

function addRestaurant(workspace: Workspace, input: Partial<DemoRestaurant> & { name: string }): DemoRestaurant {
  const id = workspace.nextId++;
  const now = new Date().toISOString();
  const reviews = generateReviews(workspace, id, DEMO_REVIEWS_PER_LOCATION);
  const average = reviews.reduce((sum, review) => sum + review.rating, 0) / reviews.length;
  const restaurant: DemoRestaurant = {
    id,
    google_place_id: input.google_place_id ?? `demo-place-${id}`,
    name: input.name,
    address: input.address ?? "Demo address",
    google_rating: input.google_rating ?? Math.round(average * 10) / 10,
    user_rating_count: input.user_rating_count ?? reviews.length * 6,
    last_synced_at: now,
    updated_at: now,
  };
  workspace.restaurants.push(restaurant);
  workspace.reviews.push(...reviews);
  return restaurant;
}

function loadWorkspace(account: DemoAccount): Workspace {
  try {
    const raw = window.localStorage.getItem(storageKey(account.id));
    if (raw) return JSON.parse(raw) as Workspace;
  } catch {
    // fall through to a fresh workspace
  }
  const workspace: Workspace = { nextId: 1, restaurants: [], reviews: [], analyses: [], history: [] };
  addRestaurant(workspace, { name: account.restaurantName, address: "Your first location" });
  saveWorkspace(account, workspace);
  return workspace;
}

function saveWorkspace(account: DemoAccount, workspace: Workspace): void {
  try {
    window.localStorage.setItem(storageKey(account.id), JSON.stringify(workspace));
  } catch {
    // ignore storage failures in demo mode
  }
}

function restaurantSummary(workspace: Workspace, restaurant: DemoRestaurant) {
  return { ...restaurant, review_count: workspace.reviews.filter((review) => review.restaurant_id === restaurant.id).length };
}

function findRestaurant(workspace: Workspace, id: number): DemoRestaurant {
  const restaurant = workspace.restaurants.find((item) => item.id === id);
  if (!restaurant) throw new Error("Restaurant not found.");
  return restaurant;
}

function sentimentFor(score: number): string {
  if (score >= 4) return "positive";
  if (score >= 3) return "mixed";
  return "negative";
}

function buildAnalysis(workspace: Workspace, restaurant: DemoRestaurant): Analysis {
  const reviews = workspace.reviews.filter((review) => review.restaurant_id === restaurant.id);
  const aspects: Aspect[] = SNIPPETS.map(({ aspect, positive, negative }) => {
    const pos = reviews.filter((review) => review.text.includes(positive));
    const neg = reviews.filter((review) => review.text.includes(negative));
    const mentions = pos.length + neg.length;
    const score = mentions ? Math.round(((pos.length * 4.7 + neg.length * 2.1) / mentions) * 10) / 10 : 3.5;
    return {
      aspect,
      sentiment: sentimentFor(score),
      score,
      summary: mentions ? `${pos.length} guests praised ${aspect.replace("_", " ")} while ${neg.length} raised concerns.` : "Not mentioned often.",
      highlights: [...pos.slice(0, 1), ...neg.slice(0, 1)].map((review) => review.text.split(".")[0]),
      mentions_count: mentions,
    };
  });
  const sorted = [...aspects].sort((a, b) => (a.score ?? 0) - (b.score ?? 0));
  const average = reviews.reduce((sum, review) => sum + review.rating, 0) / Math.max(1, reviews.length);
  const overall = sentimentFor(average);
  const result: AnalysisResult = {
    overall_sentiment: overall,
    summary: `Across ${reviews.length} recent reviews, guests are ${overall} overall. ${sorted[sorted.length - 1].aspect.replace("_", " ")} is your strongest area, while ${sorted[0].aspect.replace("_", " ")} needs the most attention.`,
    estimated_rating_trend: average >= 4 ? "improving" : "stable",
    aspect_breakdown: aspects,
    prioritized_improvements: sorted.slice(0, 2).map((aspect, index) => ({
      priority: index === 0 ? "high" : "medium",
      aspect: aspect.aspect,
      issue: `Guests mention problems with ${aspect.aspect.replace("_", " ")}.`,
      recommended_action: `Review ${aspect.aspect.replace("_", " ")} during peak hours and brief the team on quick fixes.`,
      expected_impact: "Fewer negative reviews within a month.",
    })),
    strengths_to_keep: sorted.slice(-2).reverse().map((aspect) => ({
      aspect: aspect.aspect,
      strength: `Guests consistently praise your ${aspect.aspect.replace("_", " ")}.`,
      marketing_tip: `Feature your ${aspect.aspect.replace("_", " ")} in social posts.`,
    })),
  };
  const now = new Date().toISOString();
  return {
    id: workspace.nextId++,
    restaurant_id: restaurant.id,
    overall_sentiment: overall,
    result_json: result,
    review_count: reviews.length,
    last_review_at: reviews[0]?.published_at ?? null,
    model: "demo-heuristic",
    created_at: now,
  };
}

function latestAnalysis(workspace: Workspace, restaurantId: number): Analysis | null {
  const items = workspace.analyses.filter((item) => item.restaurant_id === restaurantId);
  return items[items.length - 1] ?? null;
}

function parseBody(init?: RequestInit): Record<string, unknown> {
  if (typeof init?.body !== "string") return {};
  try {
    return JSON.parse(init.body) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function competitorData(workspace: Workspace, restaurant: DemoRestaurant): { set: CompetitiveSet; gap: GapTable } {
  const names = ["Saffron Table", "Harbor Grill", "Little Basil"];
  const now = new Date().toISOString();
  const competitors = names.map((name, index) => ({
    restaurant_id: 800_000 + index,
    name,
    address: "Nearby",
    google_rating: 4.1 + index * 0.2,
    user_rating_count: 180 + index * 40,
    collected_review_count: 60,
    distance_m: 300 + index * 250,
    cuisine: null,
    price_level: 2,
    source: "SUGGESTED" as const,
    scorable: true,
    reasons: ["Similar price level", "Within 1 km"],
  }));
  const analysis = latestAnalysis(workspace, restaurant.id) ?? buildAnalysis({ ...workspace, nextId: 0 }, restaurant);
  const rows: GapRow[] = analysis.result_json.aspect_breakdown.map((aspect, index) => {
    const own = aspect.score ?? 3.5;
    const avg = Math.round((3.6 + (index % 3) * 0.3) * 10) / 10;
    const gap = Math.round((own - avg) * 10) / 10;
    return {
      aspect: aspect.aspect,
      own_score: own,
      own_mentions: aspect.mentions_count ?? 0,
      competitor_avg: avg,
      competitors_scored: 3,
      leader: { restaurant_id: competitors[index % 3].restaurant_id, name: competitors[index % 3].name, score: avg + 0.4 },
      gap_vs_avg: gap,
      gap_vs_leader: Math.round((gap - 0.4) * 10) / 10,
      status: gap > 0.3 ? "KEEP" : gap < -0.3 ? "LEARN" : "ATTACK",
      insufficient_reason: null,
    };
  });
  return {
    set: {
      restaurant_id: restaurant.id,
      generated_at: now,
      competitors,
      dismissed: [],
      matching_count: competitors.length,
      scored_competitor_count: competitors.length,
      min_suggestions: 3,
      max_suggestions: 10,
      can_edit: false,
      notice: "Demo workspace: competitors are sample data.",
      data_limitations: [],
    },
    gap: { restaurant_id: restaurant.id, generated_at: now, min_reviews_per_criterion: 3, tie_margin: 0.3, weak_competitor_avg: 3.5, competitors_considered: 3, rows },
  };
}

/** Number of locations in a demo account's workspace (independent of any search filter). */
export function countDemoLocations(accountId: number): number {
  const account = getDemoAccount(accountId);
  return account ? loadWorkspace(account).restaurants.length : 0;
}

export function demoAuthUser(account: DemoAccount, workspaceRestaurantIds: number[] = []) {
  return {
    id: account.id,
    email: account.email,
    full_name: account.fullName,
    role: "OWNER" as const,
    is_active: true,
    restaurant_ids: workspaceRestaurantIds,
  };
}

/** Handles a dashboard API call for a signed-in demo account. */
export async function demoRequest<T>(accountId: number, path: string, init?: RequestInit): Promise<T> {
  await new Promise((resolve) => window.setTimeout(resolve, 120));
  const account = getDemoAccount(accountId);
  if (!account) throw new Error("Your demo session has expired. Please sign in again.");
  const workspace = loadWorkspace(account);
  const method = (init?.method ?? "GET").toUpperCase();
  const url = new URL(path, "http://demo.local");
  const parts = url.pathname.split("/").filter(Boolean);
  const respond = (value: unknown): T => {
    saveWorkspace(account, workspace);
    return value as T;
  };

  if (url.pathname === "/health") return respond({ status: "ok" });
  if (url.pathname === "/auth/me") return respond(demoAuthUser(account, workspace.restaurants.map((item) => item.id)));
  if (url.pathname === "/auth/me/analysis-history") return respond([...workspace.history].reverse());

  if (url.pathname === "/restaurants" && method === "GET") {
    const query = (url.searchParams.get("q") ?? "").toLowerCase();
    return respond(workspace.restaurants
      .filter((item) => !query || item.name.toLowerCase().includes(query) || (item.address ?? "").toLowerCase().includes(query))
      .map((item) => restaurantSummary(workspace, item)));
  }
  if (url.pathname === "/restaurants" && method === "POST") {
    assertCanAddLocation(account, workspace.restaurants.length);
    const body = parseBody(init);
    const created = addRestaurant(workspace, {
      name: String(body.name ?? "New location"),
      google_place_id: typeof body.google_place_id === "string" ? body.google_place_id : undefined,
      address: typeof body.address === "string" ? body.address : null,
      google_rating: typeof body.google_rating === "number" ? body.google_rating : null,
      user_rating_count: typeof body.user_rating_count === "number" ? body.user_rating_count : null,
    });
    return respond(restaurantSummary(workspace, created));
  }

  if (parts[0] === "restaurants" && parts[1]) {
    const restaurant = findRestaurant(workspace, Number(parts[1]));
    const sub = parts.slice(2).join("/");
    if (sub === "" && method === "GET") {
      const reviews = workspace.reviews.filter((review) => review.restaurant_id === restaurant.id);
      return respond({ ...restaurantSummary(workspace, restaurant), reviews, latest_analysis: latestAnalysis(workspace, restaurant.id) });
    }
    if (sub === "analyze" && method === "POST") {
      const existing = latestAnalysis(workspace, restaurant.id);
      if (existing && parseBody(init).force_refresh !== true) return respond(existing);
      const reviewCount = workspace.reviews.filter((review) => review.restaurant_id === restaurant.id).length;
      assertCanAnalyze(account, reviewCount);
      const analysis = buildAnalysis(workspace, restaurant);
      workspace.analyses.push(analysis);
      workspace.history.push({ id: workspace.nextId++, created_at: analysis.created_at, analysis });
      recordReviewsAnalyzed(account.id, reviewCount);
      return respond(analysis);
    }
    if (sub === "chat" && method === "POST") {
      const reviews = workspace.reviews.filter((review) => review.restaurant_id === restaurant.id).slice(0, 3);
      const response: ChatResponse = {
        answer: `This is the demo workspace, so answers are sample text. Recent guests at ${restaurant.name} mostly talk about food and service.`,
        sources: reviews.map((review) => ({ review_id: review.id, author_name: review.author_name, rating: review.rating, text: review.text, published_at: review.published_at })),
        analysis_id: latestAnalysis(workspace, restaurant.id)?.id ?? null,
        retrieval_mode: "recent",
        model: "demo",
      };
      return respond(response);
    }
    if (sub.startsWith("competitors")) {
      assertMarketComparison(account);
      const { set, gap } = competitorData(workspace, restaurant);
      if (sub === "competitors" && method === "GET") return respond(set);
      if (sub === "competitors/gap") return respond(gap);
      if (sub.startsWith("competitors/candidates")) return respond([]);
      const explain = sub.match(/^competitors\/gap\/([^/]+)\/explain$/);
      if (explain) {
        const aspect = decodeURIComponent(explain[1]);
        const row = gap.rows.find((item) => item.aspect === aspect);
        const explanation: GapExplanation = {
          aspect,
          status: row?.status ?? "INSUFFICIENT_DATA",
          explanation: `Sample explanation: guests compare your ${aspect.replace("_", " ")} with nearby restaurants.`,
          evidence: [],
          model: "demo",
        };
        return respond(explanation);
      }
      throw new Error("Editing the competitive set isn't available in the demo workspace.");
    }
    if (sub.endsWith("/tts")) throw new Error("Read aloud isn't available in the demo workspace.");
  }

  if (url.pathname === "/reviews/search") {
    const query = (url.searchParams.get("q") ?? "").toLowerCase();
    const scope = url.searchParams.get("restaurant_id");
    const semantic = PLAN_LIMITS[account.planId].semanticSearch;
    const words = query.split(/\s+/).filter(Boolean);
    const results = workspace.reviews
      .filter((review) => !scope || String(review.restaurant_id) === scope)
      .map((review) => {
        const text = review.text.toLowerCase();
        const hits = words.filter((word) => text.includes(word)).length;
        return { review, similarity: words.length ? hits / words.length : 0 };
      })
      .filter((item) => (semantic ? item.similarity > 0 : item.similarity === 1))
      .sort((a, b) => b.similarity - a.similarity)
      .slice(0, Number(url.searchParams.get("limit") ?? 25))
      .map(({ review, similarity }) => ({
        ...review,
        restaurant_name: findRestaurant(workspace, review.restaurant_id).name,
        similarity: semantic ? Math.round((0.55 + similarity * 0.4) * 100) / 100 : null,
        match_type: semantic ? "semantic" as const : "keyword" as const,
      }));
    const response: ReviewSearchResponse = { query, mode: semantic ? "semantic" : "keyword_fallback", model: semantic ? "demo-embeddings" : null, results };
    return respond(response);
  }

  throw new Error("This action isn't available in the demo workspace.");
}
