import type { Board, BoardColumn, CardSummary, Lane, MoveTarget } from './api'
import { COLUMNS, LANES } from './api'

export interface CardLocation {
  card: CardSummary
  column: BoardColumn
  lane: Lane
  index: number
}

const CELL_PREFIX = 'cell:'

/** Droppable id for one cell of the grid, such as "cell:working:risk". */
export function cellId(column: BoardColumn, lane: Lane): string {
  return `${CELL_PREFIX}${column}:${lane}`
}

export function parseCellId(id: string): { column: BoardColumn; lane: Lane } | null {
  if (!id.startsWith(CELL_PREFIX)) return null
  const [column, lane] = id.slice(CELL_PREFIX.length).split(':')
  if (!COLUMNS.includes(column as BoardColumn) || !LANES.includes(lane as Lane)) return null
  return { column: column as BoardColumn, lane: lane as Lane }
}

export function cellCards(board: Board, column: BoardColumn, lane: Lane): CardSummary[] {
  return board.columns.find((c) => c.column === column)?.lanes[lane] ?? []
}

export function findCard(board: Board, cardId: string): CardLocation | null {
  for (const { column, lanes } of board.columns) {
    for (const lane of LANES) {
      const index = lanes[lane].findIndex((c) => c.id === cardId)
      if (index >= 0) return { card: lanes[lane][index], column, lane, index }
    }
  }
  return null
}

/**
 * Where a drop lands. `overId` is either a cell (drop at the bottom) or another card
 * (take that card's place). Returns null when the drop changes nothing.
 */
export function dropTarget(board: Board, cardId: string, overId: string): MoveTarget | null {
  const from = findCard(board, cardId)
  if (!from) return null

  let target: MoveTarget
  const cell = parseCellId(overId)
  if (cell) {
    const cards = cellCards(board, cell.column, cell.lane)
    const sameCell = cell.column === from.column && cell.lane === from.lane
    target = { ...cell, position: sameCell ? cards.length - 1 : cards.length }
  } else {
    const over = findCard(board, overId)
    if (!over) return null
    target = { column: over.column, lane: over.lane, position: over.index }
  }

  const unchanged =
    target.column === from.column && target.lane === from.lane && target.position === from.index
  return unchanged ? null : target
}

/**
 * The board after moving a card, matching what the server does: the card leaves its cell,
 * the others close the gap, and it is inserted at the position (or the bottom).
 */
export function applyMove(board: Board, cardId: string, target: MoveTarget): Board {
  const from = findCard(board, cardId)
  if (!from) return board

  const columns = board.columns.map(({ column, lanes }) => ({
    column,
    lanes: { on_track: [...lanes.on_track], risk: [...lanes.risk] },
  }))
  const source = columns.find((c) => c.column === from.column)!.lanes[from.lane]
  source.splice(from.index, 1)

  const dest = columns.find((c) => c.column === target.column)!.lanes[target.lane]
  const position = Math.min(target.position ?? dest.length, dest.length)
  dest.splice(position, 0, {
    ...from.card,
    column: target.column,
    lane: target.lane,
    // The server bumps the version on every move; match it so a quick second move is not stale.
    version: from.card.version + 1,
  })

  for (const cards of [source, dest]) {
    cards.forEach((card, index) => {
      cards[index] = { ...card, position: index }
    })
  }
  return { ...board, columns }
}
