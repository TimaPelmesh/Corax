/** Collect @font-face rules already loaded by the panel (Onest / JetBrains Mono). */
export function collectBrandFontFaceCss(): string {
  const chunks: string[] = []
  for (const sheet of Array.from(document.styleSheets)) {
    let rules: CSSRuleList
    try {
      rules = sheet.cssRules
    } catch {
      continue
    }
    for (const rule of Array.from(rules)) {
      if (rule instanceof CSSFontFaceRule) chunks.push(rule.cssText)
    }
  }
  return chunks.join('\n')
}

/** Shared brand typography for print / PDF HTML documents. */
export function brandReportTypographyCss(fontFaces = collectBrandFontFaceCss()): string {
  return `${fontFaces}
:root {
  --report-font: "Onest", "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  --report-mono: "JetBrains Mono", ui-monospace, Consolas, monospace;
  --report-display: "Onest", "Segoe UI", "Helvetica Neue", Arial, sans-serif;
}
body {
  font-family: var(--report-font);
  font-feature-settings: "kern", "liga", "tnum";
  -webkit-font-smoothing: antialiased;
}
.brand-mark,
.cover h1,
.page-title,
.sec h2,
.chart-card h2,
.kpi .value {
  font-family: var(--report-display);
}
.brand-mark {
  letter-spacing: 0.34em;
  font-weight: 700;
}
.cover h1 {
  letter-spacing: -0.035em;
  font-weight: 700;
}
.page-title,
.sec h2,
.chart-card h2 {
  letter-spacing: 0.1em;
  font-weight: 750;
}
.mono,
.font-mono,
code,
pre {
  font-family: var(--report-mono);
}`
}
