// web/src/components/AudioMeter.jsx
import { useState } from 'react'
import { useSSE } from '../hooks/useSSE'

export default function AudioMeter() {
  const [level, setLevel] = useState(-60)

  useSSE(evt => {
    if (typeof evt.audio_level === 'number') setLevel(evt.audio_level)
    if (typeof evt.audio_level_db === 'number') setLevel(evt.audio_level_db)
  })

  const pct    = Math.max(0, Math.min(100, (level + 60) / 60 * 100))
  const color  = pct > 80 ? '#ff7b72' : pct > 50 ? '#ffa657' : '#3fb950'

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8,
                  padding: '6px 10px' }}>
      <span style={{ fontSize: 11, color: '#8b949e', flexShrink: 0 }}>音频</span>
      <div style={{ flex: 1, height: 6, background: '#21262d',
                    borderRadius: 3, overflow: 'hidden' }}>
        <div style={{
          width: `${pct}%`, height: '100%',
          background: color, borderRadius: 3,
          transition: 'width 0.1s ease',
        }} />
      </div>
      <span style={{ fontSize: 11, color: '#8b949e', fontFamily: 'monospace',
                     flexShrink: 0, minWidth: 60 }}>
        {level.toFixed(1)} dBFS
      </span>
    </div>
  )
}
