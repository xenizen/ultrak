import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  COLUMN_LABELS,
  LANE_LABELS,
  addComment,
  deleteCard,
  fetchCard,
  updateCard,
  type CardDetail,
  type CardFields,
} from './api'
import { countdown, formatDuration } from './time'
import { useNow } from './useNow'

const TEXT_FIELDS: { name: 'why' | 'what' | 'how' | 'however'; label: string; hint: string }[] = [
  { name: 'why', label: 'Why', hint: 'Reason for the work' },
  { name: 'what', label: 'What', hint: 'Definition of the work' },
  { name: 'how', label: 'How', hint: 'How it will work' },
  { name: 'however', label: 'However', hint: 'QA comments or results' },
]

function fieldsOf(card: CardDetail): CardFields {
  const { title, hero, why, what, how, when_days, however, blocked } = card
  return { title, hero, why, what, how, when_days, however, blocked }
}

function changedFields(original: CardFields, draft: CardFields): Partial<CardFields> {
  const changes: Partial<CardFields> = {}
  for (const key of Object.keys(draft) as (keyof CardFields)[]) {
    if (draft[key] !== original[key]) (changes as Record<string, unknown>)[key] = draft[key]
  }
  return changes
}

const formatTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

interface CardPanelProps {
  cardId: string
  onClose: () => void
  onError: (message: string) => void
}

export default function CardPanel({ cardId, onClose, onError }: CardPanelProps) {
  const queryClient = useQueryClient()
  const {
    data: card,
    error,
    isPending,
  } = useQuery({
    queryKey: ['card', cardId],
    queryFn: () => fetchCard(cardId),
  })

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <aside className={card?.blocked ? 'panel blocked' : 'panel'} aria-label="Card detail">
      <div className="panel-top">
        <span className="card-key">{card?.key}</span>
        <button type="button" className="secondary" onClick={onClose} aria-label="Close card">
          ✕
        </button>
      </div>
      {isPending && <p>Loading card…</p>}
      {error && <p className="error">{error.message}</p>}
      {card && (
        <>
          {/* Remount the form whenever the server copy changes, so it always starts fresh. */}
          <CardForm
            key={`${card.id}:${card.version}`}
            card={card}
            onSaved={() => {
              void queryClient.invalidateQueries({ queryKey: ['board'] })
            }}
            onDeleted={() => {
              void queryClient.invalidateQueries({ queryKey: ['board'] })
              onClose()
            }}
            onError={onError}
          />
          <Timeline card={card} />
          <RiskHistory card={card} />
          <Notes card={card} />
          <History card={card} />
        </>
      )}
    </aside>
  )
}

function CardForm({
  card,
  onSaved,
  onDeleted,
  onError,
}: {
  card: CardDetail
  onSaved: () => void
  onDeleted: () => void
  onError: (message: string) => void
}) {
  const queryClient = useQueryClient()
  const original = fieldsOf(card)
  const [draft, setDraft] = useState<CardFields>(original)
  const [conflict, setConflict] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const changes = changedFields(original, draft)
  const dirty = Object.keys(changes).length > 0
  const valid =
    draft.title.trim() !== '' && Number.isInteger(draft.when_days) && draft.when_days >= 1

  const save = useMutation({
    mutationFn: () => updateCard(card.id, changes, card.version),
    onSuccess: (saved) => {
      queryClient.setQueryData<CardDetail>(['card', card.id], (old) =>
        old ? { ...old, ...saved } : old,
      )
      onSaved()
    },
    onError: (err) => {
      if (err instanceof ApiError && err.code === 'version_conflict') setConflict(err.message)
      else onError(err.message)
    },
  })

  const remove = useMutation({
    mutationFn: () => deleteCard(card.id, card.version),
    onSuccess: onDeleted,
    onError: (err) => {
      setConfirmDelete(false)
      if (err instanceof ApiError && err.code === 'version_conflict') setConflict(err.message)
      else onError(err.message)
    },
  })

  const set = <K extends keyof CardFields>(name: K, value: CardFields[K]) =>
    setDraft((d) => ({ ...d, [name]: value }))

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (dirty && valid) save.mutate()
  }

  return (
    <form className="card-form" onSubmit={submit}>
      <p className="where">
        {COLUMN_LABELS[card.column]} · {LANE_LABELS[card.lane]}
      </p>
      <label>
        Title
        <input
          value={draft.title}
          maxLength={200}
          required
          onChange={(e) => set('title', e.target.value)}
        />
      </label>
      <label>
        Hero
        <input
          value={draft.hero}
          maxLength={200}
          placeholder="Who is doing it"
          onChange={(e) => set('hero', e.target.value)}
        />
      </label>
      {TEXT_FIELDS.slice(0, 3).map(({ name, label, hint }) => (
        <label key={name}>
          {label}
          <textarea
            rows={3}
            value={draft[name]}
            placeholder={hint}
            onChange={(e) => set(name, e.target.value)}
          />
        </label>
      ))}
      <label>
        When (days)
        <input
          type="number"
          min={1}
          step={1}
          value={Number.isNaN(draft.when_days) ? '' : draft.when_days}
          onChange={(e) => set('when_days', e.target.valueAsNumber)}
        />
      </label>
      {TEXT_FIELDS.slice(3).map(({ name, label, hint }) => (
        <label key={name}>
          {label}
          <textarea
            rows={3}
            value={draft[name]}
            placeholder={hint}
            onChange={(e) => set(name, e.target.value)}
          />
        </label>
      ))}
      <label className="checkbox">
        <input
          type="checkbox"
          checked={draft.blocked}
          onChange={(e) => set('blocked', e.target.checked)}
        />
        Blocked
      </label>

      {conflict && (
        <div className="conflict" role="alert">
          <p>{conflict}</p>
          <button
            type="button"
            onClick={() => {
              void queryClient.invalidateQueries({ queryKey: ['card', card.id] })
              void queryClient.invalidateQueries({ queryKey: ['board'] })
            }}
          >
            Load the latest version
          </button>
        </div>
      )}

      <div className="row">
        <button type="submit" disabled={!dirty || !valid || save.isPending}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        <button
          type="button"
          className="secondary"
          disabled={!dirty}
          onClick={() => setDraft(original)}
        >
          Discard changes
        </button>
        <span className="spacer" />
        {confirmDelete ? (
          <>
            <button
              type="button"
              className="danger"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Confirm delete
            </button>
            <button type="button" className="secondary" onClick={() => setConfirmDelete(false)}>
              Keep
            </button>
          </>
        ) : (
          <button type="button" className="danger-quiet" onClick={() => setConfirmDelete(true)}>
            Delete card
          </button>
        )}
      </div>
    </form>
  )
}

