import { useEffect, useState } from 'react'

/** The current time, updated every `tickMs` (a minute by default) so countdowns stay fresh. */
export function useNow(tickMs = 60_000): number {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), tickMs)
    return () => clearInterval(timer)
  }, [tickMs])
  return now
}
