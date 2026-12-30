import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import AuthGate from './AuthGate'
import type { ApiToken, AuthStatus } from './api'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const signedOut: AuthStatus = {
  auth: 'on',
  signed_in: false,
  via: null,
  scopes: [],
  can_manage_tokens: false,
  password_set: true,
}
const signedIn: AuthStatus = {
  ...signedOut,
  signed_in: true,
  via: 'session',
  scopes: ['read', 'write', 'delete'],
  can_manage_tokens: true,
}
const emptyBoard = {
  id: 'board',
  name: 'UltraK',
  columns: ['planning', 'working', 'reviewing', 'deployed'].map((column) => ({
    column,
    lanes: { on_track: [], risk: [] },
  })),
}

/** A tiny server: one password, a session flag, and a token list. */
function installServer() {
  let session = false
  const tokens: ApiToken[] = []
  const calls: { method: string; path: string; body: unknown }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const path = new URL(String(input), 'http://test').pathname
      const method = (init.method ?? 'GET').toUpperCase()
      const body = init.body ? JSON.parse(String(init.body)) : undefined
      calls.push({ method, path, body })
      if (path === '/api/auth/status') return json(session ? signedIn : signedOut)
      if (path === '/api/auth/sign-in') {
        if ((body as { password: string }).password !== 'open sesame')
          return json({ code: 'wrong_password', message: 'That password is not right.' }, 401)
        session = true
        return new Response(null, { status: 204 })
      }
      if (path === '/api/auth/sign-out') {
        session = false
        return new Response(null, { status: 204 })
      }
      if (!session) return json({ code: 'not_authenticated', message: 'Sign in.' }, 401)
      if (path === '/api/board') return json(emptyBoard)
      if (path === '/api/tokens' && method === 'GET') return json(tokens)
      if (path === '/api/tokens' && method === 'POST') {
        const request = body as Pick<ApiToken, 'name' | 'scopes' | 'source'>
        const token: ApiToken = {
          id: `t${tokens.length + 1}`,
          prefix: 'uk_abcd',
          created_at: '2026-12-17T10:00:00Z',
          expires_at: '2027-03-17T10:00:00Z',
          last_used_at: null,
          revoked_at: null,
          ...request,
        }
        tokens.unshift(token)
        return json({ ...token, token: 'uk_abcdSECRET' }, 201)
      }
      if (path.startsWith('/api/tokens/') && method === 'DELETE') {
        const token = tokens.find((t) => path.endsWith(t.id))
        if (token) token.revoked_at = '2026-12-17T11:00:00Z'
        return new Response(null, { status: 204 })
      }
      return json({ code: 'not_found', message: 'Not found' }, 404)
    }),
  )
  return { calls }
}

function renderGate() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <AuthGate>{(access) => <App access={access} />}</AuthGate>
    </QueryClientProvider>,
  )
}

describe('access', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('asks for the board password, then shows the board', async () => {
    installServer()
    const user = userEvent.setup()
    renderGate()

    const password = await screen.findByLabelText('Board password')
    await user.type(password, 'wrong')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That password is not right.')

    await user.clear(password)
    await user.type(password, 'open sesame')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'UltraK', level: 1 })).toBeInTheDocument()
    expect(screen.getAllByRole('columnheader')).toHaveLength(4)

    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(await screen.findByLabelText('Board password')).toBeInTheDocument()
  })

  it('creates a token, shows it once with the Claude Code command, and revokes it', async () => {
    const { calls } = installServer()
    const user = userEvent.setup()
    renderGate()
    await user.type(await screen.findByLabelText('Board password'), 'open sesame')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await user.click(await screen.findByRole('button', { name: 'API tokens' }))

    const panel = await screen.findByRole('complementary', { name: 'API tokens' })
    expect(await within(panel).findByText('No tokens yet.')).toBeInTheDocument()
    await user.click(within(panel).getByLabelText('delete'))
    await user.click(within(panel).getByRole('button', { name: 'Create token' }))

    const shown = await within(panel).findByRole('region', { name: 'Your new token' })
    expect(within(shown).getByText('uk_abcdSECRET')).toBeInTheDocument()
    expect(
      within(shown).getByText(/claude mcp add --transport http ultrak .*\/mcp --header/),
    ).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST' && c.path === '/api/tokens')?.body).toEqual({
      name: 'Claude',
      scopes: ['read', 'write', 'delete'],
      source: 'claude',
      expires_in_days: 90,
    })

    await user.click(within(shown).getByRole('button', { name: 'Done' }))
    expect(within(panel).queryByText('uk_abcdSECRET')).not.toBeInTheDocument()
    await user.click(await within(panel).findByRole('button', { name: 'Revoke' }))
    await waitFor(() => expect(within(panel).getByText(/Revoked/)).toBeInTheDocument())
  })
})
