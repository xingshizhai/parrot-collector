import { Button } from 'antd'
import { PlayCircleOutlined, PauseCircleOutlined } from '@ant-design/icons'
import { useRef, useState } from 'react'

export default function AudioPlayer({ segmentId, duration_ms }) {
  const audioRef = useRef(null)
  const [playing, setPlaying] = useState(false)

  const toggle = () => {
    if (!audioRef.current) return
    if (playing) { audioRef.current.pause(); setPlaying(false) }
    else         { audioRef.current.play();  setPlaying(true)  }
  }

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      <audio ref={audioRef} src={`/api/segments/${segmentId}/audio`}
             onEnded={() => setPlaying(false)} />
      <Button size="small" shape="circle"
              icon={playing ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
              onClick={toggle} />
      <span style={{ fontSize: 12, color: '#8b949e' }}>
        {duration_ms ? `${(duration_ms / 1000).toFixed(1)}s` : ''}
      </span>
    </div>
  )
}
