# Windows 环境运行 PC 接收端

## 前置条件

### 1. Python 3.12+

确保已安装 Python 3.12 或更高版本。

```powershell
python --version
```

### 2. FFmpeg

通过 Scoop 或 Chocolatey 安装：

```powershell
# Scoop
scoop install ffmpeg

# Chocolatey
choco install ffmpeg

# 或者手动安装：下载 https://www.gyan.dev/ffmpeg/builds/
# 解压后将 bin\ffmpeg.exe 所在目录添加到 PATH
```

验证安装：
```powershell
ffmpeg -version
```

### 3. Python 依赖

```powershell
pip install -r requirements.txt
```

## 启动

```powershell
cd D:\Work\esp32\projects\parrot-collector
python -m src.pc_collector --ws-port 8765 --http-port 8766 --output .\recordings
```

## 停止

按 `Ctrl+C` 停止服务。

## FFmpeg 路径自定义

如果 FFmpeg 不在 PATH 中，可通过环境变量指定：

```powershell
$env:FFMPEG_BIN = "C:\ffmpeg\bin\ffmpeg.exe"
python -m src.pc_collector
```

## 防火墙

首次启动时 Windows 防火墙可能弹出，需要允许 Python 访问 `8765` 和 `8766` 端口。

## 访问 Web 监控

浏览器打开：`http://localhost:8766`
