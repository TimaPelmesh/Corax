type Mark = 'cpu' | 'ram' | 'gpu' | 'board' | 'disk' | 'mac'

export type PcSketchSpec = {
  id: string
  label: string
  value: string
  mark: Mark
}

type ActTone = 'ok' | 'warn' | 'bad' | 'muted'

function tidy(value: string) {
  return value.replace(/\(r\)|\(tm\)|®|™/gi, ' ').replace(/\s+/g, ' ').trim()
}

function screenLines(value: string, width = 28): string[] {
  const text = tidy(value)
  if (!text) return ['—']
  if (text.length <= width) return [text]
  const cut = text.lastIndexOf(' ', width)
  const at = cut > 10 ? cut : width
  const rest = text.slice(at).trim()
  return [text.slice(0, at).trim(), rest.length > width ? `${rest.slice(0, width - 1)}…` : rest].filter(Boolean)
}

function ScreenCaption({
  cx,
  cy,
  os,
  activation,
  tone,
}: {
  cx: number
  cy: number
  os: string
  activation: string | null
  tone: ActTone
}) {
  const lines = screenLines(os)
  const act =
    tone === 'ok' ? '#6ee7b7' : tone === 'warn' ? '#fcd34d' : tone === 'bad' ? '#fecaca' : '#cbd5e1'
  const top = cy - ((lines.length - 1) * 8 + (activation ? 10 : 0))
  const actText = activation && activation.length > 34 ? `${activation.slice(0, 33)}…` : activation
  return (
    <g>
      <text
        x={cx}
        y={top}
        textAnchor="middle"
        fill="#e8eefc"
        fontSize="13"
        fontWeight="600"
        fontFamily="Onest, ui-sans-serif, sans-serif"
      >
        {lines.map((line, index) => (
          <tspan key={`${index}-${line}`} x={cx} dy={index === 0 ? 0 : 16}>
            {line}
          </tspan>
        ))}
      </text>
      {actText ? (
        <text
          x={cx}
          y={top + lines.length * 16 + 2}
          textAnchor="middle"
          fill={act}
          fontSize="11"
          fontWeight="600"
          fontFamily="Onest, ui-sans-serif, sans-serif"
        >
          {actText}
        </text>
      ) : null}
    </g>
  )
}

function SpecIcon({ mark }: { mark: Mark }) {
  const stroke = {
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.6,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
  }
  return (
    <svg className="pc-spec-icon" viewBox="0 0 24 24" aria-hidden="true">
      {mark === 'cpu' ? (
        <>
          <rect x="7" y="7" width="10" height="10" rx="2" {...stroke} />
          <path d="M9.5 3.5v2.2M12 3.5v2.2M14.5 3.5v2.2M9.5 18.3V20.5M12 18.3V20.5M14.5 18.3V20.5M3.5 9.5h2.2M3.5 12h2.2M3.5 14.5h2.2M18.3 9.5H20.5M18.3 12H20.5M18.3 14.5H20.5" {...stroke} />
        </>
      ) : null}
      {mark === 'ram' ? (
        <>
          <rect x="4" y="7" width="16" height="10" rx="1.5" {...stroke} />
          <path d="M7 17v2.2M10 17v2.2M14 17v2.2M17 17v2.2M8 7V5.2M12 7V5.2M16 7V5.2M8 10.2h.01M12 10.2h.01M16 10.2h.01" {...stroke} />
        </>
      ) : null}
      {mark === 'gpu' ? (
        <>
          <rect x="3" y="7" width="18" height="10" rx="2" {...stroke} />
          <path d="M7 7v10M3 12h4" {...stroke} />
          <circle cx="15.5" cy="12" r="2.2" {...stroke} />
        </>
      ) : null}
      {mark === 'board' ? (
        <>
          <rect x="4" y="4" width="16" height="16" rx="2" {...stroke} />
          <rect x="7" y="7" width="5" height="5" rx="1" {...stroke} />
          <path d="M15 8h2.5M15 11h2.5M8 15.5h8M8 18h5" {...stroke} />
        </>
      ) : null}
      {mark === 'disk' ? (
        <>
          <rect x="4" y="5" width="16" height="14" rx="2" {...stroke} />
          <circle cx="12" cy="12" r="3.2" {...stroke} />
          <circle cx="12" cy="12" r="0.8" fill="currentColor" stroke="none" />
        </>
      ) : null}
      {mark === 'mac' ? (
        <>
          <path d="M12 19.5s6-3.4 6-8.2a6 6 0 1 0-12 0c0 4.8 6 8.2 6 8.2z" {...stroke} />
          <circle cx="12" cy="11.2" r="1.7" {...stroke} />
        </>
      ) : null}
    </svg>
  )
}

