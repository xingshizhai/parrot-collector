// web/src/components/MjpegPlayer.jsx
import { useState, useEffect, useRef } from 'react'

export default function MjpegPlayer({ src = '', style = {} }) {
  const [key,     setKey]     = useState(0)
  const [error,   setError]   = useState(false)
  const [loaded,  setLoaded]  = useState(false)
  const retryRef = useRef(null)

  // Reset state when src changes (device connect/disconnect)
  useEffect(() => {
    setKey(0)
    setError(false)
    setLoaded(false)
    clearTimeout(retryRef.current)
  }, [src])

  useEffect(() => {
    return () => { if (retryRef.current) clearTimeout(retryRef.current) }
  }, [])

  const handleError = () => {
    // Don't retry if there is no src — avoids infinite error loop when offline
    if (!src) return
    setError(true)
    setLoaded(false)
    clearTimeout(retryRef.current)
    retryRef.current = setTimeout(() => {
      setKey(k => k + 1)
      setError(false)
    }, 3000)
  }

  const placeholder = (text, color = '#8b949e') => (
    <div style={{
      position: 'absolute', inset: 0, minHeight: 200,
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      color, fontSize: 13,
    }}>{text}</div>
  )

  return (
    <div style={{ position: 'relative', background: '#0d1117',
                  borderRadius: 6, overflow: 'hidden', ...style }}>
      {src ? (
        <img
          key={key}
          src={src}
          onLoad={() => setLoaded(true)}
          onError={handleError}
          style={{ width: '100%', display: 'block',
                   objectFit: 'contain', minHeight: 200 }}
          alt="live preview"
        />
      ) : (
        <div style={{ minHeight: 200 }} />
      )}
      {src && !loaded && !error && placeholder('连接预览流...')}
      {src && error && placeholder('预览不可用，3s 后重试', '#ffa657')}
      {!src && placeholder('设备未连接')}
    </div>
  )
}
