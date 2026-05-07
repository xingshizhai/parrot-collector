import { useState, useEffect, useRef } from 'react'
import { Row, Col, Card, Button, Space, message } from 'antd'
import { PlayCircleOutlined, StopOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import MjpegPlayer from '../components/MjpegPlayer'
import AudioMeter  from '../components/AudioMeter'
import api from '../api/client'

export default function Collect() {
  const qc = useQueryClient()
  const [audioLevel, setAudioLevel] = useState(-60)
  const esRef = useRef(null)

  useEffect(() => {
    const es = new EventSource('/api/devices/events')
    esRef.current = es
    es.addEventListener('audio_level', (e) => {
      try { setAudioLevel(JSON.parse(e.data).level) } catch {}
    })
    return () => es.close()
  }, [])

  const { data: status } = useQuery({
    queryKey:  ['collector-status'],
    queryFn:   () => api.get('/devices').then(d => d.devices?.[0] ?? {}),
    refetchInterval: 2000,
  })

  const cmd = async (command) => {
    try {
      await api.post('/devices/rk3568-1/control', { cmd: command })
      qc.invalidateQueries({ queryKey: ['collector-status'] })
    } catch (e) {
      message.error(`命令失败: ${e?.error ?? e?.message ?? '未知错误'}`)
    }
  }

  const handleStart = () => cmd('start_capture')
  const handleStop  = async () => {
    await cmd('stop_capture')
    await cmd('close_camera')
  }

  const connected   = status?.connected   ?? false
  const capturing   = status?.capturing   ?? false
  const cameraOpen  = status?.camera_open ?? false

  const statusColor = capturing ? '#3fb950' : cameraOpen ? '#ffa657' : '#8b949e'
  const statusText  = capturing ? '采集中' : cameraOpen ? '摄像头已打开' : '已停止'

  return (
    <div>
      <h2 style={{ color: '#e6edf3', marginBottom: 16 }}>采集</h2>

      {!connected && (
        <div style={{ padding: '12px 16px', background: '#1c1407',
                      border: '1px solid #3a2a00', borderRadius: 8,
                      color: '#ffa657', marginBottom: 16, fontSize: 13 }}>
          ⚠ 设备未连接 — 请检查 RK3568 是否在线
        </div>
      )}

      <Row gutter={[16, 16]}>
        {/* 预览区 */}
        <Col span={17}>
          <Card size="small" styles={{ body: { padding: 0 } }}
                style={{ background: '#161b22', border: '1px solid #30363d' }}
                title={
                  <div style={{ display: 'flex', alignItems: 'center',
                                justifyContent: 'space-between' }}>
                    <span style={{ fontSize: 13 }}>
                      实时预览 · {status?.address ?? '--'}
                    </span>
                    {capturing && (
                      <span style={{ fontSize: 10, background: '#c62828',
                                     color: '#fff', padding: '2px 8px',
                                     borderRadius: 3, fontWeight: 700 }}>
                        ● LIVE
                      </span>
                    )}
                  </div>
                }>
            <MjpegPlayer
              src={connected ? '/api/stream.mjpeg' : ''}
              style={{ minHeight: 300 }}
            />
            <AudioMeter level={audioLevel} />
            {status?.resolution && (
              <div style={{ padding: '4px 10px 8px',
                            fontSize: 11, color: '#484f58' }}>
                {status.resolution} · {status.video_frames ?? 0} 帧
              </div>
            )}
          </Card>
        </Col>

        {/* 控制面板 */}
        <Col span={7}>
          <Space direction="vertical" style={{ width: '100%' }} size={12}>

            <Card size="small" title="采集控制"
                  style={{ background: '#161b22', border: '1px solid #30363d' }}>
              <Space direction="vertical" style={{ width: '100%' }}>
                <Button
                  block type="primary" size="middle"
                  icon={<PlayCircleOutlined />}
                  disabled={!connected || capturing}
                  onClick={handleStart}
                >
                  开始采集
                </Button>
                <Button
                  block danger size="middle"
                  icon={<StopOutlined />}
                  disabled={!connected || (!capturing && !cameraOpen)}
                  onClick={handleStop}
                >
                  停止并关闭摄像头
                </Button>
                <div style={{ textAlign: 'center', fontSize: 12,
                              color: statusColor }}>
                  ● {statusText}
                </div>
              </Space>
            </Card>

            <Card size="small" title="当前 Session"
                  style={{ background: '#161b22', border: '1px solid #30363d' }}>
              {[
                ['Session ID', status?.session_id
                    ? <code style={{ fontSize: 11 }}>{status.session_id.slice(-8)}</code>
                    : '--'],
                ['媒体块 (含音频)', status?.video_frames ?? 0],
                ['音频电平', `${audioLevel.toFixed(1)} dBFS`],
              ].map(([label, val]) => (
                <div key={label} style={{
                  display: 'flex', justifyContent: 'space-between',
                  fontSize: 12, padding: '3px 0',
                  borderTop: '1px solid #21262d',
                }}>
                  <span style={{ color: '#8b949e' }}>{label}</span>
                  <span style={{ color: '#e6edf3' }}>{val}</span>
                </div>
              ))}
            </Card>

            <Card size="small" title="设备信息"
                  style={{ background: '#161b22', border: '1px solid #30363d' }}>
              {[
                ['连接',    connected ? <span style={{color:'#3fb950'}}>● 已连接</span>
                                       : <span style={{color:'#8b949e'}}>○ 离线</span>],
                ['IP',      status?.address ?? '--'],
                ['分辨率',  status?.resolution ?? '--'],
                ['摄像头',  cameraOpen
                    ? <span style={{color:'#3fb950'}}>● 已打开</span>
                    : <span style={{color:'#8b949e'}}>○ 已关闭</span>],
              ].map(([label, val]) => (
                <div key={label} style={{
                  display: 'flex', justifyContent: 'space-between',
                  fontSize: 12, padding: '3px 0',
                  borderTop: '1px solid #21262d',
                }}>
                  <span style={{ color: '#8b949e' }}>{label}</span>
                  <span style={{ color: '#e6edf3' }}>{val}</span>
                </div>
              ))}
            </Card>

          </Space>
        </Col>
      </Row>
    </div>
  )
}
