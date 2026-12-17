import { useEffect, useRef, useState, type FormEvent } from 'react'
import { COLUMN_LABELS, type CardSummary, type MoveTarget } from './api'

interface RiskDialogProps {
  card: CardSummary
  target: MoveTarget
  onSave: (reason: string) => void
  onCancel: () => void
}

/** Asks why a card is at risk. Cancelling cancels the move. */
export default function RiskDialog({ card, target, onSave, onCancel }: RiskDialogProps) {
  const [reason, setReason] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    input.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onCancel()
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [onCancel])

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (reason.trim()) onSave(reason.trim())
  }

  return (
    <div className="backdrop" onClick={onCancel}>
      <form
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="risk-title"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="risk-title">
          Move {card.key} to {COLUMN_LABELS[target.column]} · Risk
        </h2>
        <label>
          Why is it at risk?
          <textarea
            ref={input}
            rows={3}
            maxLength={500}
            required
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <div className="row">
          <button type="submit" disabled={!reason.trim()}>
            Save
          </button>
          <button type="button" className="secondary" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  )
}
