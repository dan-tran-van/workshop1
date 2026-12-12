import { AlertTriangle, LoaderCircle, Star } from "lucide-react";
import type { BadReviewNotification } from "../types/notifications";

const RECENT_MS = 7 * 86_400_000;

function alertTimestamp(notification: BadReviewNotification) {
  return notification.sent_at ?? notification.created_at;
}

function isRecent(notification: BadReviewNotification, now = Date.now()) {
  return now - new Date(alertTimestamp(notification)).getTime() <= RECENT_MS;
}

function truncateText(value: string, maxLength: number) {
  const trimmed = value.trim();
  if (trimmed.length <= maxLength) return trimmed;
  return `${trimmed.slice(0, maxLength - 1).trimEnd()}…`;
}

function restaurantLabel(restaurants: { id: number; name: string }[], restaurantId: number) {
  return restaurants.find((item) => item.id === restaurantId)?.name ?? `Restaurant #${restaurantId}`;
}

type SharedProps = {
  notifications: BadReviewNotification[];
  loading: boolean;
  error: string;
  formatRelativeTime: (value: string | null | undefined) => string;
};

export function BadReviewAlertsOverview({
  notifications,
  loading,
  error,
  restaurants,
  formatRelativeTime,
  onSelectRestaurant,
}: SharedProps & {
  restaurants: { id: number; name: string }[];
  onSelectRestaurant: (restaurantId: number) => void;
}) {
  const recent = notifications.filter(isRecent);
  const preview = recent.slice(0, 5);

  if (!loading && !error && recent.length === 0) {
    return null;
  }

  return (
    <section className="panel bad-review-alerts-panel" aria-label="Low-rated review alerts">
      <div className="panel-heading">
        <div>
          <h2>Low-rated review alerts</h2>
          <p>
            {loading
              ? "Checking for new guest feedback…"
              : recent.length
                ? `${recent.length} alert${recent.length === 1 ? "" : "s"} in the last 7 days`
                : "No low-rated reviews after sync in the last 7 days"}
          </p>
        </div>
        {!loading && recent.length > 0 && (
          <span className="bad-review-alerts-badge" aria-hidden>
            {recent.length}
          </span>
        )}
      </div>
      {error && (
        <div className="error-banner bad-review-alerts-error">
          <AlertTriangle size={16} />
          <span>{error}</span>
        </div>
      )}
      {loading ? (
        <div className="loading-state bad-review-alerts-loading">
          <LoaderCircle size={19} className="spin" />
          <span>Loading alerts…</span>
        </div>
      ) : preview.length > 0 ? (
        <ul className="bad-review-alerts-list">
          {preview.map((notification) => (
            <li key={notification.id}>
              <button
                type="button"
                className="bad-review-alert-row"
                onClick={() => onSelectRestaurant(notification.restaurant_id)}
              >
                <span className="bad-review-alert-rating" aria-label={`${notification.review.rating} out of 5 stars`}>
                  <Star size={13} fill="currentColor" />
                  {notification.review.rating.toFixed(1)}
                </span>
                <span className="bad-review-alert-copy">
                  <strong>{restaurantLabel(restaurants, notification.restaurant_id)}</strong>
                  <span>
                    {notification.review.author_name} · {formatRelativeTime(alertTimestamp(notification))}
                  </span>
                  <span className="bad-review-alert-excerpt">{truncateText(notification.review.text, 100)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : !error ? (
        <p className="bad-review-alerts-empty">You are caught up on low-rated sync alerts.</p>
      ) : null}
    </section>
  );
}

export function BadReviewAlertsDetail({
  notifications,
  loading,
  error,
  restaurantId,
  formatRelativeTime,
  onJumpToReview,
}: SharedProps & {
  restaurantId: number;
  onJumpToReview: (reviewId: number) => void;
}) {
  const scoped = notifications.filter((notification) => notification.restaurant_id === restaurantId);

  if (loading) {
    return (
      <div className="bad-review-alerts-detail loading" aria-live="polite">
        <LoaderCircle size={16} className="spin" />
        <span>Loading alerts for this location…</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bad-review-alerts-detail error" role="alert">
        <AlertTriangle size={16} />
        <span>{error}</span>
      </div>
    );
  }

  if (!scoped.length) {
    return null;
  }

  return (
    <section className="bad-review-alerts-detail" aria-label="Low-rated reviews after sync">
      <div className="bad-review-alerts-detail-heading">
        <AlertTriangle size={16} />
        <div>
          <strong>Low-rated review after sync</strong>
          <p>{scoped.length} guest review{scoped.length === 1 ? "" : "s"} at or below 2 stars need attention.</p>
        </div>
      </div>
      <ul className="bad-review-alerts-list compact">
        {scoped.map((notification) => (
          <li key={notification.id}>
            <div className="bad-review-alert-row static">
              <span className="bad-review-alert-rating" aria-label={`${notification.review.rating} out of 5 stars`}>
                <Star size={13} fill="currentColor" />
                {notification.review.rating.toFixed(1)}
              </span>
              <span className="bad-review-alert-copy">
                <span>
                  <strong>{notification.review.author_name}</strong> · {formatRelativeTime(alertTimestamp(notification))}
                </span>
                <span className="bad-review-alert-excerpt">{truncateText(notification.review.text, 140)}</span>
              </span>
              <button
                type="button"
                className="text-button bad-review-alert-jump"
                onClick={() => onJumpToReview(notification.review_id)}
              >
                View review
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}