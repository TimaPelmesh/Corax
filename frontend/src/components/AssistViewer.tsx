import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { api, assistLiveWebSocketUrl, type AssistSession } from '../api'
import { StatusPill } from './ui/StatusPill'
import { useT } from '../i18n/LocaleContext'

type ScreenInfo = { i: number; w: number; h: number; p?: boolean }

type AssistMeta = {
  mon?: number
  mc?: number
  cx?: number
  cy?: number
  cv?: number
  sd?: number
  w?: number
  h?: number
  mw?: number
  mh?: number
  screens?: ScreenInfo[]
}

type QualityMode = 'auto' | 'smooth' | 'sharp'

const NAMED_VK: Record<string, number> = {
  Enter: 13,
  NumpadEnter: 13,
  Escape: 27,
  Backspace: 8,
  Tab: 9,
  Space: 32,
  ArrowLeft: 37,
  ArrowUp: 38,
  ArrowRight: 39,
  ArrowDown: 40,
  Delete: 46,
  Insert: 45,
  Home: 36,
  End: 35,
  PageUp: 33,
  PageDown: 34,
  ControlLeft: 17,
  ControlRight: 163,
  ShiftLeft: 160,
  ShiftRight: 161,
  AltLeft: 18,
  AltRight: 165,
  MetaLeft: 91,
  MetaRight: 92,
  Minus: 189,
  Equal: 187,
  BracketLeft: 219,
  BracketRight: 221,
  Backslash: 220,
  Semicolon: 186,
  Quote: 222,
  Comma: 188,
  Period: 190,
  Slash: 191,
  Backquote: 192,
  NumpadMultiply: 106,
  NumpadAdd: 107,
  NumpadSubtract: 109,
  NumpadDecimal: 110,
  NumpadDivide: 111,
}

function vkOf(event: KeyboardEvent): number {
  const code = event.code || ''
  if (code.startsWith('Key') && code.length === 4) {
    const ch = code.charCodeAt(3)
    if (ch >= 65 && ch <= 90) return ch
  }
  if (code.startsWith('Digit') && code.length === 6) {
    const ch = code.charCodeAt(5)
    if (ch >= 48 && ch <= 57) return ch
  }
  if (/^F([1-9]|1\d|2[0-4])$/.test(code)) return 0x70 + Number(code.slice(1)) - 1
  if (/^Numpad\d$/.test(code)) return 96 + Number(code.slice(6))
  if (NAMED_VK[code]) return NAMED_VK[code]
  const byKey: Record<string, number> = {
    Enter: 13,
    Escape: 27,
    Backspace: 8,
    Tab: 9,
    ' ': 32,
    ArrowLeft: 37,
    ArrowUp: 38,
    ArrowRight: 39,
    ArrowDown: 40,
    Delete: 46,
  }
  if (byKey[event.key] != null) return byKey[event.key]
  if (event.key.length === 1) {
    const ch = event.key.toUpperCase().charCodeAt(0)
    if ((ch >= 65 && ch <= 90) || (ch >= 48 && ch <= 57)) return ch
  }
  return 0
}

function structuralKey(packet: AssistMeta): string {
  const screens = (packet.screens || []).map((s) => s.i).join(',')
  return `${packet.w || 0}x${packet.h || 0}|${packet.mon ?? ''}|${packet.mc ?? ''}|${packet.sd ?? 0}|${screens}`
}

function place(el: HTMLElement | null, x: number, y: number, ox: number, oy: number, width: number, height: number) {
  if (!el) return
  el.style.transform = `translate3d(${Math.round(x * width + ox)}px, ${Math.round(y * height + oy)}px, 0)`
}

