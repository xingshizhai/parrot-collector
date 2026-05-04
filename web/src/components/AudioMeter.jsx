// web/src/components/AudioMeter.jsx
// Audio level comes from the 2-second device poll (status.audio_level_db).
// The MPEG-TS architecture embeds audio in the mux; there are no separate
// per-frame audio level events from the device.
export default function AudioMeter({ level = -60 }) {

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
