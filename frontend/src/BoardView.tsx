import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCorners,
  pointerWithin,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
  type DragStartEvent,
} from '@dnd-kit/core'
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  createContext,
  useContext,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from 'react'
import {
  COLUMNS,
  COLUMN_LABELS,
  LANES,
  LANE_LABELS,
  type Board,
  type BoardColumn,
  type CardSummary,
  type Lane,
  type MoveTarget,
} from './api'
import { cellId, dropTarget, findCard, parseCellId } from './boardState'
import { countdown } from './time'
import { useNow } from './useNow'

interface BoardViewProps {
  board: Board
  /** Id of a card that just deployed early: it plays the sunburst once. */
  celebrating?: string | null
  onMove: (card: CardSummary, target: MoveTarget) => void
  onOpen: (cardId: string) => void
  onCreate: (title: string) => Promise<unknown>
}

// Use the pointer position when there is one (mouse and touch), and the nearest
// cell or card otherwise (keyboard dragging).
const collisionDetection: CollisionDetection = (args) => {
  const hits = pointerWithin(args)
  if (hits.length > 0) {
    // Prefer a card under the pointer over the cell that contains it.
    const card = hits.find((h) => !String(h.id).startsWith('cell:'))
    return card ? [card] : hits
  }
  return closestCorners(args)
}

// Keep clicks and keys on a card's own controls from starting a drag of the whole card.
const stopPointer = (event: PointerEvent) => event.stopPropagation()
const stopDragKeys = (event: KeyboardEvent) => {
  if (event.key === 'Enter' || event.key === ' ') event.stopPropagation()
}

// The time the countdown chips are measured against. Ticks every minute.
const NowContext = createContext(Date.now())

export default function BoardView({
  board,
  celebrating = null,
  onMove,
  onOpen,
  onCreate,
}: BoardViewProps) {
  const [activeId, setActiveId] = useState<string | null>(null)
  const now = useNow()
  const sensors = useSensors(
    // A small distance lets a click open the card instead of starting a drag.
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  const handleDragStart = ({ active }: DragStartEvent) => setActiveId(String(active.id))
  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    setActiveId(null)
    if (!over) return
    const target = dropTarget(board, String(active.id), String(over.id))
    const from = findCard(board, String(active.id))
    if (target && from) onMove(from.card, target)
  }

  const activeCard = activeId ? findCard(board, activeId)?.card : undefined

  return (
    <NowContext.Provider value={now}>
      <DndContext
        sensors={sensors}
        collisionDetection={collisionDetection}
        onDragStart={handleDragStart}
        onDragEnd={handleDragEnd}
        onDragCancel={() => setActiveId(null)}
        accessibility={{ announcements: announcementsFor(board), screenReaderInstructions }}
      >
        <div className="board" role="grid" aria-label={`${board.name} board`}>
          <div className="lane-row" role="row">
            <div className="corner" />
            {board.columns.map(({ column, lanes }) => (
              <div key={column} className="column-header" role="columnheader">
                {COLUMN_LABELS[column]}
                <span className="count">{lanes.on_track.length + lanes.risk.length}</span>
              </div>
            ))}
          </div>
          {LANES.map((lane) => (
            <div key={lane} className="lane-row" role="row">
              <div className="lane-header" role="rowheader">
                {LANE_LABELS[lane]}
              </div>
              {board.columns.map(({ column, lanes }) => (
                <Cell key={column} column={column} lane={lane} cards={lanes[lane]}>
                  {lanes[lane].map((card) => (
                    <SortableCard
                      key={card.id}
                      card={card}
                      celebrating={card.id === celebrating}
                      onMove={onMove}
                      onOpen={onOpen}
                    />
                  ))}
                  {column === 'planning' && lane === 'on_track' && (
                    <NewCardForm onCreate={onCreate} />
                  )}
                </Cell>
              ))}
            </div>
          ))}
        </div>
        <DragOverlay>{activeCard ? <CardFace card={activeCard} overlay /> : null}</DragOverlay>
      </DndContext>
    </NowContext.Provider>
  )
}

function Cell({
  column,
  lane,
  cards,
  children,
}: {
  column: BoardColumn
  lane: Lane
  cards: CardSummary[]
  children: ReactNode
}) {
  const id = cellId(column, lane)
  const { setNodeRef, isOver } = useDroppable({ id })
  return (
    <div
      ref={setNodeRef}
      className={`cell lane-${lane}${isOver ? ' over' : ''}`}
      role="gridcell"
      aria-label={`${COLUMN_LABELS[column]}, ${LANE_LABELS[lane]}`}
      data-cell={id}
    >
      <SortableContext
        id={id}
        items={cards.map((c) => c.id)}
        strategy={verticalListSortingStrategy}
      >
        {children}
      </SortableContext>
    </div>
  )
}

/** Outline classes: red for Blocked, gold for an early finish, plus the one-time glow. */
function cardClasses(card: CardSummary, extra: string[] = []): string {
  return [
    'card',
    card.blocked && 'blocked',
    card.finish === 'early' && 'finished-early',
    card.finish === 'on_time' && 'finished-on-time',
    ...extra,
  ]
    .filter(Boolean)
    .join(' ')
}

