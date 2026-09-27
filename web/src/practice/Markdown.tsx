import katex from 'katex'
import 'katex/dist/katex.min.css'
import { Fragment, useMemo, type ReactNode } from 'react'

/**
 * Model-written markdown (task text, feedback, hints, reference solutions) as React elements: paragraphs,
 * headings, lists, tables, fenced code, **bold**, *italic*, `code` and $math$ / $$math$$. Nothing is ever
 * inserted as raw HTML except KaTeX's own output, rendered with trust: false (no \href, \url or \html*); links
 * and HTML tags show as plain text. Inline math follows pandoc's dollar rule (the opening $ is followed by a
 * non-space, the closing $ follows a non-space and is not followed by a digit), so "$30 million and $90 million"
 * stays text.
 */

type Block =
  | { kind: 'h'; level: number; text: string }
  | { kind: 'p'; text: string }
  | { kind: 'ul' | 'ol'; items: string[]; start: number }
  | { kind: 'table'; head: string[] | null; rows: string[][] }
  | { kind: 'math'; tex: string }
  | { kind: 'code'; text: string }

const BULLET = /^\s*[-*•]\s+(.*)$/
const NUMBERED = /^\s*(\d+)[.)]\s+(.*)$/
const HEADING = /^\s*(#{1,6})\s+(.*)$/
const TABLE_ROW = /^\s*\|/
const TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/

function cells(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim())
}

function parseBlocks(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, '\n').split('\n')
  const blocks: Block[] = []
  let para: string[] = []
  const flush = () => {
    if (para.length) blocks.push({ kind: 'p', text: para.join(' ') })
    para = []
  }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    const trimmed = line.trim()
    if (!trimmed) {
      flush()
      continue
    }
    if (trimmed.startsWith('```')) {
      flush()
      const body: string[] = []
      while (++i < lines.length && !lines[i].trim().startsWith('```')) body.push(lines[i])
      blocks.push({ kind: 'code', text: body.join('\n') })
      continue
    }
    if (trimmed.startsWith('$$') && !(trimmed.length > 4 && trimmed.endsWith('$$') && trimmed.slice(2, -2).includes('$$'))) {
      flush()
      const body = [trimmed.slice(2)]
      while (!body.join('\n').trimEnd().endsWith('$$') && ++i < lines.length) body.push(lines[i])
      blocks.push({ kind: 'math', tex: body.join('\n').trimEnd().replace(/\$\$$/, '') })
      continue
    }
    const heading = HEADING.exec(line)
    if (heading) {
      flush()
      blocks.push({ kind: 'h', level: heading[1].length, text: heading[2] })
      continue
    }
    const bullet = BULLET.exec(line)
    const numbered = NUMBERED.exec(line)
    if (bullet || numbered) {
      flush()
      const kind = bullet ? 'ul' : 'ol'
      const last = blocks.at(-1)
      const text = bullet ? bullet[1] : numbered![2]
      if (last?.kind === kind) last.items.push(text)
      else blocks.push({ kind, items: [text], start: numbered ? Number(numbered[1]) : 1 })
      continue
    }
    if (TABLE_ROW.test(line)) {
      flush()
      const last = blocks.at(-1)
      if (TABLE_RULE.test(line)) {
        if (last?.kind === 'table' && last.head === null && last.rows.length === 1) last.head = last.rows.pop()!
        continue
      }
      if (last?.kind === 'table') last.rows.push(cells(line))
      else blocks.push({ kind: 'table', head: null, rows: [cells(line)] })
      continue
    }
    const last = blocks.at(-1)
    if (!para.length && /^\s{2,}\S/.test(line) && (last?.kind === 'ul' || last?.kind === 'ol')) {
      last.items[last.items.length - 1] += ` ${trimmed}` // an indented continuation of a list item
      continue
    }
    para.push(trimmed)
  }
  flush()
  return blocks
}

const INLINE =
  /(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<![\\\w])\$(?=\S)([^$\n]*?\S)\$(?!\d)|`([^`\n]+)`|\*\*(.+?)\*\*|(?<![\w*])\*(?=\S)([^*\n]*?\S)\*(?![\w*])|(?<![\w_])_(?=\S)([^_\n]*?\S)_(?![\w_])/g

function Tex({ tex, display }: { tex: string; display: boolean }) {
  const html = useMemo(() => katex.renderToString(tex, { displayMode: display, throwOnError: false, trust: false }), [tex, display])
  return <span className={display ? 'tex tex--display' : 'tex'} dangerouslySetInnerHTML={{ __html: html }} />
}

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = []
  let last = 0
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) out.push(text.slice(last, m.index).replaceAll('\\$', '$'))
    const key = out.length
    if (m[1] !== undefined) out.push(<Tex key={key} tex={m[1]} display />)
    else if (m[2] !== undefined) out.push(<Tex key={key} tex={m[2]} display={false} />)
    else if (m[3] !== undefined) out.push(<code key={key}>{m[3]}</code>)
    else if (m[4] !== undefined) out.push(<strong key={key}>{inline(m[4])}</strong>)
    else out.push(<em key={key}>{inline(m[5] ?? m[6])}</em>)
    last = m.index + m[0].length
  }
  if (last < text.length) out.push(text.slice(last).replaceAll('\\$', '$'))
  return out
}

function block(b: Block, key: number): ReactNode {
  switch (b.kind) {
    case 'h':
      return b.level <= 2 ? <h4 key={key} className="md__h">{inline(b.text)}</h4> : <h5 key={key} className="md__h">{inline(b.text)}</h5>
    case 'p':
      return <p key={key}>{inline(b.text)}</p>
    case 'ul':
      return <ul key={key}>{b.items.map((t, i) => <li key={i}>{inline(t)}</li>)}</ul>
    case 'ol':
      return <ol key={key} start={b.start}>{b.items.map((t, i) => <li key={i}>{inline(t)}</li>)}</ol>
    case 'table':
      return (
        <div key={key} className="md__table">
          <table>
            {b.head && (
              <thead>
                <tr>{b.head.map((c, i) => <th key={i}>{inline(c)}</th>)}</tr>
              </thead>
            )}
            <tbody>
              {b.rows.map((r, i) => (
                <tr key={i}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )
    case 'math':
      return <div key={key} className="md__math"><Tex tex={b.tex} display /></div>
    case 'code':
      return <pre key={key} className="md__code">{b.text}</pre>
  }
}

export function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks = useMemo(() => parseBlocks(text), [text])
  return <div className={className ? `md ${className}` : 'md'}>{blocks.map(block)}</div>
}

/** One line of model text (a hint, a feedback sentence) with inline markup only. */
export function InlineMarkdown({ text }: { text: string }) {
  return <Fragment>{inline(text)}</Fragment>
}
