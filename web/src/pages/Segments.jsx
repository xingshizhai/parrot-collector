import { Row, Col, Card, Select, Button, Space, Modal, message, Empty, Pagination } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import AudioPlayer from '../components/AudioPlayer'
import LabelEditor from '../components/LabelEditor'
import api from '../api/client'

const LABEL_OPTS = [
  { value: '',               label: '全部标签' },
  { value: 'parrot_call',    label: '🦜 鹦鹉叫声' },
  { value: 'human_voice',    label: '🗣 人声' },
  { value: 'ambient_noise',  label: '🌿 环境音' },
  { value: '__unlabeled__',  label: '⚠ 待标注' },
]

export default function Segments() {
  const qc = useQueryClient()
  const [labelFilter,  setLabelFilter]  = useState('')
  const [page,         setPage]         = useState(1)
  const [batchOpen,    setBatchOpen]    = useState(false)
  const [llmModel,     setLlmModel]     = useState('qwen2.5:7b')

  const { data, isLoading } = useQuery({
    queryKey: ['segments', labelFilter, page],
    queryFn:  () => api.get('/segments', {
      params: {
        label: labelFilter === '__unlabeled__' ? undefined : labelFilter || undefined,
        page, limit: 24,
      }
    }),
    refetchInterval: 15000,
  })

  const segments = (data?.segments ?? [])
    .filter(s => labelFilter === '__unlabeled__' ? !s.label : true)

  const handleBatch = async () => {
    const ids = segments.filter(s => !s.label).map(s => s.segment_id)
    if (!ids.length) { message.info('没有待标注片段'); return }
    await api.post('/jobs/label', { segment_ids: ids, model: llmModel })
    message.success(`已提交 ${ids.length} 个片段 LLM 标注`)
    setBatchOpen(false)
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 16 }}>
        <h2 style={{ color: '#e6edf3', margin: 0 }}>片段库</h2>
        <Space>
          <Select value={labelFilter} onChange={v => { setLabelFilter(v); setPage(1) }}
                  style={{ width: 150 }} options={LABEL_OPTS} />
          <Button type="primary" onClick={() => setBatchOpen(true)}>🏷 批量 LLM 标注</Button>
        </Space>
      </div>

      {!isLoading && segments.length === 0
        ? <Empty description="暂无片段" />
        : (
          <Row gutter={[12, 12]}>
            {segments.map(seg => (
              <Col key={seg.segment_id} xs={24} sm={12} lg={8} xl={6}>
                <Card size="small"
                      style={{ background: '#161b22', border: '1px solid #30363d' }}>
                  <AudioPlayer segmentId={seg.segment_id} duration_ms={seg.duration_ms} />
                  <div style={{ marginTop: 8 }}>
                    <LabelEditor segment={seg}
                                 onSaved={() => qc.invalidateQueries({ queryKey: ['segments'] })} />
                  </div>
                  <div style={{ marginTop: 6, fontSize: 11, color: '#484f58' }}>
                    {seg.session_id?.slice(-8)} · {seg.start_ms}ms
                  </div>
                </Card>
              </Col>
            ))}
          </Row>
        )}

      <div style={{ marginTop: 16, textAlign: 'right' }}>
        <Pagination current={page} onChange={setPage} pageSize={24}
                    total={data?.total ?? 0} showSizeChanger={false} />
      </div>

      <Modal title="批量 LLM 标注" open={batchOpen}
             onOk={handleBatch} onCancel={() => setBatchOpen(false)}>
        <Space direction="vertical" style={{ width: '100%' }}>
          <div>对当前筛选出的未标注片段进行批量标注</div>
          <Space>
            <span>LLM 模型：</span>
            <Select value={llmModel} onChange={setLlmModel} style={{ width: 200 }}
                    options={[
                      { value: 'qwen2.5:7b',  label: 'Qwen 2.5 7B' },
                      { value: 'llama3.1:8b', label: 'Llama 3.1 8B' },
                    ]} />
          </Space>
        </Space>
      </Modal>
    </div>
  )
}
