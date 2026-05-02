import { Layout, Menu, Typography } from 'antd'
import {
  DashboardOutlined, VideoCameraOutlined, AudioOutlined,
  ExperimentOutlined, SettingOutlined, CameraOutlined, FileTextOutlined,
} from '@ant-design/icons'
import { Link, useLocation } from 'react-router-dom'

const { Sider, Content } = Layout
const { Text } = Typography

const navItems = [
  { key: '/',         icon: <DashboardOutlined />,  label: <Link to="/">仪表盘</Link> },
  { key: '/collect',  icon: <CameraOutlined />,      label: <Link to="/collect">采集</Link> },
  { key: '/media',    icon: <VideoCameraOutlined />,  label: <Link to="/media">媒体库</Link> },
  { key: '/sessions', icon: <FileTextOutlined />,    label: <Link to="/sessions">录制会话</Link> },
  { key: '/segments', icon: <AudioOutlined />,       label: <Link to="/segments">片段库</Link> },
  { key: '/training', icon: <ExperimentOutlined />,  label: <Link to="/training">训练</Link> },
  { key: '/config',   icon: <SettingOutlined />,     label: <Link to="/config">系统设置</Link> },
]

export default function AppLayout({ children, services = [] }) {
  const { pathname } = useLocation()

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider width={220} theme="dark">
        <div style={{ padding: '16px', borderBottom: '1px solid #30363d' }}>
          <Text strong style={{ color: '#58a6ff', fontSize: 16 }}>🦜 Parrot</Text>
        </div>

        <Menu theme="dark" mode="inline"
              selectedKeys={[pathname === '/' ? '/' : `/${pathname.split('/')[1]}`]}
              items={navItems} />

        <div style={{ padding: '12px 16px', marginTop: 16 }}>
          <div style={{ fontSize: 11, color: '#484f58', marginBottom: 6 }}>服务状态</div>
          {services.map(s => (
            <div key={s.service}
                 style={{ fontSize: 12, color: s.ok ? '#3fb950' : '#ff7b72', marginBottom: 3 }}>
              {s.ok ? '●' : '○'} {s.service}
            </div>
          ))}
        </div>
      </Sider>

      <Layout>
        <Content style={{ padding: 24, background: '#0d1117', minHeight: '100vh' }}>
          {children}
        </Content>
      </Layout>
    </Layout>
  )
}
