import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  LoaderCircle,
  MessageSquareText,
  RotateCcw,
  Send,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import type { AnalysisResult } from "../types/analysis";
import type { ChatMessage, ChatResponse, ChatTurn } from "../types/chat";

const MAX_MESSAGE_LENGTH = 1000;
const MAX_HISTORY_ENTRIES = 20; // 10 user/assistant turns, matching backend CHAT_MAX_HISTORY_TURNS * 2.

export type ManagerChatbotProps = {
  restaurantId: number;
  restaurantName: string;
  analysis: AnalysisResult;
  open: boolean;
  onClose: () => void;
  onSendMessage: (restaurantId: number, message: string, history: ChatTurn[]) => Promise<ChatResponse>;
};

function formatAspectLabel(aspect: string): string {
  return aspect.replace(/_/g, " ");
}

function formatQuoteDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(date);
}

// --- Lightweight markdown rendering (bold, italic, code, headings, lists) ---
// Built as React nodes instead of innerHTML so LLM output can never inject markup.

type MarkdownBlock =
  | { kind: "heading"; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] };

function parseMarkdownBlocks(content: string): MarkdownBlock[] {
  const blocks: MarkdownBlock[] = [];
  let list: { kind: "ul" | "ol"; items: string[] } | null = null;
  const flushList = () => {
    if (list) {
      blocks.push(list.kind === "ul" ? { kind: "ul", items: list.items } : { kind: "ol", items: list.items });
      list = null;
    }
  };
  for (const raw of content.replace(/\r\n/g, "\n").split("\n")) {
    const line = raw.trim();
    if (!line) {
      flushList();
      continue;
    }
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const ordered = line.match(/^\d+[.)]\s+(.*)$/);
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (bullet) {
      if (!list || list.kind !== "ul") {
        flushList();
        list = { kind: "ul", items: [] };
      }
      list.items.push(bullet[1]);
    } else if (ordered) {
      if (!list || list.kind !== "ol") {
        flushList();
        list = { kind: "ol", items: [] };
      }
      list.items.push(ordered[1]);
    } else {
      flushList();
      blocks.push({ kind: heading ? "heading" : "paragraph", text: heading ? heading[1] : line });
    }
  }
  flushList();
  return blocks;
}

