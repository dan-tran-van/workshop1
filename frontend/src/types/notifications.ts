export type NotificationReview = {
  id: number;
  restaurant_id: number;
  author_name: string;
  author_uri: string | null;
  rating: number;
  text: string;
  published_at: string;
};

export type BadReviewNotification = {
  id: number;
  restaurant_id: number;
  review_id: number;
  sync_run_id: number | null;
  channel: string;
  status: string;
  error_message: string | null;
  created_at: string;
  sent_at: string | null;
  review: NotificationReview;
};