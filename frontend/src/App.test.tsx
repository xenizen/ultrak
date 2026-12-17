import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { installFakeApi, makeCard } from './test/fakeApi'

function renderApp() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  )
}

const cellNamed = (name: string) => screen.getByRole('gridcell', { name })
const cardIn = (cell: string, key: string) =>
  within(cellNamed(cell)).queryByRole('button', { name: new RegExp(`^${key} `) })

describe('App', () => {
  beforeEach(() => localStorage.clear())
  afterEach(() => vi.unstubAllGlobals())

  it('shows the four columns, two lanes and cards', async () => {
    installFakeApi([makeCard({ title: 'Set up CI', hero: 'Enoch', when_days: 2 })])
    renderApp()

    expect(await screen.findByRole('heading', { name: 'UltraK' })).toBeInTheDocument()
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers).toEqual(['Planning1', 'Working0', 'Reviewing0', 'Deployed0'])
    expect(screen.getAllByRole('rowheader').map((h) => h.textContent)).toEqual(['On Track', 'Risk'])
    expect(screen.getByText('Set up CI')).toBeInTheDocument()
    expect(screen.getByText('Enoch')).toBeInTheDocument()
  })

  it('shows an error when the API is down', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 503 })))
    renderApp()

    expect(await screen.findByText('Could not load the board (HTTP 503)')).toBeInTheDocument()
  })

  it('shows the key, blocked flag and note count on a card', async () => {
    const card = makeCard({ title: 'Flagged', blocked: true })
    card.comments = [
      { id: 'n1', author: 'A', body: 'x', source: 'web', actor: 'A', created_at: card.created_at },
    ]
    installFakeApi([card])
    renderApp()

    const face = await screen.findByRole('button', { name: `${card.key} Flagged` })
    expect(face).toHaveClass('blocked')
    expect(within(face).getByText('Blocked')).toBeInTheDocument()
    expect(within(face).getByText('notes', { exact: false })).toBeInTheDocument()
  })

  it('creates a card in Planning and opens it', async () => {
    const user = userEvent.setup()
    const api = installFakeApi()
    renderApp()
    localStorage.setItem('ultrak.actor', 'Enoch')

    await user.click(await screen.findByRole('button', { name: '+ Card' }))
    await user.type(screen.getByLabelText('New card title'), 'Write the README')
    await user.click(screen.getByRole('button', { name: 'Add' }))

    const panel = await screen.findByRole('complementary', { name: 'Card detail' })
    expect(await within(panel).findByDisplayValue('Write the README')).toBeInTheDocument()
    expect(within(cellNamed('Planning, On Track')).getByText('Write the README')).toBeVisible()

    const post = api.requests.find((r) => r.method === 'POST' && r.path === '/api/cards')!
    expect(post.body).toEqual({ title: 'Write the README' })
    expect(post.headers.get('X-UltraK-Source')).toBe('web')
    expect(post.headers.get('X-UltraK-Actor')).toBe('Enoch')
  })

  it('moves a card with the Move to menu', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Ship it' })
    const api = installFakeApi([card])
    renderApp()

    await user.selectOptions(
      await screen.findByLabelText(`Move ${card.key} to`),
      'Reviewing · On Track',
    )

    await waitFor(() => expect(cardIn('Reviewing, On Track', card.key)).toBeInTheDocument())
    expect(cardIn('Planning, On Track', card.key)).toBeNull()
    const move = api.requests.find((r) => r.path.endsWith('/move'))!
    expect(move.body).toEqual({ column: 'reviewing', lane: 'on_track', version: 1 })
  })

  it('asks why before moving a card into Risk, and Cancel cancels the move', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Wobbly' })
    const api = installFakeApi([card])
    renderApp()
    const menu = await screen.findByLabelText(`Move ${card.key} to`)

    await user.selectOptions(menu, 'Working · Risk')
    let dialog = screen.getByRole('dialog', { name: `Move ${card.key} to Working · Risk` })
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(api.requests.some((r) => r.path.endsWith('/move'))).toBe(false)
    expect(cardIn('Planning, On Track', card.key)).toBeInTheDocument()

    await user.selectOptions(menu, 'Working · Risk')
    dialog = screen.getByRole('dialog')
    await user.type(within(dialog).getByLabelText('Why is it at risk?'), '  Waiting on design ')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(cardIn('Working, Risk', card.key)).toBeInTheDocument())
    const move = api.requests.find((r) => r.path.endsWith('/move'))!
    expect(move.body).toEqual({
      column: 'working',
      lane: 'risk',
      reason: 'Waiting on design',
      version: 1,
    })
  })

  it('moves within Risk without asking again', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Still risky', column: 'working', lane: 'risk' })
    installFakeApi([card])
    renderApp()

    await user.selectOptions(
      await screen.findByLabelText(`Move ${card.key} to`),
      'Reviewing · Risk',
    )
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(cardIn('Reviewing, Risk', card.key)).toBeInTheDocument())
  })

  it('lands a card moved from Risk into Deployed On Track', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Rescued', column: 'reviewing', lane: 'risk' })
    installFakeApi([card])
    renderApp()

    await user.selectOptions(await screen.findByLabelText(`Move ${card.key} to`), 'Deployed · Risk')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(cardIn('Deployed, On Track', card.key)).toBeInTheDocument())
  })

  it('shows the countdown chip and finish outlines', async () => {
    const day = 24 * 60 * 60 * 1000
    const late = makeCard({
      title: 'Late one',
      column: 'working',
      lane: 'risk',
      due_at: new Date(Date.now() - 2 * day + 60_000).toISOString(),
    })
    const soon = makeCard({
      title: 'Soon',
      column: 'working',
      due_at: new Date(Date.now() + 3 * day - 60_000).toISOString(),
    })
    const early = makeCard({
      title: 'Quick',
      column: 'deployed',
      finish: 'early',
      days_early: 2,
      due_at: new Date(Date.now() + 2 * day).toISOString(),
    })
    const onTime = makeCard({
      title: 'Steady',
      column: 'deployed',
      finish: 'on_time',
      days_early: 0,
    })
    installFakeApi([late, soon, early, onTime])
    renderApp()

    const lateFace = await screen.findByRole('button', { name: `${late.key} Late one` })
    expect(within(lateFace).getByText('2 days over')).toBeInTheDocument()
    const soonFace = screen.getByRole('button', { name: `${soon.key} Soon` })
    expect(within(soonFace).getByText('3 days left')).toBeInTheDocument()
    const earlyFace = screen.getByRole('button', { name: `${early.key} Quick` })
    expect(earlyFace).toHaveClass('finished-early')
    expect(within(earlyFace).getByText('2d early')).toBeInTheDocument()
    expect(within(earlyFace).queryByText(/left|over/)).toBeNull()
    expect(screen.getByRole('button', { name: `${onTime.key} Steady` })).toHaveClass(
      'finished-on-time',
    )
  })

  it('celebrates a card that deploys early', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Speedy', column: 'reviewing' })
    const api = installFakeApi([card])
    api.fail(`POST /api/cards/${card.id}/move`, () => {
      Object.assign(api.cards.get(card.id)!, {
        column: 'deployed',
        finish: 'early',
        days_early: 2,
        version: 2,
      })
      return new Response(
        JSON.stringify({ ...api.cards.get(card.id), early_finish: true, comment_count: 0 }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    })
    renderApp()

    await user.selectOptions(
      await screen.findByLabelText(`Move ${card.key} to`),
      'Deployed · On Track',
    )

    expect(await screen.findByText(`${card.key} deployed 2 days early 🎉`)).toBeInTheDocument()
    const face = screen.getByRole('button', { name: `${card.key} Speedy` })
    expect(face).toHaveClass('celebrate')
    await waitFor(() => expect(face).toHaveClass('finished-early'))
  })

  it('puts the card back and explains when a move is refused', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Stuck' })
    const api = installFakeApi([card])
    api.fail(
      `POST /api/cards/${card.id}/move`,
      () =>
        new Response(
          JSON.stringify({ code: 'version_conflict', message: 'UK changed since you loaded it.' }),
          { status: 409 },
        ),
    )
    renderApp()

    await user.selectOptions(
      await screen.findByLabelText(`Move ${card.key} to`),
      'Working · On Track',
    )

    expect(await screen.findByRole('alert')).toHaveTextContent(
      `${card.key} was not moved. UK changed since you loaded it.`,
    )
    expect(cardIn('Planning, On Track', card.key)).toBeInTheDocument()
    expect(cardIn('Working, On Track', card.key)).toBeNull()
  })

  it('edits every field in the card detail panel', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Old title' })
    const api = installFakeApi([card])
    renderApp()

    await user.click(await screen.findByRole('button', { name: 'Old title' }))
    const panel = await screen.findByRole('complementary', { name: 'Card detail' })
    const field = (label: string) => within(panel).getByLabelText(label)

    await user.clear(field('Title'))
    await user.type(field('Title'), 'New title')
    await user.type(field('Hero'), 'Dana')
    await user.type(field('Why'), 'Because')
    await user.type(field('What'), 'The thing')
    await user.type(field('How'), 'Carefully')
    await user.clear(field('When (days)'))
    await user.type(field('When (days)'), '4')
    await user.type(field('However'), 'QA passed')
    await user.click(field('Blocked'))
    await user.click(within(panel).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(api.requests.find((r) => r.method === 'PATCH')?.body).toEqual({
        title: 'New title',
        hero: 'Dana',
        why: 'Because',
        what: 'The thing',
        how: 'Carefully',
        when_days: 4,
        however: 'QA passed',
        blocked: true,
        version: 1,
      }),
    )
    expect(await screen.findByRole('button', { name: 'New title' })).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('refuses to overwrite a newer change and offers to reload', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Contested' })
    const api = installFakeApi([card])
    renderApp()

    await user.click(await screen.findByRole('button', { name: 'Contested' }))
    const panel = await screen.findByRole('complementary', { name: 'Card detail' })
    // Someone else (for example Claude) edits the card after it was opened.
    api.cards.get(card.id)!.version = 2
    api.cards.get(card.id)!.why = 'Changed elsewhere'

    await user.type(within(panel).getByLabelText('Why'), 'Mine')
    await user.click(within(panel).getByRole('button', { name: 'Save' }))

    expect(await within(panel).findByRole('alert')).toHaveTextContent('changed since you loaded it')
    await user.click(within(panel).getByRole('button', { name: 'Load the latest version' }))
    expect(await within(panel).findByDisplayValue('Changed elsewhere')).toBeInTheDocument()
  })

  it('adds a note to the running comments', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Chatty' })
    installFakeApi([card])
    localStorage.setItem('ultrak.actor', 'Enoch')
    renderApp()

    await user.click(await screen.findByRole('button', { name: 'Chatty' }))
    const panel = await screen.findByRole('complementary', { name: 'Card detail' })
    expect(await within(panel).findByText('No notes yet.')).toBeInTheDocument()

    await user.type(within(panel).getByLabelText('New note'), 'Kicked off')
    await user.click(within(panel).getByRole('button', { name: 'Add note' }))

    const notes = within(panel).getByRole('region', { name: 'Notes' })
    expect(await within(notes).findByText('Kicked off')).toBeInTheDocument()
    expect(within(notes).getByText('Enoch')).toBeInTheDocument()
    expect(within(panel).getByLabelText('New note')).toHaveValue('')
  })

  it('deletes a card after confirming', async () => {
    const user = userEvent.setup()
    const card = makeCard({ title: 'Doomed' })
    installFakeApi([card])
    renderApp()

    await user.click(await screen.findByRole('button', { name: 'Doomed' }))
    const panel = await screen.findByRole('complementary', { name: 'Card detail' })
    await user.click(await within(panel).findByRole('button', { name: 'Delete card' }))
    await user.click(within(panel).getByRole('button', { name: 'Confirm delete' }))

    await waitFor(() => expect(screen.queryByText('Doomed')).toBeNull())
    expect(screen.queryByRole('complementary', { name: 'Card detail' })).toBeNull()
  })

  it('shows the stamped timeline, risk history and a red outline when blocked', async () => {
    const user = userEvent.setup()
    const card = makeCard({
      title: 'Timed',
      blocked: true,
      column: 'reviewing',
      working_started_at: '2026-12-01T09:00:00Z',
      due_at: '2026-12-04T09:00:00Z',
      left_planning_at: '2026-12-01T09:00:00Z',
      left_working_at: '2026-12-02T09:00:00Z',
      risk_marked_at: '2026-12-02T10:00:00Z',
      risk_ended_at: '2026-12-04T10:00:00Z',
      risk_periods: [
        {
          id: 'r1',
          reason: 'Exceeded estimate of 3 days',
          source: 'auto',
          actor: 'UltraK',
          marked_at: '2026-12-02T10:00:00Z',
          ended_at: '2026-12-04T10:00:00Z',
        },
      ],
    })
    installFakeApi([card])
    renderApp()

    await user.click(await screen.findByRole('button', { name: 'Timed' }))
    const panel = await screen.findByRole('complementary', { name: 'Card detail' })
    await within(panel).findByDisplayValue('Timed')
    expect(panel).toHaveClass('blocked')

    const timeline = within(panel).getByRole('region', { name: 'Timeline' })
    expect(within(timeline).getByText('Left Working')).toBeInTheDocument()
    expect(within(timeline).getByText(/resolved in 2 days/)).toBeInTheDocument()
    // Read only: the timeline has no inputs.
    expect(within(timeline).queryByRole('textbox')).toBeNull()

    const risks = within(panel).getByRole('region', { name: 'Risk history' })
    expect(within(risks).getByText('Exceeded estimate of 3 days')).toBeInTheDocument()
    expect(within(risks).getByText(/Automatic/)).toBeInTheDocument()
  })

  it('closes the panel with Escape', async () => {
    const user = userEvent.setup()
    installFakeApi([makeCard({ title: 'Peek' })])
    renderApp()

    await user.click(await screen.findByRole('button', { name: 'Peek' }))
    await screen.findByRole('complementary', { name: 'Card detail' })
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('complementary', { name: 'Card detail' })).toBeNull()
  })

  it('remembers the name typed in the header', async () => {
    const user = userEvent.setup()
    installFakeApi()
    renderApp()

    await user.type(await screen.findByLabelText('Your name'), 'Dana')
    expect(localStorage.getItem('ultrak.actor')).toBe('Dana')
  })
})
