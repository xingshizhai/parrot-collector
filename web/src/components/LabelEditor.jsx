import { Select, Button, Space, Tag } from 'antd'
import { useState } from 'react'
import api from '../api/client'

const LABELS = [
  { value: 'parrot_call',   label: '🦜 鹦鹉叫声', color: 'green'  },
  { value: 'human_voice',   label: '🗣 人声',      color: 'blue'   },
  { value: 'ambient_noise', label: '🌿 环境音',    color: 'default'},
]
const SOURCE_COLOR = { human: 'green', llm: 'orange', rule: 'cyan', model: 'purple' }

export default function LabelEditor({ segment, onSaved }) {
  const [editing, setEditing] = useState(false)
  const [value,   setValue]   = useState(segment.label)

  const save = async () => {
    await api.post(`/segments/${segment.segment_id}/label`, { label: value })
    setEditing(false)
    onSaved?.()
  }

  if (!editing) return (
    <Space size={4} wrap>
      {segment.label
        ? <Tag color={LABELS.find(l => l.value === segment.label)?.color}>
            {segment.label}
          </Tag>
        : <Tag color="warning">待标注</Tag>}
      {segment.label_source &&
        <Tag style={{ fontSize: 10 }} color={SOURCE_COLOR[segment.label_source]}>
          {segment.label_source}
        </Tag>}
      <Button size="small" type="link" onClick={() => setEditing(true)}>修正</Button>
    </Space>
  )

  return (
    <Space size={4}>
      <Select size="small" value={value} onChange={setValue} style={{ width: 150 }}
              options={LABELS} />
      <Button size="small" type="primary" onClick={save}>保存</Button>
      <Button size="small" onClick={() => setEditing(false)}>取消</Button>
    </Space>
  )
}
