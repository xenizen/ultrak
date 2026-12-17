import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'
import BoardView from './BoardView'
import CardPanel from './CardPanel'
import RiskDialog from './RiskDialog'
import {
  createCard,
  fetchBoard,
  getActorName,
  moveCard,
  setActorName,
  type Board,
  type CardSummary,
  type MoveTarget,
} from './api'
import { applyMove, needsRiskReason } from './boardState'

const CELEBRATION_MS = 2400
const TOAST_MS = 5000

const deployedEarly = (key: string, n: number) =>
  `${key} deployed ${n} day${n === 1 ? '' : 's'} early 🎉`

export default function App() {
  const queryClient = useQueryClient()
  const { data: board, error, isPending } = useQuery({ queryKey: ['board'], queryFn: fetchBoard })
  const [openCardId, setOpenCardId] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actor, setActor] = useState(getActorName)
  const [pendingRisk, setPendingRisk] = useState<{ card: CardSummary; target: MoveTarget } | null>(
    null,
  )
  const [toast, setToast] = useState<string | null>(null)
  const [celebrating, setCelebrating] = useState<string | null>(null)

  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => setToast(null), TOAST_MS)
    return () => clearTimeout(timer)
  }, [toast])

  useEffect(() => {
    if (!celebrating) return
    const timer = setTimeout(() => setCelebrating(null), CELEBRATION_MS)
    return () => clearTimeout(timer)
  }, [celebrating])

  // Moves feel instant: the card moves at once and rolls back if the server refuses.
  const move = useMutation({
    mutationFn: ({ card, target }: { card: CardSummary; target: MoveTarget }) =>
      moveCard(card.id, target, card.version),
    onMutate: async ({ card, target }) => {
      await queryClient.cancelQueries({ queryKey: ['board'] })
      const previous = queryClient.getQueryData<Board>(['board'])
      if (previous) queryClient.setQueryData(['board'], applyMove(previous, card.id, target))
      return { previous }
    },
    onSuccess: (moved) => {
      if (moved.early_finish && moved.days_early) {
        setToast(deployedEarly(moved.key, moved.days_early))
        setCelebrating(moved.id)
      }
    },
    onError: (err, { card }, context) => {
      if (context?.previous) queryClient.setQueryData(['board'], context.previous)
      setNotice(`${card.key} was not moved. ${err.message}`)
    },
    onSettled: (_data, _err, { card }) => {
      void queryClient.invalidateQueries({ queryKey: ['board'] })
      void queryClient.invalidateQueries({ queryKey: ['card', card.id] })
    },
  })

  const create = useMutation({
    mutationFn: (title: string) => createCard({ title }),
    onSuccess: (card) => {
      void queryClient.invalidateQueries({ queryKey: ['board'] })
      setOpenCardId(card.id)
    },
    onError: (err) => setNotice(err.message),
  })

  const { mutate: mutateMove } = move
  // A move from On Track into Risk asks for a reason first; cancelling cancels the move.
  const handleMove = useCallback(
    (card: CardSummary, target: MoveTarget) => {
      if (needsRiskReason(card, target) && !target.reason) setPendingRisk({ card, target })
      else mutateMove({ card, target })
    },
    [mutateMove],
  )
  const closePanel = useCallback(() => setOpenCardId(null), [])
  const cancelRisk = useCallback(() => setPendingRisk(null), [])

  if (isPending) return <p className="status">Loading board…</p>
  if (error) return <p className="status error">{error.message}</p>

  return (
    <div className={openCardId ? 'layout with-panel' : 'layout'}>
      <main>
        <header className="top">
          <h1>{board.name}</h1>
          <label className="actor">
            Your name
            <input
              value={actor}
              maxLength={100}
              placeholder="Shown on your notes and moves"
              onChange={(e) => {
                setActor(e.target.value)
                setActorName(e.target.value)
              }}
            />
          </label>
        </header>
        {notice && (
          <div className="notice" role="alert">
            <span>{notice}</span>
            <button type="button" className="secondary" onClick={() => setNotice(null)}>
              Dismiss
            </button>
          </div>
        )}
        <BoardView
          board={board}
          celebrating={celebrating}
          onMove={handleMove}
          onOpen={setOpenCardId}
          onCreate={(title) => create.mutateAsync(title)}
        />
      </main>
      {openCardId && (
        <CardPanel key={openCardId} cardId={openCardId} onClose={closePanel} onError={setNotice} />
      )}
      {pendingRisk && (
        <RiskDialog
          card={pendingRisk.card}
          target={pendingRisk.target}
          onCancel={cancelRisk}
          onSave={(reason) => {
            mutateMove({ card: pendingRisk.card, target: { ...pendingRisk.target, reason } })
            setPendingRisk(null)
          }}
        />
      )}
      <div className="toast-area" role="status" aria-live="polite">
        {toast && <div className="toast">{toast}</div>}
      </div>
    </div>
  )
}
