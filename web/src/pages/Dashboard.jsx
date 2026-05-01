import { Row, Col, Card, Statistic } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSSE } from '../hooks/useSSE'
import api from '../api/client'

export default function Dashboard() {
  const qc = useQueryClient()

  const { data: dash } = useQuery({
    queryKey: ['dashboard'],
    queryFn: () => api.get('/dashboard'),
    refetchInterval: 5000,
  })

  const { data: jobs } = useQuery({
    queryKey: ['jobs'],
    queryFn: () => api.get('/jobs'),
    refetchInterval: 3000,
  })

  useSSE(() => {
    qc.invalidateQueries({ queryKey: ['dashboard'] })
    qc.invalidateQueries({ queryKey: ['jobs'] })
  })

  const device   = dash?.device ?? {}
  const services = dash?.services ?? []
  const jobList  = jobs?.jobs ?? []

  return (
    <div>
      <h2 style={{ color: '#e6edf3', marginBottom: 16 }}>仪表盘</h2>

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        {[
          { label: '设备在线',   value: device.connected ? 1 : 0, color: device.connected ? '#3fb950' : '#8b949e' },
          { label: '进行中任务', value: jobList.filter(j => j.status === 'running').length, color: '#58a6ff' },
          { label: '已完成任务', value: jobList.filter(j => j.status === 'done').length,    color: '#3fb950' },
          { label: '服务健康',   value: `${services.filter(s => s.ok).length}/${services.length}`, color: '#e6edf3' },
        ].map(({ label, value, color }) => (
          <Col key={label} span={6}>
            <Card size="small" style={{ background: '#161b22', border: '1px solid #30363d' }}>
              <Statistic title={label} value={value} valueStyle={{ color }} />
            </Card>
          </Col>
        ))}
      </Row>

      <Row gutter={[16, 16]}>
        <Col span={16}>
          <Card size="small" title="采集设备"
                style={{ background: '#161b22', border: '1px solid #30363d' }}>
            {device.connected ? (
              <div style={{ fontSize: 13, lineHeight: 2 }}>
                <div style={{ color: '#3fb950', marginBottom: 4 }}>● 已连接 · {device.client_address}</div>
                <div style={{ color: '#8b949e' }}>
                  视频帧：{device.video_frames ?? 0} &nbsp;|&nbsp;
                  音频电平：{device.audio_level_db?.toFixed(1) ?? '-60.0'} dBFS &nbsp;|&nbsp;
                  状态：<span style={{ color: device.capturing ? '#3fb950' : '#8b949e' }}>
                    {device.capturing ? '采集中' : '空闲'}
                  </span>
                </div>
              </div>
            ) : (
              <div style={{ color: '#8b949e' }}>无设备连接</div>
            )}
          </Card>
        </Col>
        <Col span={8}>
          <Card size="small" title="进行中任务"
                style={{ background: '#161b22', border: '1px solid #30363d' }}>
            {jobList.filter(j => j.status === 'running' || j.status === 'queued').length === 0
              ? <div style={{ color: '#8b949e', fontSize: 12 }}>暂无任务</div>
              : jobList.filter(j => j.status === 'running' || j.status === 'queued').map(j => (
                <div key={j.job_id} style={{ fontSize: 12, marginBottom: 6 }}>
                  <span style={{ color: '#58a6ff' }}>[{j.type}]</span> {j.job_id} — {j.progress}%
                </div>
              ))}
          </Card>
        </Col>
      </Row>
    </div>
  )
}
