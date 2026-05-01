import { useEffect, useRef } from 'react'

export default function TrainingChart({ history = [] }) {
  const ref = useRef(null)

  useEffect(() => {
    const canvas = ref.current
    if (!canvas || history.length < 2) return
    const ctx = canvas.getContext('2d')
    const W = canvas.width, H = canvas.height
    ctx.clearRect(0, 0, W, H)
    ctx.fillStyle = '#0d1117'
    ctx.fillRect(0, 0, W, H)

    const losses = history.map(h => h.val_loss ?? h.loss ?? 0)
    const maxL   = Math.max(...losses, 0.01)
    const minL   = Math.min(...losses, 0)
    const n      = history.length

    ctx.strokeStyle = '#58a6ff'
    ctx.lineWidth   = 2
    ctx.beginPath()
    history.forEach((_, i) => {
      const x = (i / (n - 1)) * (W - 20) + 10
      const y = H - 10 - ((losses[i] - minL) / (maxL - minL + 1e-9)) * (H - 20)
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)
    })
    ctx.stroke()

    const last = history[history.length - 1]
    ctx.fillStyle = '#8b949e'
    ctx.font      = '11px monospace'
    ctx.fillText(
      `loss: ${(last.val_loss ?? 0).toFixed(3)}  acc: ${((last.val_accuracy ?? 0) * 100).toFixed(1)}%`,
      10, H - 2)
  }, [history])

  return (
    <canvas ref={ref} width={400} height={100}
            style={{ width: '100%', borderRadius: 6, display: 'block' }} />
  )
}
