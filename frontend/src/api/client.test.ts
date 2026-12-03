import { afterEach, describe, expect, it, vi } from 'vitest'

describe('api client retries', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it('retries GET on 503 then succeeds', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 503, statusText: 'Service Unavailable' })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ status: 'ok', api: 'v1' }),
      })
    vi.stubGlobal('fetch', fetchMock)
    const { request, API_PREFIX } = await import('./client')
    await expect(request(`${API_PREFIX}/health`)).resolves.toEqual({ status: 'ok', api: 'v1' })
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('shows the API detail of a 502 instead of Bad Gateway', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      json: async () => ({ detail: 'SSH не принял пароль' }),
    })
    vi.stubGlobal('fetch', fetchMock)
    const { request, API_PREFIX } = await import('./client')
    await expect(request(`${API_PREFIX}/agent-bundles/linux-ssh`, { method: 'POST' })).rejects.toThrow(
      'SSH не принял пароль',
    )
  })

  it('does not retry an aborted GET and keeps AbortError', async () => {
    const fetchMock = vi.fn().mockImplementation((_url, init: RequestInit) => {
      return new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => {
          const err = new Error('Aborted')
          err.name = 'AbortError'
          reject(err)
        })
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const { request, API_PREFIX } = await import('./client')
    const ctrl = new AbortController()
    const pending = request(`${API_PREFIX}/search?q=pc`, { signal: ctrl.signal })
    ctrl.abort()
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('does not retry POST', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 503,
      statusText: 'Service Unavailable',
    })
    vi.stubGlobal('fetch', fetchMock)
    const { request, API_PREFIX } = await import('./client')
    await expect(request(`${API_PREFIX}/auth/logout`, { method: 'POST' })).rejects.toThrow()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
