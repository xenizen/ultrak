export type BoardColumn = 'planning' | 'working' | 'reviewing' | 'deployed'
export type Lane = 'on_track' | 'risk'

export interface CardSummary {
  id: string
  title: string
  hero: string
  column: BoardColumn
  lane: Lane
  position: number
  blocked: boolean
  when_days: number
  due_at: string | null
  deployed_at: string | null
}

export interface Board {
  id: string
  name: string
  columns: { column: BoardColumn; lanes: Record<Lane, CardSummary[]> }[]
}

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

export const LANES: Lane[] = ['on_track', 'risk']

export async function fetchBoard(): Promise<Board> {
  const response = await fetch('/api/board')
  if (!response.ok) {
    throw new Error(`Could not load the board (HTTP ${response.status})`)
  }
  return response.json()
}
