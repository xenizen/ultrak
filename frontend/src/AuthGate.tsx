import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { fetchAuthStatus, signIn, type AuthStatus } from './api'

interface AuthGateProps {
  children: (access: AuthStatus) => ReactNode
}

/** Shows the sign-in form until the browser has a session (or auth is off). */
export default function AuthGate({ children }: AuthGateProps) {
  const { data, error, isPending } = useQuery({ queryKey: ['auth'], queryFn: fetchAuthStatus })
  if (isPending) return <p className="status">Loading…</p>
  if (error) return <p className="status error">{error.message}</p>
  if (!data.signed_in) return <SignIn passwordSet={data.password_set} />
  return <>{children(data)}</>
}

function SignIn({ passwordSet }: { passwordSet: boolean }) {
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setProblem(null)
    try {
      await signIn(password)
      await queryClient.invalidateQueries()
    } catch (err) {
      setProblem(err instanceof Error ? err.message : 'Could not sign in')
      setBusy(false)
    }
  }

  return (
    <main className="sign-in">
      <form className="dialog" onSubmit={submit} aria-labelledby="sign-in-title">
        <h1 id="sign-in-title">UltraK</h1>
        {passwordSet ? (
          <>
            <label>
              Board password
              <input
                type="password"
                autoComplete="current-password"
                autoFocus
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            {problem && (
              <p className="error" role="alert">
                {problem}
              </p>
            )}
            <div className="row">
              <button type="submit" disabled={busy || !password}>
                Sign in
              </button>
            </div>
          </>
        ) : (
          <p>
            Web sign-in is off because no board password is set. Set <code>BOARD_PASSWORD</code> on
            the server.
          </p>
        )}
      </form>
    </main>
  )
}
