// web/src/components/MjpegPlayer.jsx
import { useState, useEffect, useRef } from 'react'

export default function MjpegPlayer({ src = '/api/stream.mjpeg', style = {} }) {
  const [key,     setKey]     = useState(0)
  const [error,   setError]   = useState(false)
  const [loaded,  setLoaded]  = useState(false)
  const retryRef = useRef(null)

  useEffect(() => {
    return () => { if (retryRef.current) clearTimeout(retryRef.current) }
  }, [])

  const handleError = () => {
    setError(true)
    setLoaded(false)
    clearTimeout(retryRef.current)
    retryRef.current = setTimeout(() => {
      setKey(k => k + 1)
      setError(false)
    }, 3000)
  }

  return (
    <div style={{ position: 'relative', background: '#0d1117',
                  borderRadius: 6, overflow: 'hidden', ...style }}>
      <img
        key={key}
        src={src}
        onLoad={() => setLoaded(true)}
        onError={handleError}
        style={{ width: '100%', display: 'block',
                 objectFit: 'contain', minHeight: 200 }}
        alt="live preview"
      />
      {!loaded && !error && (
        <div style={{
          position: 'absolute', inset: 0,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          color: '#8b949e', fontSize: 13,
        }}>
          连接预览流...
        </div>
      )}
      {error && (
        <div style={{
          position: 'absolute', inset: 0,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          color: '#ffa657', fontSize: 13,
        }}>
          预览不可用，3s 后重试
        </div>
      )}
    </div>
  )
}
