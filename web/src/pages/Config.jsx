import { Card, Form, Input, Button, Space, Badge, Divider, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import api from '../api/client'

const SERVICE_FIELDS = [
  { key: 'collector_url', label: 'collector-service',  placeholder: 'http://localhost:8100' },
  { key: 'processor_url', label: 'processor-service',  placeholder: 'http://localhost:8101' },
  { key: 'training_url',  label: 'training-service',   placeholder: 'http://192.168.1.88:8200' },
  { key: 'llm_url',       label: 'llm-service',        placeholder: 'http://192.168.1.88:8201' },
]

export default function Config() {
  const qc = useQueryClient()
  const [form]    = Form.useForm()
  const [healths, setHealths] = useState({})
  const [testing, setTesting] = useState(false)

  const { data: cfg } = useQuery({
    queryKey: ['config'],
    queryFn:  () => api.get('/config'),
  })

  const { data: disk } = useQuery({
    queryKey: ['disk'],
    queryFn:  () => api.get('/config/disk'),
    refetchInterval: 30000,
  })

  useEffect(() => {
    if (cfg) form.setFieldsValue(cfg)
  }, [cfg, form])

  const handleSave = async () => {
    const vals = await form.validateFields()
    await api.post('/config', vals)
    message.success('配置已保存。重启服务后生效：sudo systemctl restart parrot-collector parrot-processor parrot-web-backend')
    qc.invalidateQueries({ queryKey: ['config'] })
  }

  const handleTest = async () => {
    setTesting(true)
    try {
      const dash = await api.get('/dashboard')
      const map  = {}
      ;(dash?.services ?? []).forEach(s => { map[s.service] = s.ok })
      setHealths(map)
    } catch {}
    setTesting(false)
  }

  const svcName = key => key.replace('_url', '')  // "collector_url" → "collector"

  return (
    <div>
      <h2 style={{ color: '#e6edf3', marginBottom: 16 }}>系统设置</h2>

      <Card size="small" title="服务地址配置"
            style={{ background: '#161b22', border: '1px solid #30363d', maxWidth: 600 }}>
        <Form form={form} layout="vertical">
          <Form.Item
            name="data_dir"
            label={
              <Space>
                <span>数据目录</span>
                {disk && (
                  <span style={{ fontSize: 11, color: '#8b949e' }}>
                    {disk.free_gb} GB 可用 / {disk.total_gb} GB
                    （{disk.used_percent}% 已用）
                  </span>
                )}
              </Space>
            }
          >
            <Input placeholder="./recordings 或 /media/nas/parrot"
                   style={{ fontFamily: 'monospace', fontSize: 13 }} />
          </Form.Item>
          {SERVICE_FIELDS.map(f => (
            <Form.Item key={f.key} name={f.key}
                       label={
                         <Space>
                           <span>{f.label}</span>
                           {svcName(f.key) in healths &&
                             <Badge status={healths[svcName(f.key)] ? 'success' : 'error'}
                                    text={healths[svcName(f.key)] ? '在线' : '离线'} />}
                         </Space>
                       }>
              <Input placeholder={f.placeholder}
                     style={{ fontFamily: 'monospace', fontSize: 13 }} />
            </Form.Item>
          ))}
          <Form.Item>
            <Space>
              <Button type="primary" onClick={handleSave}>保存</Button>
              <Button onClick={handleTest} loading={testing}>测试连接</Button>
            </Space>
          </Form.Item>
        </Form>
      </Card>

      <Divider />

      <Card size="small" title="关于"
            style={{ background: '#161b22', border: '1px solid #30363d', maxWidth: 600 }}>
        <div style={{ fontSize: 13, color: '#8b949e', lineHeight: 2 }}>
          <div>Parrot Collector v2.0</div>
          <div>架构：REST 微服务 · React + Ant Design</div>
          <div>collector :8100 · processor :8101 · web-backend :8000</div>
          <div>training :8200 · llm :8201（GPU 工作站 192.168.1.88）</div>
        </div>
      </Card>
    </div>
  )
}
