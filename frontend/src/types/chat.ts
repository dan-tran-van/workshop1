export type ChatRole = "user" | "assistant";

export type ChatTurn = {
  role: ChatRole;
  content: string;
};

export type ChatSource = {
  review_id: number;
  author_name: string;
  rating: number;
  text: string;
  published_at: string;
};

export type ChatResponse = {
  answer: string;
  sources: ChatSource[];
  analysis_id: number | null;
  retrieval_mode: "semantic" | "keyword" | "recent";
  model: string;
};

export type ChatMessage = ChatTurn & {
  id: number;
  sources?: ChatSource[];
  model?: string;
  error?: boolean;
};
