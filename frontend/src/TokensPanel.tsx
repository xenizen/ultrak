import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import {
  createToken,
  fetchTokens,
  revokeToken,
  type ApiToken,
  type CreatedToken,
  type TokenScope,
} from './api'

interface TokensPanelProps {
  onClose: () => void
}

const EXPIRY_CHOICES: { label: string; days: number | null }[] = [
  { label: '30 days', days: 30 },
  { label: '90 days', days: 90 },
  { label: '1 year', days: 365 },
  { label: 'Never', days: null },
]

const date = (value: string | null) => (value ? new Date(value).toLocaleDateString() : '')

function tokenState(token: ApiToken): string {
  if (token.revoked_at) return `Revoked ${date(token.revoked_at)}`
  if (token.expires_at && new Date(token.expires_at) <= new Date()) return 'Expired'
  return token.expires_at ? `Expires ${date(token.expires_at)}` : 'Never expires'
}

/** Create and revoke the API tokens that Claude and scripts use. */
export default function TokensPanel({ onClose }: TokensPanelProps) {
  const queryClient = useQueryClient()
  const { data: tokens, error } = useQuery({ queryKey: ['tokens'], queryFn: fetchTokens })
  const [name, setName] = useState('Claude')
  const [scopes, setScopes] = useState<TokenScope[]>(['read', 'write'])
  const [source, setSource] = useState<'claude' | 'api'>('claude')
  const [expiry, setExpiry] = useState(1)
  const [created, setCreated] = useState<CreatedToken | null>(null)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const create = useMutation({
    mutationFn: createToken,
    onSuccess: (token) => {
      setCreated(token)
      setCopied(false)
      void queryClient.invalidateQueries({ queryKey: ['tokens'] })
    },
  })
  const revoke = useMutation({
    mutationFn: revokeToken,
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ['tokens'] }),
  })

  const toggle = (scope: TokenScope) =>
    setScopes((current) =>
      current.includes(scope) ? current.filter((s) => s !== scope) : [...current, scope],
    )

  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate({
      name: name.trim(),
      scopes,
      source,
      expires_in_days: EXPIRY_CHOICES[expiry].days,
    })
  }

  const mcpUrl = `${window.location.origin}/mcp`
  const command = created
    ? `claude mcp add --transport http ultrak ${mcpUrl} --header "Authorization: Bearer ${created.token}"`
    : ''

  return (
    <aside className="panel" aria-label="API tokens">
      <div className="panel-top">
        <h2>API tokens</h2>
        <button type="button" className="secondary" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="quiet">
        Tokens let Claude and scripts use the board through the API and the MCP server at{' '}
        <code>{mcpUrl}</code>. Changes made with a token show its name.
      </p>

      <form className="card-form" onSubmit={submit} aria-label="New token">
        <h3>New token</h3>
        <label>
          Name
          <input value={name} maxLength={100} required onChange={(e) => setName(e.target.value)} />
        </label>
        <fieldset className="row">
          <legend>Can</legend>
          {(['read', 'write', 'delete'] as TokenScope[]).map((scope) => (
            <label key={scope} className="checkbox">
              <input
                type="checkbox"
                checked={scopes.includes(scope)}
                onChange={() => toggle(scope)}
              />
              {scope}
            </label>
          ))}
        </fieldset>
        <label>
          Used by
          <select value={source} onChange={(e) => setSource(e.target.value as 'claude' | 'api')}>
            <option value="claude">Claude</option>
            <option value="api">A script</option>
          </select>
        </label>
        <label>
          Expires after
          <select value={expiry} onChange={(e) => setExpiry(Number(e.target.value))}>
            {EXPIRY_CHOICES.map((choice, i) => (
              <option key={choice.label} value={i}>
                {choice.label}
              </option>
            ))}
          </select>
        </label>
        <div className="row">
          <button type="submit" disabled={create.isPending || !name.trim() || scopes.length === 0}>
            Create token
          </button>
        </div>
        {create.error && (
          <p className="error" role="alert">
            {create.error.message}
          </p>
        )}
      </form>

      {created && (
        <section className="new-token" aria-label="Your new token">
          <h3>Copy it now: it is shown only once</h3>
          <code className="secret">{created.token}</code>
          <p className="quiet">To connect Claude Code, run:</p>
          <code className="secret">{command}</code>
          <div className="row">
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard?.writeText(command).then(() => setCopied(true))
              }}
            >
              {copied ? 'Copied' : 'Copy command'}
            </button>
            <button type="button" className="secondary" onClick={() => setCreated(null)}>
              Done
            </button>
          </div>
        </section>
      )}

      <section aria-label="Tokens">
        <h3>Tokens</h3>
        {error && <p className="error">{error.message}</p>}
        {tokens?.length === 0 && <p className="quiet">No tokens yet.</p>}
        <ul className="token-list">
          {tokens?.map((token) => (
            <li key={token.id} className={token.revoked_at ? 'revoked' : undefined}>
              <div>
                <strong>{token.name}</strong> <code>{token.prefix}…</code>
                <div className="quiet">
                  {token.scopes.join(', ')} · {token.source} · {tokenState(token)}
                  {token.last_used_at ? ` · last used ${date(token.last_used_at)}` : ''}
                </div>
              </div>
              {!token.revoked_at && (
                <button
                  type="button"
                  className="danger-quiet"
                  disabled={revoke.isPending}
                  onClick={() => revoke.mutate(token.id)}
                >
                  Revoke
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
    </aside>
  )
}
