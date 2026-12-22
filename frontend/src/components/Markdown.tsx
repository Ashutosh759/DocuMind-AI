import type { Components } from "react-markdown";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export function Markdown({
  children,
  onSourceClick,
}: {
  children: string;
  onSourceClick?: (sourceId: string) => void;
}) {
  const linkedCitations = children.replace(
    /\[(S\d+)\]/g,
    "[$1](#source-$1)",
  );
  const components: Components = {
    a({ href, children: linkChildren }) {
      if (href?.startsWith("#source-")) {
        const sourceId = href.slice("#source-".length);
        if (!onSourceClick) {
          return (
            <span className="mx-0.5 rounded-md bg-neutral-100 px-1.5 py-0.5 text-xs font-semibold text-neutral-700">
              {linkChildren}
            </span>
          );
        }
        return (
          <button
            type="button"
            onClick={() => onSourceClick?.(sourceId)}
            className="mx-0.5 inline rounded-md bg-neutral-100 px-1.5 py-0.5 text-xs font-semibold text-neutral-800 underline decoration-neutral-400 underline-offset-2 hover:bg-neutral-200"
          >
            {linkChildren}
          </button>
        );
      }
      return (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          className="font-medium underline underline-offset-4"
        >
          {linkChildren}
        </a>
      );
    },
    p: ({ children: content }) => <p className="mb-3 last:mb-0">{content}</p>,
    ul: ({ children: content }) => <ul className="mb-3 list-disc space-y-1 pl-5">{content}</ul>,
    ol: ({ children: content }) => <ol className="mb-3 list-decimal space-y-1 pl-5">{content}</ol>,
    blockquote: ({ children: content }) => (
      <blockquote className="my-3 border-l-2 border-neutral-300 pl-4 text-neutral-600">
        {content}
      </blockquote>
    ),
    code: ({ children: content, className }) => {
      const block = className?.includes("language-");
      return block ? (
        <code className={`${className ?? ""} block overflow-x-auto`}>{content}</code>
      ) : (
        <code className="rounded bg-neutral-100 px-1.5 py-0.5 text-[0.9em]">{content}</code>
      );
    },
  };
  return (
    <div className="markdown-content text-[0.925rem] leading-7 text-neutral-800">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {linkedCitations}
      </ReactMarkdown>
    </div>
  );
}
