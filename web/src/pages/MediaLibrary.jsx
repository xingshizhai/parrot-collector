// web/src/pages/MediaLibrary.jsx
import { Row, Col, Card, DatePicker, Space, Spin, Empty, Pagination } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import VideoPlayer from '../components/VideoPlayer'
import api from '../api/client'

function FileItem({ file, active, onClick }) {
  const sizeMB = file.size_bytes ? (file.size_bytes / 1024 ** 2).toFixed(0) : '?'
  const mins   = file.duration_s ? Math.round(file.duration_s / 60) : 0

  return (
    <div
      onClick={onClick}
      style={{
        padding: '8px 12px', cursor: 'pointer', borderRadius: 6,
        marginBottom: 4,
        background:   active ? '#1c2128' : 'transparent',
        border:       active ? '1px solid #58a6ff' : '1px solid transparent',
      }}
    >
      <div style={{ fontSize: 12, color: '#e6edf3', marginBottom: 2 }}>
        🎬 {file.session_id?.slice(-8)} · {mins}m
      </div>
      <div style={{ fontSize: 11, color: '#8b949e' }}>
        {sizeMB} MB · {file.resolution || ''}
      </div>
    </div>
  )
}

function groupByDate(files) {
  const groups = {}
  for (const f of files) {
    const d = f.date || 'unknown'
    if (!groups[d]) groups[d] = []
    groups[d].push(f)
  }
  return Object.entries(groups).sort(([a], [b]) => b.localeCompare(a))
}

export default function MediaLibrary() {
  const qc = useQueryClient()
  const [selected, setSelected] = useState(null)
  const [dateFilter, setDateFilter] = useState('')
  const [page, setPage] = useState(1)

  const { data, isLoading } = useQuery({
    queryKey: ['media', dateFilter, page],
    queryFn:  () => api.get('/media', { params: {
      date:  dateFilter || undefined,
      page,
      limit: 50,
    }}),
    refetchInterval: 30000,
  })

  const files  = data?.files  ?? []
  const total  = data?.total  ?? 0
  const groups = groupByDate(files)

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between',
                    marginBottom: 16, alignItems: 'center' }}>
        <h2 style={{ color: '#e6edf3', margin: 0 }}>媒体库</h2>
        <Space>
          <DatePicker
            placeholder="日期筛选"
            style={{ width: 160 }}
            onChange={(_, s) => { setDateFilter(s); setPage(1) }}
            allowClear
          />
        </Space>
      </div>

      <Row gutter={16} style={{ height: 'calc(100vh - 140px)' }}>
        <Col span={7} style={{ overflow: 'auto', height: '100%' }}>
          <Card size="small"
                style={{ background: '#161b22', border: '1px solid #30363d',
                         height: '100%' }}
                styles={{ body: { padding: '8px 8px', overflow: 'auto' } }}>
            {isLoading && <Spin style={{ margin: '20px auto', display: 'block' }} />}
            {!isLoading && files.length === 0 && (
              <Empty description="暂无录制文件" />
            )}
            {groups.map(([date, group]) => (
              <div key={date}>
                <div style={{
                  fontSize: 11, color: '#484f58',
                  padding: '6px 4px 2px',
                  textTransform: 'uppercase', letterSpacing: '.4px',
                }}>
                  📅 {date}
                </div>
                {group.map(f => (
                  <FileItem
                    key={f.session_id}
                    file={f}
                    active={selected?.session_id === f.session_id}
                    onClick={() => setSelected(f)}
                  />
                ))}
              </div>
            ))}
            {total > 50 && (
              <Pagination
                current={page}
                onChange={setPage}
                total={total}
                pageSize={50}
                size="small"
                style={{ marginTop: 8, textAlign: 'center' }}
                showSizeChanger={false}
              />
            )}
          </Card>
        </Col>

        <Col span={17} style={{ overflow: 'auto', height: '100%' }}>
          <Card size="small"
                style={{ background: '#161b22', border: '1px solid #30363d',
                         height: '100%' }}
                styles={{ body: { padding: 16 } }}>
            <VideoPlayer
              file={selected}
              onDeleted={() => {
                setSelected(null)
                qc.invalidateQueries({ queryKey: ['media'] })
              }}
            />
          </Card>
        </Col>
      </Row>
    </div>
  )
}
