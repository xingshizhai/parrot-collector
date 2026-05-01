import { Progress, Row, Col } from 'antd'

export default function GpuStatus({ gpus = [] }) {
  if (!gpus.length)
    return <div style={{ color: '#8b949e', fontSize: 12 }}>GPU 不可用</div>

  return (
    <Row gutter={[8, 8]}>
      {gpus.map(gpu => (
        <Col key={gpu.index} span={24}>
          <div style={{ background: '#1c2128', borderRadius: 6, padding: '8px 12px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between',
                          fontSize: 12, marginBottom: 6 }}>
              <span style={{ color: '#e6edf3' }}>{gpu.name}</span>
              <span style={{ color: gpu.temp_c > 80 ? '#ffa657' : '#8b949e' }}>
                {gpu.temp_c}°C
              </span>
            </div>
            <div style={{ fontSize: 11, color: '#8b949e', marginBottom: 4 }}>
              显存 {gpu.mem_used_gb}G / {gpu.mem_total_gb}G
            </div>
            <Progress percent={gpu.gpu_util} size="small" showInfo={false}
                      strokeColor="#d2a8ff" trailColor="#21262d" />
          </div>
        </Col>
      ))}
    </Row>
  )
}