function Notes({ card }: { card: CardDetail }) {
  const queryClient = useQueryClient()
  const [body, setBody] = useState('')
  const add = useMutation({
    mutationFn: () => addComment(card.id, body.trim()),
    onSuccess: (comment) => {
      setBody('')
      queryClient.setQueryData<CardDetail>(['card', card.id], (old) =>
        old
          ? { ...old, comments: [...old.comments, comment], comment_count: old.comment_count + 1 }
          : old,
      )
      void queryClient.invalidateQueries({ queryKey: ['board'] })
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (body.trim()) add.mutate()
  }

  return (
    <section className="notes" aria-label="Notes">
      <h3>Notes</h3>
      {card.comments.length === 0 && <p className="quiet">No notes yet.</p>}
      <ol>
        {card.comments.map((c) => (
          <li key={c.id}>
            <div className="note-meta">
              <strong>{c.author || 'Someone'}</strong>
              {c.source !== 'web' && <span className="source">{c.source}</span>}
              <time dateTime={c.created_at}>{formatTime(c.created_at)}</time>
            </div>
            <p>{c.body}</p>
          </li>
        ))}
      </ol>
      <form onSubmit={submit}>
        <label className="visually-hidden" htmlFor="new-note">
          New note
        </label>
        <textarea
          id="new-note"
          rows={2}
          placeholder="Add a note"
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
        {add.error && <p className="error">{add.error.message}</p>}
        <button type="submit" disabled={!body.trim() || add.isPending}>
          Add note
        </button>
      </form>
    </section>
  )
}

function History({ card }: { card: CardDetail }) {
  if (card.moves.length === 0) return null
  return (
    <section className="history" aria-label="Move history">
      <h3>Moves</h3>
      <ol>
        {[...card.moves].reverse().map((m) => (
          <li key={m.id}>
            {COLUMN_LABELS[m.from_column]} · {LANE_LABELS[m.from_lane]} →{' '}
            {COLUMN_LABELS[m.to_column]} · {LANE_LABELS[m.to_lane]}
            <span className="quiet">
              {' '}
              {m.actor || m.source}, <time dateTime={m.moved_at}>{formatTime(m.moved_at)}</time>
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}

const FINISH_LABELS = { early: 'early', on_time: 'on time', late: 'late' } as const

/** The server-stamped times. Read only: nobody can edit them, not even through the API. */
function Timeline({ card }: { card: CardDetail }) {
  const now = useNow()
  const chip = countdown(card, now)
  const riskTook =
    card.risk_marked_at && card.risk_ended_at
      ? Date.parse(card.risk_ended_at) - Date.parse(card.risk_marked_at)
      : null
  const rows: [string, string | null, string?][] = [
    ['Started working', card.working_started_at],
    ['Due', card.due_at, chip?.label],
    ['Left Planning', card.left_planning_at],
    ['Left Working', card.left_working_at],
    ['Left Reviewing', card.left_reviewing_at],
    [
      'Deployed',
      card.deployed_at,
      card.finish
        ? card.finish === 'early'
          ? `${card.days_early} day${card.days_early === 1 ? '' : 's'} early`
          : FINISH_LABELS[card.finish]
        : undefined,
    ],
    ['Left Deployed', card.left_deployed_at],
    ['Risk marked', card.risk_marked_at],
    [
      'Risk ended',
      card.risk_ended_at,
      riskTook !== null && riskTook >= 0 ? `resolved in ${formatDuration(riskTook)}` : undefined,
    ],
  ]
  return (
    <section className="timeline" aria-label="Timeline">
      <h3>Timeline</h3>
      <dl>
        {rows.map(([label, value, note]) => (
          <div key={label} className={value ? '' : 'empty'}>
            <dt>{label}</dt>
            <dd>
              {value ? <time dateTime={value}>{formatTime(value)}</time> : '—'}
              {value && note && <span className="quiet"> · {note}</span>}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function RiskHistory({ card }: { card: CardDetail }) {
  if (card.risk_periods.length === 0) return null
  return (
    <section className="risk-history" aria-label="Risk history">
      <h3>Risk history</h3>
      <ol>
        {[...card.risk_periods].reverse().map((p) => (
          <li key={p.id}>
            <p>{p.reason}</p>
            <span className="quiet">
              {p.source === 'auto' ? 'Automatic' : p.actor || 'Someone'},{' '}
              <time dateTime={p.marked_at}>{formatTime(p.marked_at)}</time>
              {p.ended_at
                ? ` · resolved in ${formatDuration(Date.parse(p.ended_at) - Date.parse(p.marked_at))}`
                : ' · open'}
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}
