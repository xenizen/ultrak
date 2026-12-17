export type BoardColumn = 'planning' | 'working' | 'reviewing' | 'deployed'
export type Lane = 'on_track' | 'risk'
export type ChangeSource = 'web' | 'api' | 'claude' | 'system'
/** How a deployed card finished against its due date. */
export type Finish = 'early' | 'on_time' | 'late'

export interface CardSummary {
  id: string
  key: string
  title: string
  hero: string
  column: BoardColumn
  lane: Lane
  position: number
  blocked: boolean
  when_days: number
  /** When the countdown ends: first entry to Working + when_days days. */
  due_at: string | null
  deployed_at: string | null
  finish: Finish | null
  days_early: number | null
  version: number
  comment_count: number
}

export interface Board {
  id: string
  name: string
  columns: { column: BoardColumn; lanes: Record<Lane, CardSummary[]> }[]
}

export interface Comment {
  id: string
  author: string
  body: string
  source: ChangeSource
  actor: string
  created_at: string
}

export interface CardMove {
  id: string
  from_column: BoardColumn
  to_column: BoardColumn
  from_lane: Lane
  to_lane: Lane
  moved_at: string
  source: ChangeSource
  actor: string
}

export interface RiskPeriod {
  id: string
  reason: string
  source: 'manual' | 'auto'
  actor: string
  marked_at: string
  ended_at: string | null
}

/** Times the server stamps. Nobody can edit them. */
export interface CardTimes {
  working_started_at: string | null
  left_planning_at: string | null
  left_working_at: string | null
  left_reviewing_at: string | null
  left_deployed_at: string | null
  risk_marked_at: string | null
  risk_ended_at: string | null
}

export interface CardDetail extends CardSummary, CardTimes {
  board_id: string
  why: string
  what: string
  how: string
  however: string
  source: ChangeSource
  created_at: string
  updated_at: string
  comments: Comment[]
  moves: CardMove[]
  risk_periods: RiskPeriod[]
}

/** The card after a move. early_finish is true when this move deployed it a day or more early. */
export interface MoveResult extends CardSummary {
  early_finish: boolean
}

/** The fields a person can edit on a card. */
export interface CardFields {
  title: string
  hero: string
  why: string
  what: string
  how: string
  when_days: number
  however: string
  blocked: boolean
}

export interface MoveTarget {
  column: BoardColumn
  lane: Lane
  position?: number
  /** Why the card is at risk. Required for a move from On Track into Risk. */
  reason?: string
}

export const COLUMNS: BoardColumn[] = ['planning', 'working', 'reviewing', 'deployed']
export const LANES: Lane[] = ['on_track', 'risk']

export const COLUMN_LABELS: Record<BoardColumn, string> = {
  planning: 'Planning',
  working: 'Working',
  reviewing: 'Reviewing',
  deployed: 'Deployed',
}

export const LANE_LABELS: Record<Lane, string> = {
  on_track: 'On Track',
  risk: 'Risk',
}

/** An error the API refused with: a stable code and a plain sentence. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

const ACTOR_KEY = 'ultrak.actor'

/** The name this browser's user typed. Sent with every change so history shows who acted. */
export function getActorName(): string {
  try {
    return localStorage.getItem(ACTOR_KEY) ?? ''
  } catch {
    return ''
  }
}

export function setActorName(name: string): void {
  try {
    localStorage.setItem(ACTOR_KEY, name)
  } catch {
    // Storage can be unavailable (private mode); the name then lasts for this page only.
  }
}

/**
 * Where the board is served, such as https://www.enochmgmt.com/ultrak/. API paths are
 * resolved against it, so the same build works at a domain's root or under a sub-path.
 */
export function appUrl(path: string): string {
  return new URL(path.replace(/^\//, ''), document.baseURI).toString()
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  failure = 'Request failed',
): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('X-UltraK-Source', 'web')
  const actor = getActorName().trim()
  if (actor) headers.set('X-UltraK-Actor', actor)
  if (init.body !== undefined) headers.set('Content-Type', 'application/json')

  const response = await fetch(appUrl(path), { ...init, headers })
  if (!response.ok) {
    let code = 'http_error'
    let message = `${failure} (HTTP ${response.status})`
    try {
      const body = await response.json()
      if (typeof body?.code === 'string') code = body.code
      if (typeof body?.message === 'string') message = body.message
    } catch {
      // Not JSON (for example the proxy is down): keep the generic message.
    }
    throw new ApiError(response.status, code, message)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export function fetchBoard(): Promise<Board> {
  return request('/api/board', {}, 'Could not load the board')
}

export function fetchCard(id: string): Promise<CardDetail> {
  return request(`/api/cards/${id}`, {}, 'Could not load the card')
}

export function createCard(fields: Partial<CardFields> & { title: string }): Promise<CardDetail> {
  return request(
    '/api/cards',
    { method: 'POST', body: JSON.stringify(fields) },
    'Could not create the card',
  )
}

export function updateCard(
  id: string,
  changes: Partial<CardFields>,
  version: number,
): Promise<CardDetail> {
  return request(
    `/api/cards/${id}`,
    { method: 'PATCH', body: JSON.stringify({ ...changes, version }) },
    'Could not save the card',
  )
}

export function deleteCard(id: string, version: number): Promise<void> {
  return request(
    `/api/cards/${id}?version=${version}`,
    { method: 'DELETE' },
    'Could not delete the card',
  )
}

export function moveCard(id: string, target: MoveTarget, version: number): Promise<MoveResult> {
  return request(
    `/api/cards/${id}/move`,
    { method: 'POST', body: JSON.stringify({ ...target, version }) },
    'Could not move the card',
  )
}

export function addComment(id: string, body: string): Promise<Comment> {
  return request(
    `/api/cards/${id}/comments`,
    { method: 'POST', body: JSON.stringify({ body }) },
    'Could not add the note',
  )
}

// ---------- access ----------

export type TokenScope = 'read' | 'write' | 'delete'

export interface AuthStatus {
  auth: 'on' | 'off'
  signed_in: boolean
  via: 'open' | 'session' | 'token' | null
  scopes: TokenScope[]
  can_manage_tokens: boolean
  password_set: boolean
}

export interface ApiToken {
  id: string
  name: string
  prefix: string
  scopes: TokenScope[]
  source: 'claude' | 'api'
  created_at: string
  expires_at: string | null
  last_used_at: string | null
  revoked_at: string | null
}

/** A new token. `token` is shown only this once. */
export interface CreatedToken extends ApiToken {
  token: string
}

export interface TokenRequest {
  name: string
  scopes: TokenScope[]
  source: 'claude' | 'api'
  expires_in_days: number | null
}

export function fetchAuthStatus(): Promise<AuthStatus> {
  return request('/api/auth/status', {}, 'Could not reach the board')
}

export function signIn(password: string): Promise<void> {
  return request(
    '/api/auth/sign-in',
    { method: 'POST', body: JSON.stringify({ password }) },
    'Could not sign in',
  )
}

export function signOut(): Promise<void> {
  return request('/api/auth/sign-out', { method: 'POST' }, 'Could not sign out')
}

export function fetchTokens(): Promise<ApiToken[]> {
  return request('/api/tokens', {}, 'Could not load the API tokens')
}

export function createToken(fields: TokenRequest): Promise<CreatedToken> {
  return request(
    '/api/tokens',
    { method: 'POST', body: JSON.stringify(fields) },
    'Could not create the token',
  )
}

export function revokeToken(id: string): Promise<void> {
  return request(`/api/tokens/${id}`, { method: 'DELETE' }, 'Could not revoke the token')
}
