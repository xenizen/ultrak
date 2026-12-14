import { useQuery } from '@tanstack/react-query'
import { COLUMN_LABELS, LANE_LABELS, LANES, fetchBoard } from './api'

export default function App() {
  const { data: board, error, isPending } = useQuery({ queryKey: ['board'], queryFn: fetchBoard })

  if (isPending) return <p className="status">Loading board…</p>
  if (error) return <p className="status error">{error.message}</p>

  return (
    <main>
      <h1>{board.name}</h1>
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
              <div key={column} className={`cell lane-${lane}`} role="gridcell">
                {lanes[lane].map((card) => (
                  <article key={card.id} className={card.blocked ? 'card blocked' : 'card'}>
                    <strong>{card.title}</strong>
                    {card.hero && <span className="hero">{card.hero}</span>}
                  </article>
                ))}
              </div>
            ))}
          </div>
        ))}
      </div>
    </main>
  )
}
