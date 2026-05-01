import { Table, Tag, Button, Space, Input, Select, message } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import api from '../api/client'

const STATUS_COLOR = {
  pending: 'orange', processing: 'blue', done: 'green', failed: 'red'
}

export default function Sessions() {
  const qc = useQueryClient()
  const [search,       setSearch]       = useState('')
  const [statusFilter, setStatusFilter] = useState(null)
  const [page,         setPage]         = useState(1)

  const { data, isLoading } = useQuery({
    queryKey: ['sessions', page],
    queryFn:  () => api.get('/sessions', { params: { page, limit: 20 } }),
    refetchInterval: 10000,
  })

  const rows = (data?.sessions ?? [])
    .filter(s => !search || s.session_id.includes(search))
    .filter(s => !statusFilter || s.process_status === statusFilter)

  const reprocess = async id => {
    await api.post(`/sessions/${id}/reprocess`)
    message.success('已触发重新分析')
    qc.invalidateQueries({ queryKey: ['sessions'] })
  }

  const del = async id => {
    await api.delete(`/sessions/${id}`)
    message.success('已删除')
    qc.invalidateQueries({ queryKey: ['sessions'] })
  }

  const columns = [
    { title: '会话 ID', dataIndex: 'session_id', key: 'id',
      render: id => <code style={{ fontSize: 12 }}>{id}</code> },
    { title: '开始时间', dataIndex: 'start_time', key: 'start',
      render: t => t ? new Date(t).toLocaleString('zh-CN') : '--' },
    { title: '时长', key: 'dur',
      render: r => r.duration_ms ? `${Math.round(r.duration_ms / 1000)}s` : '--' },
    { title: '视频帧', dataIndex: 'video_frames', key: 'vf' },
    { title: '状态', dataIndex: 'process_status', key: 'status',
      render: s => <Tag color={STATUS_COLOR[s] ?? 'default'}>{s ?? '--'}</Tag> },
    { title: '操作', key: 'actions',
      render: (_, r) => (
        <Space size="small">
          <Button size="small" type="link" onClick={() => reprocess(r.session_id)}>重新分析</Button>
          <Button size="small" type="link" danger onClick={() => del(r.session_id)}>删除</Button>
        </Space>
      )},
  ]

  return (
    <div>
      <h2 style={{ color: '#e6edf3', marginBottom: 16 }}>录制会话</h2>
      <Space style={{ marginBottom: 16 }}>
        <Input.Search placeholder="搜索 Session ID" allowClear style={{ width: 220 }}
                      onSearch={setSearch}
                      onChange={e => !e.target.value && setSearch('')} />
        <Select placeholder="状态筛选" allowClear style={{ width: 130 }}
                onChange={setStatusFilter}
                options={[
                  { value: 'pending',    label: '待处理' },
                  { value: 'processing', label: '处理中' },
                  { value: 'done',       label: '已完成' },
                  { value: 'failed',     label: '失败'   },
                ]} />
      </Space>
      <Table rowKey="session_id" loading={isLoading} dataSource={rows}
             columns={columns} size="small"
             pagination={{ pageSize: 20, onChange: setPage, showSizeChanger: false }} />
    </div>
  )
}
