import katex from 'katex'
import 'katex/dist/katex.min.css'
import { Fragment, useMemo } from 'react'
import { splitTex } from './texParse'

type Part = { kind: 'text'; value: string } | { kind: 'math'; html: string; display: boolean }

function renderParts(text: string): Part[] {
  return splitTex(text).map(part =>
    part.kind === 'text'
      ? part
      : {
          kind: 'math',
          html: katex.renderToString(part.tex, { displayMode: part.display, throwOnError: false, trust: false }),
          display: part.display,
        },
  )
}

/** Plain text with inline $...$ and display $$...$$ math typeset by KaTeX. */
export function TexText({ text, className }: { text: string; className?: string }) {
  const parts = useMemo(() => renderParts(text), [text])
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