function SortableCard({
  card,
  celebrating,
  onMove,
  onOpen,
}: {
  card: CardSummary
  celebrating: boolean
  onMove: BoardViewProps['onMove']
  onOpen: BoardViewProps['onOpen']
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: card.id,
  })
  return (
    <article
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={cardClasses(card, [isDragging ? 'dragging' : '', celebrating ? 'celebrate' : ''])}
      data-card-key={card.key}
      {...attributes}
      aria-roledescription="draggable card"
      aria-label={`${card.key} ${card.title}`}
      {...listeners}
    >
      <CardFace card={card} onOpen={() => onOpen(card.id)} />
      <MoveToMenu card={card} onMove={onMove} />
    </article>
  )
}

function CardFace({
  card,
  onOpen,
  overlay = false,
}: {
  card: CardSummary
  onOpen?: () => void
  overlay?: boolean
}) {
  const now = useContext(NowContext)
  const chip = countdown(card, now)
  const body = (
    <>
      <span className="card-key">{card.key}</span>
      {onOpen ? (
        <button type="button" className="card-title" onClick={onOpen} onKeyDown={stopDragKeys}>
          {card.title}
        </button>
      ) : (
        <strong className="card-title">{card.title}</strong>
      )}
      <span className="card-meta">
        {card.hero && <span className="hero">{card.hero}</span>}
        {chip && (
          <span
            className={`chip${chip.overdue ? ' overdue' : ''}`}
            title={`Due ${new Date(card.due_at!).toLocaleString()}`}
          >
            <span aria-hidden="true">{chip.overdue ? '⏰' : '⏳'}</span> {chip.label}
          </span>
        )}
        {card.finish === 'early' && (
          <span className="flag early-flag">
            <span aria-hidden="true">★</span> {card.days_early}d early
          </span>
        )}
        {card.finish === 'on_time' && (
          <span className="flag on-time-flag">
            <span aria-hidden="true">✓</span> On time
          </span>
        )}
        {card.blocked && (
          <span className="flag blocked-flag" title="Blocked">
            <span aria-hidden="true">⛔</span> Blocked
          </span>
        )}
        {card.comment_count > 0 && (
          <span className="comment-count" title={`${card.comment_count} notes`}>
            <span aria-hidden="true">💬</span> {card.comment_count}
            <span className="visually-hidden"> notes</span>
          </span>
        )}
      </span>
    </>
  )
  return overlay ? <article className={cardClasses(card, ['overlay'])}>{body}</article> : body
}

function MoveToMenu({ card, onMove }: { card: CardSummary; onMove: BoardViewProps['onMove'] }) {
  const current = cellId(card.column, card.lane)
  return (
    <label className="move-to" onPointerDown={stopPointer} onKeyDown={stopDragKeys}>
      <span className="visually-hidden">Move {card.key} to</span>
      <select
        value=""
        onChange={(event) => {
          const [column, lane] = event.target.value.split(':') as [BoardColumn, Lane]
          if (column && lane) onMove(card, { column, lane })
        }}
      >
        <option value="" disabled>
          Move to…
        </option>
        {COLUMNS.flatMap((column) =>
          LANES.map((lane) => (
            <option
              key={`${column}:${lane}`}
              value={`${column}:${lane}`}
              disabled={cellId(column, lane) === current}
            >
              {COLUMN_LABELS[column]} · {LANE_LABELS[lane]}
            </option>
          )),
        )}
      </select>
    </label>
  )
}

function NewCardForm({ onCreate }: { onCreate: (title: string) => Promise<unknown> }) {
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState('')
  const [saving, setSaving] = useState(false)

  if (!open) {
    return (
      <button type="button" className="add-card" onClick={() => setOpen(true)}>
        + Card
      </button>
    )
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!title.trim()) return
    setSaving(true)
    try {
      await onCreate(title.trim())
      setTitle('')
      setOpen(false)
    } catch {
      // The app shows the error; keep the form open so nothing typed is lost.
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="new-card" onSubmit={submit}>
      <label className="visually-hidden" htmlFor="new-card-title">
        New card title
      </label>
      <input
        id="new-card-title"
        autoFocus
        placeholder="Card title"
        maxLength={200}
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
      />
      <div className="row">
        <button type="submit" disabled={saving || !title.trim()}>
          Add
        </button>
        <button type="button" className="secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  )
}

// Screen reader messages for keyboard and pointer dragging.
const screenReaderInstructions = {
  draggable:
    'To pick up a card, press space or enter. Use the arrow keys to move it, space or enter to drop it, or escape to cancel. You can also use the Move to menu on each card.',
}

type Dragged = { id: string | number }

function announcementsFor(board: Board) {
  const name = (id: string | number) => {
    const found = findCard(board, String(id))
    return found ? `${found.card.key} ${found.card.title}` : 'card'
  }
  const place = (id: string | number) => {
    const cell = parseCellId(String(id))
    if (cell) return `${COLUMN_LABELS[cell.column]}, ${LANE_LABELS[cell.lane]}`
    const found = findCard(board, String(id))
    return found
      ? `${COLUMN_LABELS[found.column]}, ${LANE_LABELS[found.lane]}, position ${found.index + 1}`
      : 'the board'
  }
  return {
    onDragStart: ({ active }: { active: Dragged }) => `Picked up ${name(active.id)}.`,
    onDragOver: ({ active, over }: { active: Dragged; over: Dragged | null }) =>
      over
        ? `${name(active.id)} is over ${place(over.id)}.`
        : `${name(active.id)} is not over a cell.`,
    onDragEnd: ({ active, over }: { active: Dragged; over: Dragged | null }) =>
      over
        ? `Dropped ${name(active.id)} on ${place(over.id)}.`
        : `${name(active.id)} did not move.`,
    onDragCancel: ({ active }: { active: Dragged }) => `Cancelled moving ${name(active.id)}.`,
  }
}
