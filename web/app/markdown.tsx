import Markdown from "react-markdown";
import gfm from "remark-gfm";
import sanitize from "rehype-sanitize";

export default function Reader({ text }: { text: string }) {
  return (
    <article>
      <Markdown
        skipHtml
        remarkPlugins={[gfm]}
        rehypePlugins={[sanitize]}
        components={{
          img: ({ alt }) => (
            <span className="tag">图片未加载 · {alt || "无说明"}</span>
          ),
          a: ({ href, children }) => (
            <span>
              {children}
              {href && <small>（链接 · {href}）</small>}
            </span>
          ),
        }}
      >
        {text}
      </Markdown>
    </article>
  );
}
