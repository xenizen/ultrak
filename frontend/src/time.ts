import type { CardSummary } from './api'

const DAY = 24 * 60 * 60 * 1000
const HOUR = 60 * 60 * 1000

const days = (n: number) => `${n} day${n === 1 ? '' : 's'}`

export interface Countdown {
  label: string
  overdue: boolean
}

/**
 * The countdown chip for a card: "3 days left", "Due today" or "2 days over". Days left
 * are rounded to the nearest day, so a 3-day card that just started reads 3 even if this
 * browser's clock is a little behind the server's. None before the countdown starts (first entry to
 * Working) or once the card is Deployed.
 */
export function countdown(
  card: Pick<CardSummary, 'due_at' | 'column'>,
  now: number,
): Countdown | null {
  if (!card.due_at || card.column === 'deployed') return null
  const left = Date.parse(card.due_at) - now
  if (left >= 0) {
    const whole = Math.round(left / DAY)
    return { label: whole === 0 ? 'Due today' : `${days(whole)} left`, overdue: false }
  }
  return { label: `${days(Math.max(1, Math.round(-left / DAY)))} over`, overdue: true }
}

/** A length of time in words: "45 minutes", "5 hours", "2 days 3 hours". */
export function formatDuration(ms: number): string {
  if (ms < HOUR) {
    const minutes = Math.max(1, Math.round(ms / 60000))
    return `${minutes} minute${minutes === 1 ? '' : 's'}`
  }
  const wholeDays = Math.floor(ms / DAY)
  const hours = Math.round((ms % DAY) / HOUR)
  const hourText = `${hours} hour${hours === 1 ? '' : 's'}`
  if (wholeDays === 0) return hourText
  return hours === 0 ? days(wholeDays) : `${days(wholeDays)} ${hourText}`
}
