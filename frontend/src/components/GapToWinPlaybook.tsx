import { useEffect, useRef, useState } from "react";
import { CircleHelp, Image as ImageIcon, Info, LoaderCircle, Megaphone, Sparkles, Target } from "lucide-react";
import type { Playbook, PlaybookChannel, PlaybookTone } from "../types/market";

type RequestFn = <T>(path: string, init?: RequestInit) => Promise<T>;
type RequestBlobFn = (path: string, init?: RequestInit) => Promise<Blob>;

const TONES: { value: PlaybookTone; label: string }[] = [
  { value: "hospitality", label: "Hospitality" },
  { value: "celebratory", label: "Celebratory" },
  { value: "storytelling", label: "Storytelling" },
  { value: "value_focused", label: "Value focused" },
  { value: "playful", label: "Playful" },
  { value: "confident", label: "Confident" },
];

const CHANNEL_LABELS: Record<PlaybookChannel, string> = {
  GOOGLE_POST: "Google post",
  SOCIAL_CAPTION: "Social caption",
  MENU_CALLOUT: "Menu callout",
};

const DIRECTION_IDEAS = [
  "Friday date night for couples",
  "Family weekend lunch",
  "Rainy day comfort food",
  "After-work happy hour",
];

function label(value: string) {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function GapToWinPlaybook({ restaurantId, request, requestBlob }: {
  restaurantId: number;
  request: RequestFn;
  requestBlob: RequestBlobFn;
}) {
  const [tone, setTone] = useState<PlaybookTone>("hospitality");
  const [windowDays, setWindowDays] = useState(60);
  const [customPrompt, setCustomPrompt] = useState("");
  const [playbook, setPlaybook] = useState<Playbook | null>(null);
  const [applied, setApplied] = useState<{ tone: PlaybookTone; windowDays: number; customPrompt: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [images, setImages] = useState<Record<number, string>>({});
  const [imageBusy, setImageBusy] = useState<number | null>(null);
  const [imageError, setImageError] = useState("");
  const imagesRef = useRef<Record<number, string>>({});
  imagesRef.current = images;

  function revokeImages() {
    Object.values(imagesRef.current).forEach((url) => URL.revokeObjectURL(url));
  }

  // Reset when the restaurant changes; free object URLs on unmount.
  useEffect(() => {
    revokeImages();
    setPlaybook(null);
    setApplied(null);
    setImages({});
    setError("");
    setImageError("");
  }, [restaurantId]);
  useEffect(() => revokeImages, []);

  const trimmedPrompt = customPrompt.trim();
  const stale = playbook !== null && applied !== null && (
    applied.tone !== tone || applied.windowDays !== windowDays || applied.customPrompt !== trimmedPrompt
  );

  async function generate(forceRefresh: boolean) {
    const requested = { tone, windowDays, customPrompt: trimmedPrompt };
    setLoading(true);
    setError("");
    setImageError("");
    try {
      const result = await request<Playbook>(`/restaurants/${restaurantId}/competitors/playbook`, {
        method: "POST",
        body: JSON.stringify({
          window_days: windowDays,
          force_refresh: forceRefresh,
          tone,
          custom_prompt: trimmedPrompt || null,
        }),
      });
      revokeImages();
      setImages({});
      setPlaybook(result);
      setApplied(requested);
    } catch (failure) {
      setPlaybook(null);
      setApplied(null);
      setError(failure instanceof Error ? failure.message : "Unable to generate the playbook.");
    } finally {
      setLoading(false);
    }
  }

  async function generateVisual(index: number, aspectRatio: "1:1" | "16:9") {
    const asset = playbook?.marketing_assets[index];
    if (!asset) return;
    setImageBusy(index);
    setImageError("");
    try {
      const blob = await requestBlob(`/restaurants/${restaurantId}/competitors/playbook/media`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          channel: asset.channel === "GOOGLE_POST" ? "GOOGLE_POST" : "SOCIAL_CAPTION",
          headline: asset.headline.slice(0, 120),
          overlay_text: asset.overlay_text.slice(0, 80),
          image_prompt: asset.image_prompt.slice(0, 1000),
          aspect_ratio: aspectRatio,
          tone,
          custom_prompt: trimmedPrompt.slice(0, 300) || null,
        }),
      });
      const url = URL.createObjectURL(blob);
      setImages((current) => {
        if (current[index]) URL.revokeObjectURL(current[index]);
        return { ...current, [index]: url };
      });
    } catch (failure) {
      setImageError(failure instanceof Error ? failure.message : "Unable to generate the visual.");
    } finally {
      setImageBusy(null);
    }
  }

  const evidenceById = new Map((playbook?.evidence ?? []).map((item) => [item.review_id, item]));

  return (
    <section className="panel market-panel playbook-panel" aria-labelledby="playbook-title" data-testid="playbook-panel">
      <div className="panel-heading">
        <div>
          <h2 id="playbook-title">Gap-to-Win Playbook</h2>
          <p>Turn rival weaknesses into operational moves and ready-to-post copy, grounded in real reviews.</p>
        </div>
      </div>

      <form className="playbook-controls" onSubmit={(event) => { event.preventDefault(); if (!loading) void generate(false); }}>
        <label className="comparison-picker">
          <span className="comparison-picker-label">Tone</span>
          <select className="comparison-select" aria-label="Playbook tone" value={tone} onChange={(event) => setTone(event.target.value as PlaybookTone)}>
            {TONES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
        </label>
        <label className="comparison-picker">
          <span className="comparison-picker-label">Window</span>
          <select className="comparison-select" aria-label="Playbook window" value={windowDays} onChange={(event) => setWindowDays(Number(event.target.value))}>
            {[30, 60, 90, 180].map((days) => <option key={days} value={days}>Last {days} days</option>)}
          </select>
        </label>
        <label className="comparison-picker playbook-prompt">
          <span className="comparison-picker-label">Creative direction (optional)</span>
          <input className="comparison-select" aria-label="Custom prompt" maxLength={300} value={customPrompt} onChange={(event) => setCustomPrompt(event.target.value)} placeholder="e.g. Friday night, family dinner theme" />
        </label>
        <button type="submit" className="button button-primary" disabled={loading}>
          {loading ? <LoaderCircle size={15} className="spin" /> : <Sparkles size={15} />} {stale ? "Apply changes" : "Generate Playbook"}
        </button>
        {playbook && !stale && (
          <button type="button" className="button button-secondary" disabled={loading} onClick={() => void generate(true)}>Regenerate</button>
        )}
      </form>
      <div className="playbook-ideas" aria-label="Creative direction ideas">
        <span className="muted">Ideas:</span>
        {DIRECTION_IDEAS.map((idea) => (
          <button key={idea} type="button" className={`playbook-idea${trimmedPrompt === idea ? " active" : ""}`} onClick={() => setCustomPrompt(idea)}>{idea}</button>
        ))}
        <span className="muted playbook-hint">Shapes the marketing copy, operational moves and generated visuals.</span>
      </div>
      {stale && (
        <div className="playbook-stale" role="status" data-testid="playbook-stale">
          <Info size={14} /><span>Tone, window or creative direction changed. Apply changes to update the playbook; visuals already use the new direction.</span>
        </div>
      )}

      {error && <div className="error-banner market-banner"><CircleHelp size={16} /><span>{error}</span></div>}
      {loading && <div className="loading-state"><LoaderCircle size={16} className="spin" /><span>Building the playbook from guest reviews...</span></div>}

      {playbook && !loading && (
        <div className="playbook-body">
          <p className="muted gap-model">
            {playbook.cached ? "Cached result · " : ""}
            Source: {playbook.model.startsWith("heuristic") ? "rule-based summary of collected reviews" : `AI (${playbook.model}) grounded in the quoted reviews`}
          </p>
          <p className="playbook-applied" data-testid="playbook-applied">
            <span className="market-source">Tone: {TONES.find((item) => item.value === (playbook.tone ?? applied?.tone))?.label ?? "Hospitality"}</span>
            <span className="market-source">Direction: {(playbook.custom_prompt ?? applied?.customPrompt) ? `“${playbook.custom_prompt ?? applied?.customPrompt}”` : "none"}</span>
          </p>

          <h3 className="playbook-heading"><Target size={14} /> Rival weaknesses</h3>
          {playbook.rival_weaknesses.length ? (
            <ul className="playbook-list">
              {playbook.rival_weaknesses.map((item) => (
                <li key={`${item.competitor_id}-${item.aspect}`} className="playbook-card">
                  <strong>{item.competitor_name} · {label(item.aspect)}</strong>
                  <span className="muted">Score gap {item.score_gap > 0 ? "+" : ""}{item.score_gap.toFixed(1)}{item.shift_or_dish_pattern ? ` · ${item.shift_or_dish_pattern}` : ""}</span>
                  <p>{item.summary}</p>
                  <ul className="gap-evidence">
                    {item.cited_review_ids.map((id) => evidenceById.get(id)).filter((quote) => quote !== undefined).map((quote) => (
                      <li key={quote.review_id}>
                        <span className="gap-evidence-source">{quote.restaurant_name} · {quote.rating.toFixed(1)}★</span>
                        <q>{quote.text}</q>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          ) : <p className="empty-inline">No rival weaknesses found in this window.</p>}

          <h3 className="playbook-heading"><Info size={14} /> Operational moves</h3>
          {playbook.operational_moves.length ? (
            <ul className="playbook-list">
              {playbook.operational_moves.map((move) => (
                <li key={move.title} className="playbook-card">
                  <strong>{move.title}</strong>
                  <span className="muted">Target: {label(move.target_aspect)}</span>
                  <p>{move.action}</p>
                  <p className="muted">Expected impact: {move.expected_impact}</p>
                </li>
              ))}
            </ul>
          ) : <p className="empty-inline">No operational moves suggested.</p>}

          <h3 className="playbook-heading"><Megaphone size={14} /> Marketing copy</h3>
          {playbook.marketing_assets.length ? (
            <ul className="playbook-list">
              {playbook.marketing_assets.map((asset, index) => (
                <li key={`${asset.channel}-${index}`} className="playbook-card" data-testid="playbook-asset">
                  <span className="market-source">{CHANNEL_LABELS[asset.channel]}</span>
                  <strong>{asset.headline}</strong>
                  <p>{asset.body}</p>
                  <p className="muted">Overlay text: “{asset.overlay_text}”</p>
                  {images[index] && <img className="playbook-image" src={images[index]} alt={`Visual for ${asset.headline}`} />}
                  <div className="table-row-actions">
                    <button type="button" className="button button-secondary" disabled={imageBusy !== null} onClick={() => void generateVisual(index, "1:1")}>
                      {imageBusy === index ? <LoaderCircle size={14} className="spin" /> : <ImageIcon size={14} />} Generate visual (1:1)
                    </button>
                    <button type="button" className="button button-secondary" disabled={imageBusy !== null} onClick={() => void generateVisual(index, "16:9")}>16:9</button>
                    <button type="button" className="text-button" onClick={() => void navigator.clipboard?.writeText(`${asset.headline}\n\n${asset.body}`)}>Copy text</button>
                  </div>
                </li>
              ))}
            </ul>
          ) : <p className="empty-inline">No marketing copy generated.</p>}
          {imageError && <div className="error-banner"><CircleHelp size={16} /><span>{imageError}</span></div>}
        </div>
      )}
    </section>
  );
}
