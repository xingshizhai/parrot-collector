import { Card, Row, Col, Button, Table, Tag, Space, Form, InputNumber, Select, Modal, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import TrainingChart from '../components/TrainingChart'
import GpuStatus    from '../components/GpuStatus'
import api from '../api/client'

export default function Training() {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()

  const { data: dash }   = useQuery({ queryKey: ['dashboard'],
    queryFn: () => api.get('/dashboard'), refetchInterval: 5000 })
  const { data: models } = useQuery({ queryKey: ['models'],
    queryFn: () => api.get('/models'),   refetchInterval: 10000 })
  const { data: jobs }   = useQuery({ queryKey: ['jobs'],
    queryFn: () => api.get('/jobs'),     refetchInterval: 3000 })

  const gpus        = dash?.gpu?.gpus ?? []
  const modelList   = models?.models ?? []
  const activeJob   = (jobs?.jobs ?? []).find(j => j.type === 'train' && j.status === 'running')

  const handleTrain = async () => {
    const vals = await form.validateFields()
    await api.post('/jobs/train', vals)
    message.success('训练任务已提交')
    setOpen(false)
    qc.invalidateQueries({ queryKey: ['jobs'] })
  }

  const cols = [
    { title: '模型 ID', dataIndex: 'model_id', key: 'id',
      render: id => <code style={{ fontSize: 12 }}>{id}</code> },
    { title: '类型', dataIndex: 'type', key: 'type',
      render: t => <Tag color={t === 'cnn' ? 'blue' : 'purple'}>{t}</Tag> },
    { title: '准确率', dataIndex: 'accuracy', key: 'acc',
      render: v => v != null ? `${(v * 100).toFixed(1)}%` : '--' },
    { title: '样本数', dataIndex: 'dataset_size', key: 'ds' },
    { title: '时间', dataIndex: 'created_at', key: 'ts',
      render: t => t ? new Date(t).toLocaleDateString('zh-CN') : '--' },
    { title: '操作', key: 'op',
      render: (_, r) => (
        <Button size="small" type="link"
                onClick={() => window.open(`/api/models/${r.model_id}/download`)}>下载</Button>
      )},
  ]

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 16 }}>
        <h2 style={{ color: '#e6edf3', margin: 0 }}>训练</h2>
        <Button type="primary" onClick={() => setOpen(true)}>+ 新建训练任务</Button>
      </div>

      <Row gutter={[16, 16]}>
        <Col span={16}>
          {activeJob && (
            <Card size="small" title={`训练中：${activeJob.job_id}`}
                  style={{ background: '#161b22', border: '1px solid #30363d', marginBottom: 16 }}>
              <TrainingChart history={activeJob.history ?? []} />
              <div style={{ fontSize: 12, color: '#58a6ff', marginTop: 8 }}>
                进度：{activeJob.progress}%
              </div>
            </Card>
          )}
          <Card size="small" title="已训练模型"
                style={{ background: '#161b22', border: '1px solid #30363d' }}>
            <Table rowKey="model_id" dataSource={modelList} columns={cols}
                   size="small" pagination={false} />
          </Card>
        </Col>
        <Col span={8}>
          <Card size="small" title="GPU 工作站状态"
                style={{ background: '#161b22', border: '1px solid #30363d' }}>
            <GpuStatus gpus={gpus} />
          </Card>
        </Col>
      </Row>

      <Modal title="新建训练任务" open={open}
             onOk={handleTrain} onCancel={() => setOpen(false)}>
        <Form form={form} layout="vertical"
              initialValues={{ model_type: 'cnn', epochs: 50 }}>
          <Form.Item name="dataset_id" label="数据集（Session ID）"
                     rules={[{ required: true, message: '请输入 Session ID' }]}>
            <Select showSearch placeholder="输入 Session ID" options={[]} />
          </Form.Item>
          <Form.Item name="model_type" label="模型类型">
            <Select options={[
              { value: 'cnn',    label: 'CNN（标准分类）' },
              { value: 'tinyml', label: 'TinyML（ESP32 部署）' },
            ]} />
          </Form.Item>
          <Form.Item name="epochs" label="训练轮次">
            <InputNumber min={5} max={200} style={{ width: '100%' }} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