export function AssistViewer({ session, onClose }: { session: AssistSession; onClose: () => void }) {
  const t = useT()
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const surfaceRef = useRef<HTMLDivElement>(null)
  const mineRef = useRef<HTMLDivElement>(null)
  const theirsRef = useRef<HTMLDivElement>(null)
  const shellRef = useRef<HTMLDivElement>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const [waiting, setWaiting] = useState(true)
  const [hint, setHint] = useState(t('remoteConnect.assistWaiting', { host: session.hostname }))
  const [meta, setMeta] = useState<AssistMeta>({})
  const [fps, setFps] = useState(0)
  const [rtt, setRtt] = useState(0)
  const [frameGap, setFrameGap] = useState(0)
  const [quality, setQuality] = useState<QualityMode>('smooth')
  const [ended, setEnded] = useState(false)

  const controllingRef = useRef(false)
  const lastClickRef = useRef<{ x: number; y: number; t: number } | null>(null)
  const pressRef = useRef<{ x: number; y: number; button: number; dragging: boolean } | null>(null)
  const endedRef = useRef(false)
  const aliveRef = useRef(0)
  const metaKeyRef = useRef('')
  const secureRef = useRef(false)
  const sizeRef = useRef({ w: 0, h: 0 })
  const minePos = useRef({ x: 0.5, y: 0.5, on: false })
  const remoteTarget = useRef({ x: 0.5, y: 0.5, on: false })
  const remoteShown = useRef({ x: 0.5, y: 0.5 })
  const pendingMove = useRef<{ x: number; y: number } | null>(null)
  const moveRaf = useRef(0)
  const paintRaf = useRef(0)
  const pendingFrame = useRef<ArrayBuffer | null>(null)
  const decoding = useRef(false)
  const qualityRef = useRef<QualityMode>('smooth')
  const heldRef = useRef<Set<number>>(new Set())
  const copiedAt = useRef(0)
  const qualitySentRef = useRef(false)
  qualityRef.current = quality

  function qualityValue(mode: QualityMode): number {
    if (mode === 'sharp') return 84
    if (mode === 'smooth') return 62
    return 70
  }

  function showEnded() {
    setEnded(true)
    setHint(t('remoteConnect.assistClosed'))
    minePos.current.on = false
    remoteTarget.current.on = false
    if (mineRef.current) mineRef.current.style.visibility = 'hidden'
    if (theirsRef.current) theirsRef.current.style.visibility = 'hidden'
  }

  function finishSession(updateUi = true) {
    if (endedRef.current) return
    endedRef.current = true
    const ws = wsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: 'end' }))
      } catch {
        /* already closed */
      }
    }
    void api.assistEnd(session.id).catch(() => undefined)
    if (updateUi) showEnded()
  }

  function markEnded() {
    if (endedRef.current) return
    endedRef.current = true
    onClose()
  }

  function send(events: object[]) {
    if (endedRef.current || secureRef.current) return
    const ws = wsRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return
    ws.send(JSON.stringify({ type: 'input', events }))
  }

  useEffect(() => {
    const generation = ++aliveRef.current
    let frames = 0
    let fpsTimer = 0
    let pingTimer = 0
    let retryTimer = 0
    let stopped = false
    let retries = 0
    let lastFrameAt = 0
    let gapSum = 0
    let gapCount = 0
    const secureHint = window.setTimeout(() => {
      if (!endedRef.current) setHint(t('remoteConnect.assistConnecting'))
    }, 900)
    const waitTimer = window.setTimeout(() => {
      setHint(t('remoteConnect.assistNoTray', { host: session.hostname }))
    }, 14000)
    const clearWaitHints = () => {
      window.clearTimeout(secureHint)
      window.clearTimeout(waitTimer)
    }

    const paintLatest = () => {
      paintRaf.current = 0
      const buf = pendingFrame.current
      pendingFrame.current = null
      if (!buf || decoding.current) {
        if (buf) pendingFrame.current = buf
        return
      }
      decoding.current = true
      const blob = new Blob([buf], { type: 'image/jpeg' })
      void createImageBitmap(blob)
        .then((bmp) => {
          decoding.current = false
          const canvas = canvasRef.current
          if (!canvas || aliveRef.current !== generation) {
            bmp.close()
            if (pendingFrame.current) paintLatest()
            return
          }
          if (canvas.width !== bmp.width) canvas.width = bmp.width
          if (canvas.height !== bmp.height) canvas.height = bmp.height
          const ctx = canvas.getContext('2d', { alpha: false, desynchronized: true })
          if (ctx) {
            const crisp = qualityRef.current === 'sharp'
            ctx.imageSmoothingEnabled = !crisp
            ctx.drawImage(bmp, 0, 0)
          }
          bmp.close()
          frames += 1
          setWaiting((prev) => {
            if (!prev) return prev
            clearWaitHints()
            queueMicrotask(() => canvas.focus())
            return false
          })
          if (pendingFrame.current) paintLatest()
        })
        .catch(() => {
          decoding.current = false
          if (pendingFrame.current) paintLatest()
        })
    }

    const bind = (ws: WebSocket) => {
      ws.binaryType = 'arraybuffer'
      wsRef.current = ws
      ws.onopen = () => {
        if (endedRef.current) return
        qualitySentRef.current = true
        try {
          ws.send(JSON.stringify({ type: 'input', events: [{ t: 'q', v: qualityValue(qualityRef.current) }] }))
        } catch {
          /* ignore */
        }
      }
      ws.onmessage = (event) => {
        if (typeof event.data === 'string') {
          try {
            const packet = JSON.parse(event.data) as AssistMeta & { type?: string; t?: number }
            if (packet.type === 'ended') {
              markEnded()
              return
            }
            if (packet.type === 'pong' && typeof packet.t === 'number') {
              setRtt(Math.max(0, Math.round(performance.now() - packet.t)))
              return
            }
            if (packet.type !== 'meta') return
            secureRef.current = packet.sd === 1
            if (typeof packet.cx === 'number' && typeof packet.cy === 'number') {
              remoteTarget.current.x = packet.cx
              remoteTarget.current.y = packet.cy
              remoteTarget.current.on = packet.cv === 1 && !endedRef.current
            }
            if (packet.sd === 1) setHint(t('remoteConnect.assistSecureDesktop'))
            const key = structuralKey(packet)
            if (key !== metaKeyRef.current) {
              metaKeyRef.current = key
              setMeta(packet)
            }
          } catch {
            /* ignore */
          }
          return
        }
        const now = performance.now()
        if (lastFrameAt) {
          gapSum += now - lastFrameAt
          gapCount += 1
        }
        lastFrameAt = now
        pendingFrame.current = event.data as ArrayBuffer
        if (!decoding.current) paintLatest()
      }
      ws.onclose = () => {
        if (stopped || endedRef.current || aliveRef.current !== generation) return
        if (wsRef.current === ws) wsRef.current = null
        if (retries < 3) {
          retries += 1
          retryTimer = window.setTimeout(() => {
            if (!stopped && !endedRef.current) bind(new WebSocket(assistLiveWebSocketUrl(session.id)))
          }, 400 * retries)
          return
        }
        clearWaitHints()
        markEnded()
      }
    }
    bind(new WebSocket(assistLiveWebSocketUrl(session.id)))

    fpsTimer = window.setInterval(() => {
      setFps(frames)
      setFrameGap(gapCount ? Math.round(gapSum / gapCount) : 0)
      frames = 0
      gapSum = 0
      gapCount = 0
    }, 1000)
    pingTimer = window.setInterval(() => {
      const ws = wsRef.current
      if (!ws || ws.readyState !== WebSocket.OPEN) return
      ws.send(JSON.stringify({ type: 'ping', t: performance.now() }))
    }, 2000)

    const surface = surfaceRef.current
    const watch = new ResizeObserver(() => {
      const rect = surface?.getBoundingClientRect()
      if (!rect) return
      sizeRef.current = { w: rect.width, h: rect.height }
    })
    if (surface) watch.observe(surface)

    let cursorRaf = 0
    const glide = () => {
      cursorRaf = window.requestAnimationFrame(glide)
      const size = sizeRef.current
      if (!size.w || !size.h) return
      const remote = remoteTarget.current
      const shown = remoteShown.current
      shown.x = remote.x
      shown.y = remote.y
      const mine = minePos.current
      const apart =
        !mine.on || Math.hypot(mine.x - shown.x, mine.y - shown.y) > 0.012
      if (mineRef.current) {
        mineRef.current.style.visibility = mine.on ? 'visible' : 'hidden'
        if (mine.on) place(mineRef.current, mine.x, mine.y, 0, 0, size.w, size.h)
      }
      if (theirsRef.current) {
        const show = remote.on && apart && !endedRef.current
        theirsRef.current.style.visibility = show ? 'visible' : 'hidden'
        if (show) place(theirsRef.current, shown.x, shown.y, -9, -9, size.w, size.h)
      }
    }
    cursorRaf = window.requestAnimationFrame(glide)

    const onWindowKey = (event: KeyboardEvent) => {
      const shell = shellRef.current
      if (!shell || endedRef.current || secureRef.current) return
      const target = event.target instanceof Node ? event.target : null
      if (!target || !shell.contains(target)) return
      const shortcut = (event.ctrlKey || event.metaKey) && !event.altKey && !event.repeat
      if (!shortcut) return
      if (event.code === 'KeyV') {
        event.stopPropagation()
        canvasRef.current?.focus()
        return
      }
      if (event.code !== 'KeyC') return
      event.preventDefault()
      event.stopPropagation()
      if (performance.now() - copiedAt.current < 80) return
      copiedAt.current = performance.now()
      const ctrlDown = heldRef.current.has(17)
      if (ctrlDown) send([{ t: 'k', vk: 67, d: 1 }, { t: 'k', vk: 67, d: 0 }])
      else sendKeyChord(67)
    }
    window.addEventListener('keydown', onWindowKey, true)

    const onLeave = () => finishSession()
    window.addEventListener('pagehide', onLeave)
    return () => {
      stopped = true
      clearWaitHints()
      window.clearTimeout(retryTimer)
      window.clearInterval(fpsTimer)
      window.clearInterval(pingTimer)
      window.removeEventListener('pagehide', onLeave)
      window.removeEventListener('keydown', onWindowKey, true)
      window.cancelAnimationFrame(cursorRaf)
      if (paintRaf.current) window.cancelAnimationFrame(paintRaf.current)
      if (moveRaf.current) window.cancelAnimationFrame(moveRaf.current)
      watch.disconnect()
      const ws = wsRef.current
      ws?.close()
      if (wsRef.current === ws) wsRef.current = null
      queueMicrotask(() => {
        if (aliveRef.current === generation) finishSession(false)
      })
    }
  }, [session.id, session.hostname, t])

  function pos(event: { clientX: number; clientY: number }) {
    const canvas = canvasRef.current
    if (!canvas) return { x: 0, y: 0 }
    const rect = canvas.getBoundingClientRect()
    sizeRef.current = { w: rect.width, h: rect.height }
    if (!rect.width || !rect.height) return { x: 0, y: 0 }
    return {
      x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)),
      y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)),
    }
  }

  function aim(event: ReactPointerEvent<HTMLCanvasElement>) {
    const native = event.nativeEvent
    const coalesced = native.getCoalescedEvents?.()
    const last = coalesced && coalesced.length ? coalesced[coalesced.length - 1] : native
    return pos(last)
  }

  function sendPointer(event: ReactPointerEvent<HTMLCanvasElement>, button: number, down: number, force = false) {
    let p = aim(event)
    controllingRef.current = true
    const now = performance.now()
    const rect = canvasRef.current?.getBoundingClientRect()
    const anchor = lastClickRef.current
    const nearClick = (point: { x: number; y: number }) => {
      if (!anchor || !rect || now - anchor.t >= 500) return false
      const dx = Math.abs(point.x - anchor.x) * rect.width
      const dy = Math.abs(point.y - anchor.y) * rect.height
      return dx < 24 && dy < 24
    }
    // A move between the two clicks makes Windows drop the double-click.
    if (down === 2 && !pressRef.current && button === 0 && nearClick(p)) {
      pendingMove.current = null
      minePos.current = { x: anchor!.x, y: anchor!.y, on: true }
      return
    }
    if (button === 0 && down !== 2 && nearClick(p)) {
      p = { x: anchor!.x, y: anchor!.y }
    }
    minePos.current = { x: p.x, y: p.y, on: true }

    if (down === 1) {
      pressRef.current = { x: p.x, y: p.y, button, dragging: false }
      if (button === 0) lastClickRef.current = { x: p.x, y: p.y, t: now }
      pendingMove.current = null
      send([{ t: 'm', x: p.x, y: p.y, b: button, d: 1 }])
      return
    }

    if (down === 0) {
      const press = pressRef.current
      const up = press && !press.dragging ? { x: press.x, y: press.y } : p
      pressRef.current = null
      pendingMove.current = null
      send([{ t: 'm', x: up.x, y: up.y, b: button, d: 0 }])
      return
    }

    // Moves: suppress jitter while a button is down until drag threshold (~5px).
    const press = pressRef.current
    if (press && !press.dragging) {
      const dx = rect ? Math.abs(p.x - press.x) * rect.width : 0
      const dy = rect ? Math.abs(p.y - press.y) * rect.height : 0
      if (dx < 5 && dy < 5) return
      press.dragging = true
    }

    if (!force) {
      pendingMove.current = p
      if (!moveRaf.current) {
        moveRaf.current = window.requestAnimationFrame(() => {
          moveRaf.current = 0
          const move = pendingMove.current
          pendingMove.current = null
          if (move) send([{ t: 'm', x: move.x, y: move.y, b: 0, d: 2 }])
        })
      }
      return
    }
    pendingMove.current = null
    send([{ t: 'm', x: p.x, y: p.y, b: button, d: down }])
  }

  function hangup() {
    if (endedRef.current) {
      onClose()
      return
    }
    finishSession()
  }

  function toggleFullscreen() {
    const shell = shellRef.current
    if (!shell) return
    if (document.fullscreenElement) void document.exitFullscreen()
    else void shell.requestFullscreen()
  }

  function selectMonitor(index: number) {
    send([{ t: 's', i: index }])
    setMeta((prev) => ({ ...prev, mon: index }))
  }

  function chooseQuality(mode: 'smooth' | 'sharp') {
    setQuality(mode)
    send([{ t: 'q', v: qualityValue(mode) }])
  }

  function sendKeyChord(letterVk: number) {
    // Atomic Ctrl+key so the remote app sees a real shortcut, not split keyups.
    send([
      { t: 'k', vk: 17, d: 1 },
      { t: 'k', vk: letterVk, d: 1 },
      { t: 'k', vk: letterVk, d: 0 },
      { t: 'k', vk: 17, d: 0 },
    ])
    heldRef.current.delete(17)
    heldRef.current.delete(letterVk)
  }

  const screens = meta.screens?.length
    ? meta.screens
    : Array.from({ length: Math.max(1, meta.mc || 1) }, (_, i) => ({ i, w: 0, h: 0 }))
  const activeMon = meta.mon ?? 0

  return (
    <div className="assist-page" role="application" aria-label={t('remoteConnect.assist')}>
      <div className="assist-shell" ref={shellRef}>
        <header className="assist-bar">
          <div className="assist-identity">
            <div className="assist-title-row">
              <p className="assist-kicker">{t('remoteConnect.assist')}</p>
              {!ended && !waiting && meta.sd !== 1 ? (
                <StatusPill tone="success">{t('remoteConnect.assistLive')}</StatusPill>
              ) : null}
              {meta.sd === 1 ? <StatusPill tone="warning">{t('remoteConnect.assistLockedShort')}</StatusPill> : null}
              {ended ? <StatusPill tone="neutral">{t('remoteConnect.assistEndedShort')}</StatusPill> : null}
            </div>
            <p className="assist-host">{session.hostname}</p>
            {meta.sd === 1 || ended ? <p className="assist-stat">{hint}</p> : null}
            {!ended && !waiting && meta.sd !== 1 ? (
              <p className="assist-stat" title={t('remoteConnect.assistCursorHint')}>
                {fps > 0 ? t('remoteConnect.assistFps', { n: fps }) : '—'}
                {frameGap > 0 ? ` · ${t('remoteConnect.assistFrameGap', { n: frameGap })}` : ''}
                {rtt > 0 ? ` · ${t('remoteConnect.assistRtt', { n: rtt })}` : ''}
                {meta.w && meta.h ? ` · ${t('remoteConnect.assistSize', { w: meta.w, h: meta.h })}` : ''}
              </p>
            ) : null}
          </div>
          <div className="assist-legend" title={t('remoteConnect.assistCursorHint')}>
            <span className="assist-legend-mine">{t('remoteConnect.assistCursorMine')}</span>
            <span className="assist-legend-theirs">{t('remoteConnect.assistCursorTheirs')}</span>
          </div>
          {screens.length > 1 ? (
            <div className="assist-monitors" role="tablist" aria-label={t('remoteConnect.assistMonitors')}>
              {screens.map((screen, index) => (
                <button
                  key={screen.i ?? index}
                  type="button"
                  role="tab"
                  aria-selected={activeMon === index}
                  className={`assist-mon${activeMon === index ? ' assist-mon-on' : ''}`}
                  onClick={() => selectMonitor(index)}
                >
                  {t('remoteConnect.assistMonitor', { n: index + 1 })}
                  {screen.w && screen.h ? ` ${screen.w}×${screen.h}` : ''}
                </button>
              ))}
            </div>
          ) : null}
          <div className="assist-seg" role="group" aria-label={t('remoteConnect.assistQualitySharp')}>
            <button
              type="button"
              className={`assist-seg-btn${quality === 'smooth' ? ' assist-seg-btn-on' : ''}`}
              onClick={() => chooseQuality('smooth')}
            >
              {t('remoteConnect.assistQualitySmooth')}
            </button>
            <button
              type="button"
              className={`assist-seg-btn${quality === 'sharp' ? ' assist-seg-btn-on' : ''}`}
              onClick={() => chooseQuality('sharp')}
            >
              {t('remoteConnect.assistQualitySharp')}
            </button>
          </div>
          <button type="button" className="assist-btn" onClick={toggleFullscreen}>
            {t('remoteConnect.assistFullscreen')}
          </button>
          <button type="button" className="assist-btn assist-btn-end" onClick={hangup}>
            {ended ? t('remoteConnect.assistCloseWindow') : t('remoteConnect.assistEnd')}
          </button>
        </header>
        <div className={`assist-stage${waiting ? '' : ' assist-stage-live'}${ended ? ' assist-stage-ended' : ''}`}>
          {waiting ? (
            <div className="assist-wait" role="status">
              <span className="assist-wait-mark" aria-hidden="true" />
              <p className="assist-wait-text">{hint}</p>
            </div>
          ) : null}
          <div className="assist-frame">
            <div
              ref={surfaceRef}
              className="assist-surface"
              style={{ ['--ar' as string]: meta.w && meta.h ? String(meta.w / meta.h) : '1.777' }}
            >
              <canvas
                ref={canvasRef}
                className={`assist-canvas${quality === 'sharp' ? ' assist-canvas-crisp' : ''}`}
                tabIndex={0}
                onContextMenu={(event) => event.preventDefault()}
                onPointerEnter={() => {
                  controllingRef.current = true
                  canvasRef.current?.focus()
                }}
                onPointerLeave={(event) => {
                  const canvas = canvasRef.current
                  if (canvas?.hasPointerCapture(event.pointerId)) return
                  controllingRef.current = false
                  minePos.current.on = false
                }}
                onPointerMove={(event) => sendPointer(event, 0, 2)}
                onPointerDown={(event) => {
                  event.preventDefault()
                  const canvas = canvasRef.current
                  canvas?.focus()
                  canvas?.setPointerCapture(event.pointerId)
                  sendPointer(event, event.button, 1, true)
                }}
                onPointerUp={(event) => {
                  sendPointer(event, event.button, 0, true)
                  const canvas = canvasRef.current
                  if (canvas?.hasPointerCapture(event.pointerId)) {
                    canvas.releasePointerCapture(event.pointerId)
                  }
                }}
                onWheel={(event) => {
                  event.preventDefault()
                  send([{ t: 'w', d: Math.sign(-event.deltaY) * 120 }])
                }}
                onPaste={(event) => {
                  event.preventDefault()
                  event.stopPropagation()
                  const text = event.clipboardData?.getData('text/plain') ?? ''
                  const clip = text.replace(/\u0000/g, '').slice(0, 2000)
                  const prelude: { t: string; vk: number; d: number }[] = []
                  if (heldRef.current.has(17)) {
                    heldRef.current.delete(17)
                    prelude.push({ t: 'k', vk: 17, d: 0 })
                  }
                  if (clip.trim()) send([...prelude, { t: 'x', text: clip }])
                  else {
                    if (prelude.length) send(prelude)
                    sendKeyChord(86)
                  }
                }}
                onCopy={(event) => {
                  event.preventDefault()
                  if (performance.now() - copiedAt.current < 80) return
                  copiedAt.current = performance.now()
                  const ctrlDown = heldRef.current.has(17)
                  if (ctrlDown) send([{ t: 'k', vk: 67, d: 1 }, { t: 'k', vk: 67, d: 0 }])
                  else sendKeyChord(67)
                }}
                onKeyDown={(event) => {
                  const shortcut =
                    (event.ctrlKey || event.metaKey) && !event.altKey && !event.repeat
                  if (shortcut && event.code === 'KeyV') {
                    event.stopPropagation()
                    return
                  }
                  if (shortcut && event.code === 'KeyC') {
                    event.preventDefault()
                    event.stopPropagation()
                    if (performance.now() - copiedAt.current < 80) return
                    copiedAt.current = performance.now()
                    const ctrlDown = heldRef.current.has(17)
                    if (ctrlDown) send([{ t: 'k', vk: 67, d: 1 }, { t: 'k', vk: 67, d: 0 }])
                    else sendKeyChord(67)
                    return
                  }
                  const chord =
                    shortcut && ['KeyX', 'KeyA', 'KeyS', 'KeyZ', 'KeyY'].includes(event.code)
                  if (chord) {
                    event.preventDefault()
                    event.stopPropagation()
                    const letter = event.code.charCodeAt(3)
                    const ctrlDown = heldRef.current.has(17)
                    if (ctrlDown) send([{ t: 'k', vk: letter, d: 1 }, { t: 'k', vk: letter, d: 0 }])
                    else sendKeyChord(letter)
                    return
                  }
                  event.preventDefault()
                  const vk = vkOf(event.nativeEvent)
                  if (!vk || event.repeat) return
                  heldRef.current.add(vk)
                  send([{ t: 'k', vk, d: 1 }])
                }}
                onKeyUp={(event) => {
                  event.preventDefault()
                  const vk = vkOf(event.nativeEvent)
                  if (!vk) return
                  // Chord path already released keys; skip duplicate keyups.
                  if (!heldRef.current.has(vk)) return
                  heldRef.current.delete(vk)
                  send([{ t: 'k', vk, d: 0 }])
                }}
                onBlur={() => {
                  const vks = [...heldRef.current]
                  heldRef.current.clear()
                  if (vks.length) send(vks.map((vk) => ({ t: 'k', vk, d: 0 })))
                }}
              />
              <div ref={mineRef} className="assist-cursor assist-cursor-mine" aria-hidden="true">
                <svg viewBox="0 0 18 18" width="18" height="18">
                  <path
                    d="M1.2 1.1 15.2 10.4l-6.2.2-3.1 6.5z"
                    fill="var(--color-surface)"
                    stroke="var(--color-primary)"
                    strokeWidth="1.4"
                    strokeLinejoin="round"
                  />
                </svg>
              </div>
              <div ref={theirsRef} className="assist-cursor assist-cursor-theirs" aria-hidden="true">
                <svg viewBox="0 0 18 18" width="18" height="18">
                  <circle cx="9" cy="9" r="6.5" fill="none" stroke="var(--color-warning-fg)" strokeWidth="1.6" />
                  <circle cx="9" cy="9" r="1.4" fill="var(--color-warning-fg)" />
                </svg>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
