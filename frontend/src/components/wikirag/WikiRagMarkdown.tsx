import { Fragment, type ReactNode } from 'react'

/** Inline: **bold**, *italic*, `code`, ~~strike~~ */
function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  const re =
    /(\*\*[^*\n]+?\*\*|\*[^*\n]+?\*|`[^`\n]+`|~~[^~\n]+~~|\[[^\]]+\]\([^)\s]+\))/g
  let last = 0
  let m: RegExpExecArray | null
  let i = 0
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) {
      nodes.push(<Fragment key={`${keyPrefix}-t${i++}`}>{text.slice(last, m.index)}</Fragment>)
    }
    const tok = m[0]
    if (tok.startsWith('**') && tok.endsWith('**')) {
      nodes.push(
        <strong key={`${keyPrefix}-b${i++}`} className="font-semibold text-[var(--color-fg)]">
          {tok.slice(2, -2)}
        </strong>,
      )
    } else if (tok.startsWith('~~') && tok.endsWith('~~')) {
      nodes.push(
        <span key={`${keyPrefix}-s${i++}`} className="line-through opacity-70">
          {tok.slice(2, -2)}
        </span>,
      )
    } else if (tok.startsWith('*') && tok.endsWith('*')) {
      nodes.push(
        <em key={`${keyPrefix}-i${i++}`} className="italic">
          {tok.slice(1, -1)}
        </em>,
      )
    } else if (tok.startsWith('`') && tok.endsWith('`')) {
      nodes.push(
        <code
          key={`${keyPrefix}-c${i++}`}
          className="rounded bg-[var(--color-bg-muted)] px-1 py-0.5 font-mono text-[12px] text-[var(--color-fg)]"
        >
          {tok.slice(1, -1)}
        </code>,
      )
    } else if (tok.startsWith('[')) {
      const link = tok.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/)
      if (link) {
        nodes.push(
          <a
            key={`${keyPrefix}-a${i++}`}
            href={link[2]}
            target="_blank"
            rel="noreferrer noopener"
            className="text-[var(--color-primary)] underline-offset-2 hover:underline"
          >
            {link[1]}
          </a>,
        )
      } else {
        nodes.push(<Fragment key={`${keyPrefix}-t${i++}`}>{tok}</Fragment>)
      }
    }
    last = m.index + tok.length
  }
  if (last < text.length) {
    nodes.push(<Fragment key={`${keyPrefix}-t${i++}`}>{text.slice(last)}</Fragment>)
  }
  return nodes
}

type Block =
  | { type: 'heading'; level: 1 | 2 | 3 | 4; text: string }
  | { type: 'ul'; items: string[] }
  | { type: 'ol'; items: string[] }
  /** Numbered step that introduces a bullet list — show as bold title, no "1." */
  | { type: 'step'; text: string }
  | { type: 'hr' }
  | { type: 'code'; lang: string; text: string }
  | { type: 'verified'; text: string }
  | { type: 'p'; text: string }

const VERIFIED_RE = /^\s*(?:проверено\s*по|verified\s*(?:by|via)|checked\s*(?:via|against))\s*[:：]\s*(.+?)\s*$/i

const TOOL_LABELS: Record<string, string> = {
  search_printers: 'Принтеры',
  search_computers: 'ПК',
  search_software_catalog: 'Каталог ПО',
  get_risk_overview: 'Риски',
  get_computer: 'Карточка ПК',
  get_network_device: 'Сеть',
  search_tickets: 'Заявки',
  search_wiki: 'Wiki',
  query_corax: 'Снимок CORAX',
}

function prettyVerifiedSource(raw: string): string {
  return raw
    .replace(/\btool:([a-z0-9_]+)\b/gi, (_, name: string) => TOOL_LABELS[name] || name)
    .replace(/\b(search_printers|search_computers|search_software_catalog|get_risk_overview|get_computer|get_network_device|search_tickets|search_wiki|query_corax)\b/gi, (name) => {
      const key = name.toLowerCase()
      return TOOL_LABELS[key] || name
    })
    .replace(/\s*,\s*/g, ' · ')
    .trim()
}

function splitVerifiedLine(text: string): { body: string; verified: string | null } {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  let verified: string | null = null
  const kept: string[] = []
  for (const line of lines) {
    const m = line.match(VERIFIED_RE)
    if (m) {
      verified = prettyVerifiedSource(m[1] || '')
      continue
    }
    kept.push(line)
  }
  return { body: kept.join('\n').trim(), verified }
}

function parseBlocks(src: string): Block[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n')
  const blocks: Block[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]

    if (/^\s*```/.test(line)) {
      const lang = line.replace(/^\s*```/, '').trim()
      const body: string[] = []
      i += 1
      while (i < lines.length && !/^\s*```/.test(lines[i])) {
        body.push(lines[i])
        i += 1
      }
      if (i < lines.length) i += 1
      blocks.push({ type: 'code', lang, text: body.join('\n') })
      continue
    }

    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      blocks.push({ type: 'hr' })
      i += 1
      continue
    }

    // Допускаем ###Заголовок без пробела — модели часто так ломают markdown.
    const h = line.match(/^\s*(#{1,4})\s*(.+?)\s*$/)
    if (h && h[2] && !h[2].startsWith('#')) {
      blocks.push({
        type: 'heading',
        level: Math.min(h[1].length, 4) as 1 | 2 | 3 | 4,
        text: h[2],
      })
      i += 1
      continue
    }

    if (/^\s*[-*•]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*•]\s+/, ''))
        i += 1
      }
      blocks.push({ type: 'ul', items })
      continue
    }

    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ''))
        i += 1
      }
      blocks.push({ type: 'ol', items })
      continue
    }

    if (!line.trim()) {
      i += 1
      continue
    }

    const soloVerified = line.match(VERIFIED_RE)
    if (soloVerified) {
      blocks.push({ type: 'verified', text: prettyVerifiedSource(soloVerified[1] || '') })
      i += 1
      continue
    }

    const para: string[] = [line]
    i += 1
    while (
      i < lines.length &&
      lines[i].trim() &&
      !VERIFIED_RE.test(lines[i]) &&
      !/^\s*#{1,4}\s/.test(lines[i]) &&
      !/^\s*[-*•]\s+/.test(lines[i]) &&
      !/^\s*\d+[.)]\s+/.test(lines[i]) &&
      !/^\s*```/.test(lines[i]) &&
      !/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(lines[i])
    ) {
      para.push(lines[i])
      i += 1
    }
    const joined = para.join('\n')
    const split = splitVerifiedLine(joined)
    if (split.body) blocks.push({ type: 'p', text: split.body })
    if (split.verified) blocks.push({ type: 'verified', text: split.verified })
  }
  return demoteOlBeforeBullets(blocks)
}

/**
 * Model often emits: 1. Title / 2. Title: then a bullet list, then again 1. Title.
 * Each HTML <ol> restarts at 1 — looks broken. Turn those step headers into
 * unnumbered bold lines when they introduce a marked list.
 */
function demoteOlBeforeBullets(blocks: Block[]): Block[] {
  const out: Block[] = []
  for (let i = 0; i < blocks.length; i++) {
    const b = blocks[i]
    const next = blocks[i + 1]
    if (b.type === 'ol' && next?.type === 'ul') {
      for (const item of b.items) {
        out.push({ type: 'step', text: item })
      }
      continue
    }
    out.push(b)
  }
  return out
}

const headingClass: Record<1 | 2 | 3 | 4, string> = {
  1: 'text-[15px] font-semibold tracking-tight text-[var(--color-fg)]',
  2: 'text-[14px] font-semibold text-[var(--color-fg)]',
  3: 'text-[13px] font-semibold text-[var(--color-fg)]',
  4: 'text-[13px] font-medium text-[var(--color-fg)]',
}

/** One span per word. Stable keys so a word flashes in once and then stays put. */
function renderWords(text: string, keyPrefix: string): ReactNode[] {
  const parts = text.split(/(\s+)/)
  let word = 0
  const nodes: ReactNode[] = []
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i]
    if (!part) continue
    if (/^\s+$/.test(part)) {
      nodes.push(<Fragment key={`${keyPrefix}-s${i}`}>{part}</Fragment>)
      continue
    }
    const idx = word
    word += 1
    nodes.push(
      <span key={`${keyPrefix}-w${idx}`} className="wikirag-word-in">
        {renderInline(part, `${keyPrefix}-w${idx}`)}
      </span>,
    )
  }
  return nodes
}

function renderStreamText(text: string, keyPrefix: string, animate: boolean): ReactNode {
  if (!animate) return renderInline(text, keyPrefix)
  return renderWords(text, keyPrefix)
}

export function WikiRagMarkdown({
  text,
  className = '',
  streaming = false,
}: {
  text: string
  className?: string
  streaming?: boolean
}) {
  const blocks = parseBlocks(text || '')
  if (!blocks.length) return null
  const lastIdx = blocks.length - 1

  return (
    <div className={`wikirag-md space-y-3 text-[13.5px] leading-[1.65] text-[var(--color-fg)] ${className}`}>
      {blocks.map((b, idx) => {
        const tail = streaming && idx === lastIdx
        const caret = tail ? <span className="wikirag-caret" aria-hidden /> : null
        if (b.type === 'heading') {
          const Tag = (`h${b.level}` as 'h1' | 'h2' | 'h3' | 'h4')
          return (
            <Tag key={idx} className={`${headingClass[b.level]} ${idx > 0 ? 'mt-1' : ''}`}>
              {renderStreamText(b.text, `h${idx}`, tail)}
              {caret}
            </Tag>
          )
        }
        if (b.type === 'hr') {
          return <hr key={idx} className="border-0 border-t border-[var(--color-border)]/80" />
        }
        if (b.type === 'ul') {
          const lastItem = b.items.length - 1
          return (
            <ul key={idx} className="m-0 list-none space-y-1.5 p-0">
              {b.items.map((item, j) => (
                <li
                  key={j}
                  className="rounded-xl border border-[var(--color-border)]/60 bg-[var(--color-bg-muted)]/55 px-3 py-1.5 text-[13px] leading-relaxed"
                >
                  {renderStreamText(item, `ul${idx}-${j}`, tail && j === lastItem)}
                  {tail && j === lastItem ? caret : null}
                </li>
              ))}
            </ul>
          )
        }
        if (b.type === 'step') {
          return (
            <p
              key={idx}
              className={`text-[13px] font-semibold text-[var(--color-fg)] ${idx > 0 ? 'mt-1' : ''}`}
            >
              {renderStreamText(b.text, `step${idx}`, tail)}
              {caret}
            </p>
          )
        }
        if (b.type === 'ol') {
          const lastItem = b.items.length - 1
          return (
            <ol key={idx} className="m-0 list-none space-y-1.5 p-0">
              {b.items.map((item, j) => (
                <li
                  key={j}
                  className="flex gap-2.5 rounded-xl border border-[var(--color-border)]/60 bg-[var(--color-bg-muted)]/55 px-3 py-1.5 text-[13px] leading-relaxed"
                >
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--color-primary-muted)] text-[10px] font-bold tabular-nums text-[var(--color-primary)]">
                    {j + 1}
                  </span>
                  <span className="min-w-0 flex-1">
                    {renderStreamText(item, `ol${idx}-${j}`, tail && j === lastItem)}
                    {tail && j === lastItem ? caret : null}
                  </span>
                </li>
              ))}
            </ol>
          )
        }
        if (b.type === 'code') {
          return (
            <pre
              key={idx}
              className="overflow-x-auto rounded-2xl border border-[var(--color-border)] bg-[var(--color-bg-muted)] px-3 py-2 font-mono text-[12px] leading-snug text-[var(--color-fg)]"
            >
              <code>{b.text}</code>
              {caret}
            </pre>
          )
        }
        if (b.type === 'verified') {
          return (
            <div
              key={idx}
              className="wikirag-verified mt-1 inline-flex max-w-full items-center gap-2 rounded-full border border-[var(--color-info-border)] bg-[var(--color-info-bg)] px-3 py-1.5 text-[11.5px] font-medium text-[var(--color-info-fg)] shadow-sm"
            >
              <span
                className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-info-fg)_18%,transparent)] text-[10px]"
                aria-hidden
              >
                ✓
              </span>
              <span className="min-w-0 truncate">
                <span className="opacity-80">Проверено по</span>
                <span className="mx-1.5 opacity-40">·</span>
                <span className="font-semibold">{b.text || 'фактам'}</span>
              </span>
              {caret}
            </div>
          )
        }
        return (
          <p key={idx} className="whitespace-pre-wrap text-[13.5px] leading-[1.65]">
            {renderStreamText(b.text, `p${idx}`, tail)}
            {caret}
          </p>
        )
      })}
    </div>
  )
}
