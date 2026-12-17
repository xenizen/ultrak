import { vi } from 'vitest'
import type { Board, CardDetail, CardSummary, Comment, MoveTarget } from '../api'
import { COLUMNS, LANES } from '../api'
import { applyMove, findCard, needsRiskReason } from '../boardState'

export interface FakeRequest {
  method: string
  path: string
  body: unknown
  headers: Headers
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let nextNumber = 1

export function makeCard(fields: Partial<CardDetail> & { title: string }): CardDetail {
  const n = nextNumber++
  return {
    id: `card-${n}`,
    key: `UK-${n}`,
    hero: '',
    why: '',
    what: '',
    how: '',
    however: '',
    when_days: 1,
    blocked: false,
    column: 'planning',
    lane: 'on_track',
    position: 0,
    due_at: null,
    deployed_at: null,
    finish: null,
    days_early: null,
    working_started_at: null,
    left_planning_at: null,
    left_working_at: null,
    left_reviewing_at: null,
    left_deployed_at: null,
    risk_marked_at: null,
    risk_ended_at: null,
    version: 1,
    comment_count: 0,
    board_id: 'board',
    source: 'web',
    created_at: '2026-12-14T10:00:00Z',
    updated_at: '2026-12-14T10:00:00Z',
    comments: [],
    moves: [],
    risk_periods: [],
    ...fields,
  }
}

/**
 * A small in-memory UltraK API behind a stubbed fetch. Tests can inspect `requests`
 * and override any route with `fail`.
 */
export function installFakeApi(initial: CardDetail[] = []) {
  const cards = new Map(initial.map((c) => [c.id, c]))
  const requests: FakeRequest[] = []
  const failures = new Map<string, () => Response>()

  const board = (): Board => ({
    id: 'board',
    name: 'UltraK',
    columns: COLUMNS.map((column) => ({
      column,
      lanes: Object.fromEntries(
        LANES.map((lane) => [
          lane,
          [...cards.values()]
            .filter((c) => c.column === column && c.lane === lane)
            .sort((a, b) => a.position - b.position)
            .map(summary),
        ]),
      ) as Board['columns'][number]['lanes'],
    })),
  })

  const summary = (c: CardDetail): CardSummary => {
    return {
      id: c.id,
      key: c.key,
      title: c.title,
      hero: c.hero,
      column: c.column,
      lane: c.lane,
      position: c.position,
      blocked: c.blocked,
      when_days: c.when_days,
      due_at: c.due_at,
      deployed_at: c.deployed_at,
      finish: c.finish,
      days_early: c.days_early,
      version: c.version,
      comment_count: c.comments.length,
    }
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), 'http://test')
    const method = (init.method ?? 'GET').toUpperCase()
    const body = init.body ? JSON.parse(String(init.body)) : undefined
    requests.push({
      method,
      path: url.pathname + url.search,
      body,
      headers: new Headers(init.headers),
    })

    const failure = failures.get(`${method} ${url.pathname}`)
    if (failure) return failure()

    const [, , , id, action] = url.pathname.split('/')
    const card = id ? cards.get(id) : undefined
    const conflict = (version?: number) =>
      card && version !== undefined && version !== card.version
        ? json(
            { code: 'version_conflict', message: `${card.key} changed since you loaded it.` },
            409,
          )
        : null

    if (method === 'GET' && url.pathname === '/api/board') return json(board())
    if (method === 'POST' && url.pathname === '/api/cards') {
      const position = [...cards.values()].filter(
        (c) => c.column === 'planning' && c.lane === 'on_track',
      ).length
      const created = makeCard({ ...(body as { title: string }), position })
      cards.set(created.id, created)
      return json(created, 201)
    }
    if (!card) return json({ code: 'card_not_found', message: 'No such card.' }, 404)

    if (method === 'GET' && !action) return json(card)
    if (method === 'PATCH') {
      const { version, ...changes } = body as { version?: number }
      const refused = conflict(version)
      if (refused) return refused
      Object.assign(card, changes, { version: card.version + 1 })
      return json(card)
    }
    if (method === 'DELETE') {
      cards.delete(card.id)
      return new Response(null, { status: 204 })
    }
    if (method === 'POST' && action === 'move') {
      const { version, ...target } = body as MoveTarget & { version?: number }
      const refused = conflict(version)
      if (refused) return refused
      if (needsRiskReason(card, target) && !target.reason?.trim())
        return json({ code: 'risk_reason_required', message: 'Say why it is at risk.' }, 422)
      const after = applyMove(board(), card.id, target)
      for (const { lanes } of after.columns)
        for (const lane of LANES)
          for (const moved of lanes[lane]) {
            const stored = cards.get(moved.id)!
            Object.assign(stored, {
              column: moved.column,
              lane: moved.lane,
              position: moved.position,
            })
          }
      card.version += 1
      return json({ ...summary(card), early_finish: false })
    }
    if (method === 'POST' && action === 'comments') {
      const comment: Comment = {
        id: `note-${card.comments.length + 1}`,
        author: new Headers(init.headers).get('X-UltraK-Actor') ?? '',
        body: (body as { body: string }).body,
        source: 'web',
        actor: '',
        created_at: '2026-12-14T11:00:00Z',
      }
      card.comments.push(comment)
      return json(comment, 201)
    }
    return json({ code: 'not_found', message: 'Not found' }, 404)
  })

  vi.stubGlobal('fetch', fetchMock)
  return {
    cards,
    requests,
    board,
    fail: (route: string, response: () => Response) => failures.set(route, response),
    locate: (cardId: string) => findCard(board(), cardId),
  }
}
