import { describe, expect, it } from 'vitest'
import type { Board, CardSummary } from './api'
import {
  applyMove,
  cellCards,
  cellId,
  dropTarget,
  needsRiskReason,
  parseCellId,
} from './boardState'

const card = (id: string, column: CardSummary['column'], position: number): CardSummary => ({
  id,
  key: id.toUpperCase(),
  title: id,
  hero: '',
  column,
  lane: 'on_track',
  position,
  blocked: false,
  when_days: 1,
  due_at: null,
  finish: null,
  days_early: null,
  deployed_at: null,
  version: 1,
  comment_count: 0,
})

const board = (): Board => ({
  id: 'b',
  name: 'UltraK',
  columns: [
    {
      column: 'planning',
      lanes: {
        on_track: [card('a', 'planning', 0), card('b', 'planning', 1), card('c', 'planning', 2)],
        risk: [],
      },
    },
    { column: 'working', lanes: { on_track: [card('d', 'working', 0)], risk: [] } },
    { column: 'reviewing', lanes: { on_track: [], risk: [] } },
    { column: 'deployed', lanes: { on_track: [], risk: [] } },
  ],
})

const titles = (b: Board, column: number, lane: 'on_track' | 'risk' = 'on_track') =>
  b.columns[column].lanes[lane].map((c) => `${c.id}${c.position}`)

describe('cell ids', () => {
  it('round-trips', () => {
    expect(parseCellId(cellId('reviewing', 'risk'))).toEqual({ column: 'reviewing', lane: 'risk' })
    expect(parseCellId('card-1')).toBeNull()
    expect(parseCellId('cell:done:risk')).toBeNull()
  })
})

describe('applyMove', () => {
  it('moves a card to another cell and renumbers both cells', () => {
    const after = applyMove(board(), 'a', { column: 'working', lane: 'on_track', position: 0 })
    expect(titles(after, 0)).toEqual(['b0', 'c1'])
    expect(titles(after, 1)).toEqual(['a0', 'd1'])
    expect(after.columns[1].lanes.on_track[0]).toMatchObject({ column: 'working', version: 2 })
  })

  it('appends to the bottom when no position is given', () => {
    const after = applyMove(board(), 'a', { column: 'working', lane: 'risk' })
    expect(titles(after, 1, 'risk')).toEqual(['a0'])
  })

  it('reorders within a cell like the server', () => {
    const after = applyMove(board(), 'a', { column: 'planning', lane: 'on_track', position: 2 })
    expect(titles(after, 0)).toEqual(['b0', 'c1', 'a2'])
  })

  it('does not change the original board', () => {
    const before = board()
    applyMove(before, 'a', { column: 'deployed', lane: 'on_track' })
    expect(titles(before, 0)).toEqual(['a0', 'b1', 'c2'])
  })
})

describe('risk lanes', () => {
  it('lands a card moved from Risk into Deployed On Track, at the bottom', () => {
    const risky = { ...card('r', 'working', 0), lane: 'risk' as const }
    const deployed = card('d', 'deployed', 0)
    const start: Board = {
      id: 'b',
      name: 'UltraK',
      columns: [
        { column: 'planning', lanes: { on_track: [], risk: [] } },
        { column: 'working', lanes: { on_track: [], risk: [risky] } },
        { column: 'reviewing', lanes: { on_track: [], risk: [] } },
        { column: 'deployed', lanes: { on_track: [deployed], risk: [] } },
      ],
    }
    const after = applyMove(start, 'r', { column: 'deployed', lane: 'risk', position: 0 })
    expect(cellCards(after, 'deployed', 'on_track').map((c) => c.id)).toEqual(['d', 'r'])
    expect(cellCards(after, 'deployed', 'risk')).toEqual([])
  })

  it('needs a reason only when entering Risk from On Track', () => {
    const onTrack = { column: 'working' as const, lane: 'on_track' as const }
    const risk = { column: 'working' as const, lane: 'risk' as const }
    expect(needsRiskReason(onTrack, { column: 'working', lane: 'risk' })).toBe(true)
    expect(needsRiskReason(onTrack, { column: 'deployed', lane: 'risk' })).toBe(true)
    expect(needsRiskReason(risk, { column: 'reviewing', lane: 'risk' })).toBe(false)
    expect(needsRiskReason(risk, { column: 'deployed', lane: 'risk' })).toBe(false)
    expect(needsRiskReason(onTrack, { column: 'reviewing', lane: 'on_track' })).toBe(false)
  })
})

describe('dropTarget', () => {
  it('takes the place of the card it is dropped on', () => {
    expect(dropTarget(board(), 'a', 'd')).toEqual({
      column: 'working',
      lane: 'on_track',
      position: 0,
    })
    expect(dropTarget(board(), 'a', 'c')).toEqual({
      column: 'planning',
      lane: 'on_track',
      position: 2,
    })
  })

  it('goes to the bottom of an empty or other cell', () => {
    expect(dropTarget(board(), 'a', cellId('working', 'on_track'))).toEqual({
      column: 'working',
      lane: 'on_track',
      position: 1,
    })
    expect(dropTarget(board(), 'b', cellId('planning', 'on_track'))).toEqual({
      column: 'planning',
      lane: 'on_track',
      position: 2,
    })
  })

  it('returns null when nothing changes', () => {
    expect(dropTarget(board(), 'a', 'a')).toBeNull()
    expect(dropTarget(board(), 'c', cellId('planning', 'on_track'))).toBeNull()
  })
})
