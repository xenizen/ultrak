import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import AuthGate from './AuthGate.tsx'
import { ApiError } from './api'
import './index.css'

// A 401 anywhere means the session ended (expired, signed out elsewhere, password changed):
// re-check, which brings back the sign-in form.
const onError = (error: Error) => {
  if (error instanceof ApiError && error.status === 401)
    void queryClient.invalidateQueries({ queryKey: ['auth'] })
}

const queryClient: QueryClient = new QueryClient({
  // Refresh on focus is the v1 answer to "is real-time needed?" (live updates arrive in Phase 6).
  defaultOptions: { queries: { refetchOnWindowFocus: true } },
  queryCache: new QueryCache({ onError }),
  mutationCache: new MutationCache({ onError }),
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthGate>{(access) => <App access={access} />}</AuthGate>
    </QueryClientProvider>
  </StrictMode>,
)
