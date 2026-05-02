import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { ConfigProvider, theme } from 'antd'
import AppLayout     from './components/AppLayout'
import Dashboard     from './pages/Dashboard'
import Collect       from './pages/Collect'
import MediaLibrary  from './pages/MediaLibrary'
import Sessions      from './pages/Sessions'
import Segments      from './pages/Segments'
import Training      from './pages/Training'
import Config        from './pages/Config'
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
        <Route path="/collect"  element={<Collect />} />
        <Route path="/media"    element={<MediaLibrary />} />
        <Route path="/sessions" element={<Sessions />} />
        <Route path="/segments" element={<Segments />} />
        <Route path="/training" element={<Training />} />
        <Route path="/config"   element={<Config />} />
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
