import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 10000,
})

api.interceptors.response.use(
  r => r.data,
  err => Promise.reject(err?.response?.data ?? err)
)

export default api
