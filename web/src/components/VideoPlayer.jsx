// web/src/components/VideoPlayer.jsx
import { Card, Button, Space, Descriptions, message, Popconfirm } from 'antd'
import { DownloadOutlined, DeleteOutlined } from '@ant-design/icons'
import api from '../api/client'

function fmtSize(bytes) {
  if (!bytes) return '--'
  if (bytes > 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

function fmtDuration(s) {
  if (!s) return '--'
  const m = Math.floor(s / 60)
  const h = Math.floor(m / 60)
  if (h > 0) return `${h}h ${m % 60}m`
  return `${m}m ${s % 60}s`
}

export default function VideoPlayer({ file, onDeleted }) {
  if (!file) return (
    <div style={{
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      minHeight: 300, color: '#8b949e', fontSize: 13,
    }}>
      ← 从左侧选择文件播放
    </div>
  )

  const streamUrl    = `/api/media/${file.session_id}/stream`
  const thumbnailUrl = `/api/media/${file.session_id}/thumbnail`

  const handleDownload = () => {
    const a = document.createElement('a')
    a.href     = streamUrl
    a.download = `parrot_${file.session_id}.mp4`
    a.click()
  }

  const handleDelete = async () => {
    try {
      await api.delete(`/media/${file.session_id}`)
      message.success('已删除')
      onDeleted?.()
    } catch {
      message.error('删除失败')
    }
  }

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={12}>
      <video
        key={file.session_id}
        controls
        style={{ width: '100%', borderRadius: 6, background: '#000' }}
        poster={thumbnailUrl}
      >
        <source src={streamUrl} type="video/mp4" />
        您的浏览器不支持 HTML5 视频
      </video>

      <Card size="small"
            style={{ background: '#161b22', border: '1px solid #30363d' }}>
        <Descriptions size="small" column={1} labelStyle={{ color: '#8b949e' }}>
          <Descriptions.Item label="Session">
            <code style={{ fontSize: 12 }}>{file.session_id}</code>
          </Descriptions.Item>
          <Descriptions.Item label="日期">{file.date}</Descriptions.Item>
          <Descriptions.Item label="时长">{fmtDuration(file.duration_s)}</Descriptions.Item>
          <Descriptions.Item label="大小">{fmtSize(file.size_bytes)}</Descriptions.Item>
          <Descriptions.Item label="分辨率">{file.resolution || '--'}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Space>
        <Button icon={<DownloadOutlined />} onClick={handleDownload}>下载</Button>
        <Popconfirm title="确认删除？" onConfirm={handleDelete} okText="删除" cancelText="取消">
          <Button icon={<DeleteOutlined />} danger>删除</Button>
        </Popconfirm>
      </Space>
    </Space>
  )
}
