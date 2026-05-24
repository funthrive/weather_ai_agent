# Weather AI Agent

一个基于 Flask + AI 的智能天气助手网站，支持自动获取天气数据、AI 智能建议、历史记录、自动定时刷新等功能。

## 功能简介

- 🌤️ 实时获取当前位置天气数据（温度、湿度、风速、气压等）
- 🤖 AI 智能生成生活建议（支持自动监控天气变化触发 / 手动申请）
- 🕒 自动定时刷新天气和建议
- 📜 历史天气记录与建议查询
- ⚠️ 天气预警信息展示
- 🖥️ 界面美观，支持 Markdown 格式建议渲染

## 技术栈

- **后端**：Python 3, Flask
- **前端**：HTML, CSS, JavaScript, marked.js
- **数据库**：SQLite（自动创建，无需额外配置）
- **天气数据**：OpenWeatherMap One Call API 3.0
- **AI 建议**：DeepSeek API

---

## 前置准备：获取 API Key

本项目需要两个第三方 API Key，请在启动前准备好：

### 1. OpenWeatherMap API Key（天气数据）

1. 前往 [OpenWeatherMap](https://openweathermap.org/) 注册账号
2. 登录后进入 **My API Keys** 页面，生成一个 API Key
3. ⚠️ **重要**：本项目使用的是 **One Call API 3.0**，需要在账号中单独订阅：
   - 进入 [My Subscriptions](https://home.openweathermap.org/subscriptions)
   - 订阅 **One Call API 3.0**（有免费额度，每天 1000 次调用，普通使用完全够用）
   - 未订阅该套餐将导致天气请求返回 401 错误

### 2. DeepSeek API Key（AI 建议）

1. 前往 [DeepSeek 开放平台](https://platform.deepseek.com/) 注册账号
2. 进入 **API Keys** 页面，创建一个新的 API Key
3. 充值少量余额（按 token 计费，费用极低）

---

## 快速启动

### 1. 克隆项目

```bash
git clone https://github.com/funthrive/weather_ai_agent.git
cd weather_ai_agent
```

### 2. 安装依赖

建议使用虚拟环境：

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
pip install pytz  # 时区转换库（历史记录功能需要）
```

### 3. 配置环境变量

在项目根目录新建 `.env` 文件，填入以下内容：

```env
# OpenWeatherMap API Key（必填）
OWM_API_KEY=your_openweathermap_api_key_here

# DeepSeek API Key（必填）
DEEPSEEK_API_KEY=your_deepseek_api_key_here

# 调试模式（可选，生产环境建议设为 False）
DEBUG=True
```

> 💡 `.env` 文件已在 `.gitignore` 中忽略，不会被上传到 Git，请勿分享给他人。

### 4. 启动项目

```bash
python app.py
```

### 5. 浏览器访问

```
http://localhost:5000
```

---

## 环境变量说明

| 变量名 | 必填 | 说明 |
|--------|------|------|
| `OWM_API_KEY` | ✅ 必填 | OpenWeatherMap API Key，用于获取天气数据和反向地理编码 |
| `DEEPSEEK_API_KEY` | ✅ 必填 | DeepSeek API Key，用于生成 AI 天气建议 |
| `DEBUG` | 可选 | Flask 调试模式，`True` 开启（开发时用），生产环境设为 `False` |

---

## 目录结构

```
weather_ai_agent/
├── app.py                # 主应用入口，Flask 路由定义
├── config.py             # 配置文件，读取环境变量
├── core/                 # 业务核心模块
│   ├── ai_advisor.py     # AI 建议模块（调用 DeepSeek API）
│   ├── database.py       # 数据库模块（SQLite 读写）
│   └── weather.py        # 天气数据模块（调用 OWM API）
├── static/               # 前端静态资源
│   ├── style.css         # 样式文件
│   ├── script.js         # 前端逻辑
│   └── marked.min.js     # Markdown 转换库
├── templates/
│   └── index.html        # 主页面模板
├── requirements.txt      # Python 依赖列表
├── .env                  # 环境变量配置（需自行创建，不提交到 Git）
└── README.md
```

运行后会自动在项目根目录生成 `weather_ai.db`（SQLite 数据库文件）。

---

## 常见问题

**Q：天气请求失败，返回 401？**
> 检查 `OWM_API_KEY` 是否正确，并确认已在 OpenWeatherMap 订阅了 **One Call API 3.0**。新 Key 生效需等待约 2 小时。

**Q：AI 建议无法生成？**
> 检查 `DEEPSEEK_API_KEY` 是否正确，以及 DeepSeek 账户余额是否充足。

**Q：位置获取失败 / 显示默认位置？**
> 浏览器需要授权地理位置权限。若无法获取，会自动使用代码中设置的默认位置。

**Q：`ModuleNotFoundError: No module named 'pytz'`？**
> 运行 `pip install pytz` 安装即可。

---

## 贡献与交流

感谢 腾讯元宝、DeepSeek、GitHub Copilot 的大力支持！

欢迎提 Issue 或 PR 交流改进意见。

---

**本项目仅供学习和交流，使用第三方 API 请遵守各平台服务条款。**
