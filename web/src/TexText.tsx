import katex from 'katex'
import 'katex/dist/katex.min.css'
import { Fragment, useMemo } from 'react'

type Part = { kind: 'text'; value: string } | { kind: 'math'; html: string; display: boolean }

const MATH = /(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$|(?<!\\)\$([^$\n]+?)(?<!\\)\$/g

function split(text: string): Part[] {
  const parts: Part[] = []
  let last = 0
  for (const m of text.matchAll(MATH)) {
    if (m.index > last) parts.push({ kind: 'text', value: text.slice(last, m.index).replaceAll('\\$', '$') })
    const display = m[1] !== undefined
    const html = katex.renderToString(display ? m[1] : m[2], { displayMode: display, throwOnError: false })
    parts.push({ kind: 'math', html, display })
    last = m.index + m[0].length
  }
  if (last < text.length) parts.push({ kind: 'text', value: text.slice(last).replaceAll('\\$', '$') })
  return parts
}

/** Plain text with inline $...$ and display $$...$$ math typeset by KaTeX. */
export function TexText({ text, className }: { text: string; className?: string }) {
  const parts = useMemo(() => split(text), [text])
  return (
    <span className={className}>
      {parts.map((p, i) =>
        p.kind === 'text' ? (
          <Fragment key={i}>{p.value}</Fragment>
        ) : (
          <span key={i} className={p.display ? 'tex tex--display' : 'tex'} dangerouslySetInnerHTML={{ __html: p.html }} />
        ),
      )}
    </span>
  )
}
