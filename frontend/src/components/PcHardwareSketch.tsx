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

function DesktopArt() {
  return (
    <svg className="pc-sketch-art" viewBox="0 0 220 168" aria-hidden="true">
      <ellipse className="pc-sketch-shadow" cx="110" cy="156" rx="82" ry="6" />
      <rect className="pc-sketch-bezel" x="16" y="8" width="132" height="90" rx="10" />
      <rect className="pc-sketch-screen" x="26" y="16" width="112" height="66" rx="4" />
      <path className="pc-sketch-stand" d="M66 98h36l8 16H58z" />
      <rect className="pc-sketch-stand" x="48" y="112" width="68" height="6" rx="3" />
      <rect className="pc-sketch-tower" x="158" y="34" width="46" height="84" rx="6" />
      <rect className="pc-sketch-slot pc-sketch-slot-cpu" x="166" y="44" width="30" height="7" rx="2" />
      <rect className="pc-sketch-slot pc-sketch-slot-ram" x="166" y="56" width="30" height="7" rx="2" />
      <rect className="pc-sketch-slot pc-sketch-slot-gpu" x="166" y="68" width="30" height="14" rx="2" />
      <circle className="pc-sketch-led" cx="192" cy="106" r="2.4" />
    </svg>
  )
}

function LaptopArt() {
  return (
    <svg className="pc-sketch-art" viewBox="0 0 220 168" aria-hidden="true">
      <ellipse className="pc-sketch-shadow" cx="110" cy="156" rx="86" ry="6" />
      <rect className="pc-sketch-bezel" x="34" y="10" width="152" height="86" rx="8" />
      <rect className="pc-sketch-screen" x="44" y="18" width="132" height="66" rx="3" />
      <path className="pc-sketch-stand" d="M22 100h176l-12 24H34z" />
      <rect className="pc-sketch-pad" x="96" y="108" width="28" height="7" rx="2" />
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
        {laptop ? <LaptopArt /> : <DesktopArt />}
        <div className="pc-sketch-screen-copy">
          <p className="pc-sketch-os" title={osLine}>
            {os}
          </p>
          {activation ? (
            <span className={`pc-sketch-act pc-sketch-act-${activationTone}`} title={activation}>
              {activation}
            </span>
          ) : null}
        </div>
      </div>
      <dl className="pc-sketch-specs">
        {specs.map((spec) => {
          const value = tidy(spec.value) || '—'
          return (
            <div key={spec.id} className="pc-sketch-spec">
              <dt>
                <span className={`pc-sketch-mark pc-mark-${spec.mark}`} aria-hidden />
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