function DesktopArt({
  os,
  activation,
  tone,
}: {
  os: string
  activation: string | null
  tone: ActTone
}) {
  return (
    <svg className="pc-sketch-art" viewBox="0 0 360 214" aria-hidden="true">
      <defs>
        <linearGradient id="pcDeskBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#334155" />
          <stop offset="1" stopColor="#1e293b" />
        </linearGradient>
        <linearGradient id="pcDeskScreen" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1e3a8a" />
          <stop offset="0.55" stopColor="#0b1220" />
          <stop offset="1" stopColor="#172554" />
        </linearGradient>
        <linearGradient id="pcDeskGlass" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#1e293b" />
          <stop offset="1" stopColor="#475569" />
        </linearGradient>
      </defs>
      <ellipse className="pc-sketch-shadow" cx="180" cy="204" rx="150" ry="7" />
      <rect x="8" y="8" width="214" height="132" rx="14" fill="url(#pcDeskBody)" />
      <rect x="18" y="18" width="194" height="104" rx="6" fill="url(#pcDeskScreen)" />
      <path d="M28 28c28-10 70-12 110-4" fill="none" stroke="#93c5fd" strokeOpacity="0.35" strokeWidth="3" strokeLinecap="round" />
      <ScreenCaption cx={115} cy={72} os={os} activation={activation} tone={tone} />
      <circle cx="115" cy="16" r="1.6" fill="#94a3b8" />
      <path d="M92 140h36l10 22H82z" fill="#334155" />
      <rect x="62" y="160" width="96" height="8" rx="4" fill="#475569" />
      <rect x="36" y="176" width="148" height="12" rx="3" fill="#1e293b" />
      <path d="M46 180h52M46 184h36" stroke="#64748b" strokeWidth="1" strokeLinecap="round" />
      <rect x="238" y="22" width="108" height="156" rx="12" fill="url(#pcDeskBody)" />
      <rect x="248" y="32" width="78" height="136" rx="6" fill="url(#pcDeskGlass)" />
      <path d="M258 46h58M258 58h58M258 70h42" stroke="#94a3b8" strokeOpacity="0.55" strokeWidth="2" strokeLinecap="round" />
      <rect x="258" y="86" width="36" height="8" rx="2" fill="#60a5fa" />
      <rect x="258" y="100" width="36" height="8" rx="2" fill="#34d399" />
      <rect x="258" y="114" width="48" height="16" rx="3" fill="#a78bfa" />
      <circle cx="328" cy="48" r="5" fill="none" stroke="#34d399" strokeWidth="2" />
      <circle cx="328" cy="48" r="2" fill="#34d399" />
      <circle cx="324" cy="154" r="2" fill="#64748b" />
      <circle cx="332" cy="154" r="2" fill="#64748b" />
    </svg>
  )
}

function LaptopArt({
  os,
  activation,
  tone,
}: {
  os: string
  activation: string | null
  tone: ActTone
}) {
  return (
    <svg className="pc-sketch-art" viewBox="0 0 360 214" aria-hidden="true">
      <defs>
        <linearGradient id="pcLapBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#334155" />
          <stop offset="1" stopColor="#1e293b" />
        </linearGradient>
        <linearGradient id="pcLapScreen" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1e3a8a" />
          <stop offset="0.6" stopColor="#0b1220" />
          <stop offset="1" stopColor="#172554" />
        </linearGradient>
      </defs>
      <ellipse className="pc-sketch-shadow" cx="180" cy="204" rx="156" ry="7" />
      <rect x="46" y="10" width="268" height="128" rx="12" fill="url(#pcLapBody)" />
      <rect x="58" y="20" width="244" height="104" rx="5" fill="url(#pcLapScreen)" />
      <path d="M72 32c40-12 96-14 150-4" fill="none" stroke="#93c5fd" strokeOpacity="0.35" strokeWidth="3" strokeLinecap="round" />
      <ScreenCaption cx={180} cy={74} os={os} activation={activation} tone={tone} />
      <circle cx="180" cy="17" r="1.6" fill="#94a3b8" />
      <path d="M22 146h316l-16 28H38z" fill="#334155" />
      <rect x="148" y="156" width="64" height="8" rx="3" fill="#64748b" />
      <path d="M58 152h244M58 158h244M70 164h220" stroke="#475569" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

export function PcHardwareSketch({
  laptop,
  osLine,
  activation,
  activationTone,
  specs,
}: {
  laptop: boolean
  osLine: string
  activation: string | null
  activationTone: ActTone
  specs: PcSketchSpec[]
}) {
  const os = tidy(osLine) || '—'
  return (
    <div className={`pc-sketch${laptop ? ' pc-sketch-laptop' : ''}`}>
      <div className="pc-sketch-stage">
        {laptop ? (
          <LaptopArt os={os} activation={activation} tone={activationTone} />
        ) : (
          <DesktopArt os={os} activation={activation} tone={activationTone} />
        )}
        <p className="sr-only">{os}{activation ? `. ${activation}` : ''}</p>
      </div>
      <dl className="pc-sketch-specs">
        {specs.map((spec) => {
          const value = tidy(spec.value) || '—'
          return (
            <div key={spec.id} className="pc-sketch-spec">
              <dt>
                <SpecIcon mark={spec.mark} />
                {spec.label}
              </dt>
              <dd title={spec.value}>{value}</dd>
            </div>
          )
        })}
      </dl>
    </div>
  )
}
