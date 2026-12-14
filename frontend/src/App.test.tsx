import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type { Board } from './api'

const emptyLanes = () => ({ on_track: [], risk: [] })

const board: Board = {
  id: '00000000-0000-4000-8000-000000000001',
  name: 'UltraK',
  columns: [
    {
      column: 'planning',
      lanes: {
        on_track: [
          {
            id: 'c1',
            title: 'Set up CI',
            hero: 'Enoch',
            column: 'planning',
            lane: 'on_track',
            position: 0,
            blocked: false,
            when_days: 2,
            due_at: null,
            deployed_at: null,
          },
        ],
        risk: [],
      },
    },
    { column: 'working', lanes: emptyLanes() },
    { column: 'reviewing', lanes: emptyLanes() },
    { column: 'deployed', lanes: emptyLanes() },
  ],
}

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  )
}

describe('App', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('shows the four columns, two lanes and cards', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(board))))
    renderApp()

    expect(await screen.findByRole('heading', { name: 'UltraK' })).toBeInTheDocument()
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers).toEqual(['Planning1', 'Working0', 'Reviewing0', 'Deployed0'])
    expect(screen.getAllByRole('rowheader').map((h) => h.textContent)).toEqual([
      'On Track',
      'Risk',
    ])
    expect(screen.getByText('Set up CI')).toBeInTheDocument()
    expect(screen.getByText('Enoch')).toBeInTheDocument()
  })

  it('shows an error when the API is down', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 503 })))
    renderApp()

    expect(await screen.findByText('Could not load the board (HTTP 503)')).toBeInTheDocument()
  })
})
