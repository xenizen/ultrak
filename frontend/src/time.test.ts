import { describe, expect, it } from 'vitest'
import { countdown, formatDuration } from './time'

const NOW = Date.parse('2026-12-10T12:00:00Z')
const HOUR = 60 * 60 * 1000
const DAY = 24 * HOUR
const due = (offsetMs: number) => new Date(NOW + offsetMs).toISOString()

describe('countdown', () => {
  it('shows nothing before the countdown starts or once deployed', () => {
    expect(countdown({ due_at: null, column: 'planning' }, NOW)).toBeNull()
    expect(countdown({ due_at: due(DAY), column: 'deployed' }, NOW)).toBeNull()
  })

  it('counts days left, to the nearest day', () => {
    expect(countdown({ due_at: due(3 * DAY - HOUR), column: 'working' }, NOW)).toEqual({
      label: '3 days left',
      overdue: false,
    })
    expect(countdown({ due_at: due(3 * DAY + HOUR), column: 'working' }, NOW)?.label).toBe(
      '3 days left',
    )
    expect(countdown({ due_at: due(DAY), column: 'working' }, NOW)?.label).toBe('1 day left')
    expect(countdown({ due_at: due(5 * HOUR), column: 'reviewing' }, NOW)?.label).toBe('Due today')
  })

  it('counts days over once past due', () => {
    expect(countdown({ due_at: due(-HOUR), column: 'working' }, NOW)).toEqual({
      label: '1 day over',
      overdue: true,
    })
    expect(countdown({ due_at: due(-2 * DAY), column: 'planning' }, NOW)?.label).toBe('2 days over')
    expect(countdown({ due_at: due(-DAY - HOUR), column: 'working' }, NOW)?.label).toBe(
      '1 day over',
    )
  })
})

describe('formatDuration', () => {
  it('uses minutes, hours and days', () => {
    expect(formatDuration(10 * 60 * 1000)).toBe('10 minutes')
    expect(formatDuration(HOUR)).toBe('1 hour')
    expect(formatDuration(5 * HOUR)).toBe('5 hours')
    expect(formatDuration(2 * DAY)).toBe('2 days')
    expect(formatDuration(DAY + 3 * HOUR)).toBe('1 day 3 hours')
  })
})
