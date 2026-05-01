import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { ConfigProvider, theme } from 'antd'
import AppLayout from './components/AppLayout'
import Dashboard from './pages/Dashboard'
import api from './api/client'

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 5000, retry: 1 } }
})

function AppWithLayout() {
  const { data: dash } = useQuery({
    queryKey: ['dashboard'],
    queryFn:  () => api.get('/dashboard'),
    refetchInterval: 10000,
  })

  return (
    <AppLayout services={dash?.services ?? []}>
      <Routes>
        <Route path="/"         element={<Dashboard />} />
        <Route path="/sessions" element={<div style={{ color: '#8b949e' }}>Sessions — Phase 2.4</div>} />
        <Route path="/segments" element={<div style={{ color: '#8b949e' }}>Segments — Phase 2.4</div>} />
        <Route path="/training" element={<div style={{ color: '#8b949e' }}>Training — Phase 2.4</div>} />
        <Route path="/config"   element={<div style={{ color: '#8b949e' }}>Config — Phase 2.4</div>} />
      </Routes>
    </AppLayout>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ConfigProvider theme={{ algorithm: theme.darkAlgorithm }}>
        <BrowserRouter>
          <AppWithLayout />
        </BrowserRouter>
      </ConfigProvider>
    </QueryClientProvider>
  )
}
