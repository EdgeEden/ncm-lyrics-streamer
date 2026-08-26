# NCM Lyrics Streamer (网易云音乐实时歌词服务)

> 🎵 实时获取 Windows 网易云音乐当前播放歌曲与精准播放进度，通过本地 **WebSocket** 和 **HTTP Server** 进行毫秒级歌词推送，内置现代化 Apple Music 风格歌词看板与 OBS 直播透明挂件。

---

## ✨ 核心特性

- 🎯 **自驱动高精度时钟**：通过 Windows SMTC 捕获播放与切歌状态，配合本地硬件时钟与网易云官方数据库歌曲时长，解决网易云 SMTC 无进度轴问题。
- 🌐 **双语歌词毫秒对齐**：自动检索网易云官方 API，解析并对齐原生 LRC、逐句翻译（TLRC）与罗马音，计算当前句索引及句内百分比。
- ⚡ **双协议实时推送**：
  - **WebSocket** (`ws://127.0.0.1:21863/ws`)：50ms 高频广播当前歌曲、进度、当前句、上下文歌词。
  - **HTTP REST API** (`http://127.0.0.1:21863/api/*`)：支持状态查询、当前句提取、全量歌词获取与进度跳转。
- 🎨 **开箱即用 Web 看板 & OBS 挂件**：
  - Apple Music 风格的毛玻璃动态背景、封面光晕、大字号平滑滚动聚焦。
  - **OBS 挂件模式**（`?obs=1`）：背景透明、高对比度文字阴影，专为直播推流设计。
  - 支持点击进度条跳转、点击歌词句跳转、键盘快捷键操控与毫秒级时间轴微调（Offset ±ms）。

---

## 🚀 快速启动

### 1. 环境准备
- Windows 10 / Windows 11
- Python 3.8+
- 网易云音乐 Windows 客户端（建议在网易云【设置】->【常规】中开启 **「使用系统媒体传输控制 (SMTC)」**）

### 2. 运行服务

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动服务（或直接双击运行 start.bat）
python main.py
```

启动后在浏览器中打开 **`http://127.0.0.1:21863`** 即可使用。

---

## 📡 接口与协议速查

### 1. WebSocket 实时数据流 (`ws://127.0.0.1:21863/ws`)

连接后每 50ms 自动接收 `tick` 广播包：

```json
{
  "type": "tick",
  "status": "playing",
  "track": {
    "title": "晴天",
    "artist": "周杰伦",
    "album": "叶惠美",
    "duration_ms": 269000
  },
  "position_ms": 30500,
  "progress": 0.1134,
  "current_line": {
    "index": 2,
    "time_ms": 29000,
    "duration_ms": 3500,
    "line_progress": 0.4285,
    "text": "故事的小黄花",
    "translation": "The little yellow flower of the story"
  },
  "prev_lines": [...],
  "next_lines": [...]
}
```

**支持的客户端指令：**
- 跳转进度：`{"action": "seek", "position_ms": 45000}`
- 相对快进/快退：`{"action": "seek_delta", "delta_ms": 5000}`
- 微调歌词偏置：`{"action": "set_offset", "offset_ms": 100}`

---

### 2. HTTP REST API

| 方法 | 路径 | 功能说明 |
| :--- | :--- | :--- |
| `GET` | `/api/status` | 获取播放器完整状态与当前句定位 JSON |
| `GET` | `/api/lyric/current` | 获取当前正在播放的单句歌词与翻译 |
| `GET` | `/api/lyric/all` | 获取当前歌曲所有带时间戳的歌词数组 |
| `GET` | `/api/lyric/lrc` | 获取原生 LRC 格式纯文本 |
| `POST` | `/api/seek` | 跳转播放进度 (`{"position_ms": 30000}`) |
| `POST` | `/api/offset` | 动态微调歌词时间轴偏置 (`{"offset_ms": 100}`) |

---

## 📺 OBS 直播挂件接入

1. 在 OBS「来源」面板点击 `+` -> 选择 **「浏览器」**。
2. 填写 URL：`http://127.0.0.1:21863/?obs=1`
3. 建议尺寸：宽度 `900`，高度 `140`。
4. 勾选 **「在场景变为活动时刷新浏览器」**，点击确定即可得到免扣绿幕的半透明实时歌词条。

---

## ⌨️ 网页端快捷键

| 快捷键 | 功能 |
| :--- | :--- |
| <kbd>←</kbd> / <kbd>→</kbd> | 快退 / 快进 3 秒 |
| <kbd>↑</kbd> / <kbd>↓</kbd> | 歌词时间轴提前 / 延后 100ms |
| <kbd>R</kbd> | 快速重置播放进度到开头 (00:00) |
| **点击歌词行** | 播放进度瞬间跳转至该句时间点 |
| **点击进度条** | 播放进度瞬间跳转至点击位置 |

---

## 📄 开源许可

[MIT License](LICENSE)