function renderInlineMarkdown(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|\*[^*\s][^*\n]*\*|`[^`]+`)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let index = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${index++}`;
    if (token.startsWith("**")) nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`")) nodes.push(<code key={key}>{token.slice(1, -1)}</code>);
    else nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    last = match.index + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function renderMarkdown(content: string): ReactNode {
  return parseMarkdownBlocks(content).map((block, blockIndex) => {
    if (block.kind === "ul" || block.kind === "ol") {
      const Tag = block.kind;
      return (
        <Tag key={blockIndex}>
          {block.items.map((item, itemIndex) => (
            <li key={itemIndex}>{renderInlineMarkdown(item, `${blockIndex}-${itemIndex}`)}</li>
          ))}
        </Tag>
      );
    }
    if (block.kind === "heading") {
      return <div key={blockIndex} className="chat-bubble-heading">{renderInlineMarkdown(block.text, `h${blockIndex}`)}</div>;
    }
    return <p key={blockIndex}>{renderInlineMarkdown(block.text, `p${blockIndex}`)}</p>;
  });
}

function buildStarterQuestions(analysis: AnalysisResult): string[] {
  const topImprovement = analysis.prioritized_improvements?.[0];
  const firstPrompt = topImprovement
    ? `How can we fix ${formatAspectLabel(topImprovement.aspect)} issues this week?`
    : "Which operational bottleneck should we fix first?";

  return [
    firstPrompt,
    "What do guests love most?",
    "Summarize our top priorities",
  ];
}

export function ManagerChatbot({
  restaurantId,
  restaurantName,
  analysis,
  open,
  onClose,
  onSendMessage,
}: ManagerChatbotProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const nextIdRef = useRef(1);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const starterQuestions = useMemo(() => buildStarterQuestions(analysis), [analysis]);

  useEffect(() => {
    setMessages([]);
    setInput("");
    setError("");
    setSending(false);
  }, [restaurantId]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (open) {
      inputRef.current?.focus();
    }
  }, [open]);

  useEffect(() => {
    if (open) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [open, messages, sending]);

  if (!open) return null;

  async function submitQuestion(rawQuestion: string) {
    const text = rawQuestion.trim();
    if (!text || sending) return;

    const history: ChatTurn[] = messages
      .filter((msg) => !msg.error)
      .slice(-MAX_HISTORY_ENTRIES)
      .map((msg) => ({ role: msg.role, content: msg.content }));

    const userMessage: ChatMessage = {
      id: nextIdRef.current++,
      role: "user",
      content: text,
    };

    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setError("");
    setSending(true);

    try {
      const response = await onSendMessage(restaurantId, text, history);
      const assistantMessage: ChatMessage = {
        id: nextIdRef.current++,
        role: "assistant",
        content: response.answer,
        sources: response.sources,
        model: response.model,
      };
      setMessages((prev) => [...prev, assistantMessage]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to reach the assistant. Please try again.");
    } finally {
      setSending(false);
    }
  }

  function handleFormSubmit(event: FormEvent) {
    event.preventDefault();
    void submitQuestion(input);
  }

  function handleClearChat() {
    if (sending) return;
    setMessages([]);
    setError("");
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="manager-chatbot-title"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="chat-dialog">
        <div className="chat-dialog-header">
          <div className="chat-dialog-title">
            <span className="chat-dialog-icon">
              <MessageSquareText size={16} />
            </span>
            <div>
              <div className="section-kicker">
                <Sparkles size={12} /> MANAGER CHATBOT
              </div>
              <h2 id="manager-chatbot-title">{restaurantName}</h2>
            </div>
          </div>
          <div className="chat-dialog-actions">
            {messages.length > 0 && (
              <button
                type="button"
                className="chat-clear-button"
                onClick={handleClearChat}
                disabled={sending}
                title="Clear conversation"
              >
                <RotateCcw size={13} /> Clear
              </button>
            )}
            <button
              type="button"
              className="quiet-icon-button"
              onClick={onClose}
              aria-label="Close chatbot"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="chat-messages">
          {messages.length === 0 ? (
            <div className="chat-empty-state">
              <p>
                Ask follow-up questions about <strong>{restaurantName}</strong>&apos;s reviews,
                aspect scores, or improvement suggestions. Answers are grounded in your latest
                analysis and customer quotes.
              </p>
              <div className="chat-starter-chips">
                {starterQuestions.map((question) => (
                  <button
                    key={question}
                    type="button"
                    className="chat-starter-chip"
                    onClick={() => void submitQuestion(question)}
                    disabled={sending}
                  >
                    {question}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <div key={msg.id} className={`chat-message ${msg.role}`}>
                <div className={`chat-bubble ${msg.role}`}>
                  <div className="chat-bubble-text">{renderMarkdown(msg.content)}</div>
                  {msg.role === "assistant" && msg.model?.startsWith("heuristic") && (
                    <span className="chat-model-badge">Heuristic summary ({msg.model})</span>
                  )}
                </div>

                {msg.role === "assistant" && msg.sources && msg.sources.length > 0 && (
                  <div className="chat-sources">
                    <span className="chat-sources-label">Cited customer reviews</span>
                    <div className="chat-source-list">
                      {msg.sources.map((source) => (
                        <div key={source.review_id} className="chat-source-card">
                          <div className="chat-source-meta">
                            <strong>{source.author_name}</strong>
                            <span className="chat-source-rating">
                              <Star size={11} fill="currentColor" /> {source.rating.toFixed(1)}
                            </span>
                            <span className="chat-source-date">{formatQuoteDate(source.published_at)}</span>
                          </div>
                          <p className="chat-source-text">&ldquo;{source.text}&rdquo;</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ))
          )}

          {sending && (
            <div className="chat-message assistant">
              <div className="chat-bubble assistant chat-typing">
                <LoaderCircle size={14} className="spin" />
                <span>Checking reviews and analysis...</span>
              </div>
            </div>
          )}

          {error && (
            <div className="chat-error-banner" role="alert">
              <AlertCircle size={14} />
              <span>{error}</span>
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>

        <form className="chat-input-form" onSubmit={handleFormSubmit}>
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            maxLength={MAX_MESSAGE_LENGTH}
            placeholder="Ask about your reviews or suggestions..."
            disabled={sending}
            aria-label="Ask the manager chatbot"
          />
          <button
            type="submit"
            className="button button-primary"
            disabled={sending || !input.trim()}
          >
            {sending ? <LoaderCircle size={14} className="spin" /> : <Send size={14} />}
            Send
          </button>
        </form>
      </div>
    </div>
  );
}
