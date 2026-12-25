export type TexToken = { kind: 'text'; value: string } | { kind: 'math'; tex: string; display: boolean }

const MATH = /(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$|(?<![\\\w])\$(?=[^\s$])([^$\n]*?[^\s$])(?<!\\)\$(?!\d)/g

/**
 * Splits text into plain text and KaTeX math tokens (`$...$` inline, `$$...$$` display).
 * Inline math follows pandoc's dollar rule: the opening `$` is not preceded by a word character
 * or backslash and is followed by a non-space, and the closing `$` is preceded by a non-space
 * (not escaped) and not followed by a digit, so "$30 million and $90 million" stays plain text.
 */
export function splitTex(text: string): TexToken[] {
  const parts: TexToken[] = []
  let last = 0
  for (const m of text.matchAll(MATH)) {
    if (m.index > last) parts.push({ kind: 'text', value: text.slice(last, m.index).replaceAll('\\$', '$') })
    const display = m[1] !== undefined
    parts.push({ kind: 'math', tex: display ? m[1] : m[2], display })
    last = m.index + m[0].length
  }
  if (last < text.length) parts.push({ kind: 'text', value: text.slice(last).replaceAll('\\$', '$') })
  return parts
}
