# Weather AI Agent · 天气助手

在本机查天气、看预警和历史记录。也可以接入自己的 DeepSeek 账号，按需生成出行和生活建议。

**没有密钥也能先打开页面。** 只看天气需要 OpenWeather，不需要 DeepSeek。只有选择位置后才会查询天气，拒绝定位不会替你选城市。

[本地启动](#本地启动) · [配置天气和建议](#配置天气和建议) · [常见问题](#常见问题) · [English](#english-quick-start)

## 本地启动

准备 Git 和 Python 3（已用 Python 3.14 验证）。先下载源码：

```sh
git clone https://github.com/funthrive/weather_ai_agent.git
cd weather_ai_agent
```

根据操作系统选一组命令。它们直接使用虚拟环境中的 Python，不需要激活脚本。

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

**macOS / Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

打开 [http://127.0.0.1:5000](http://127.0.0.1:5000)。首次使用且没有密钥时，应该看到配置说明，不会请求定位或反复重试。按 Ctrl+C 停止。

## 配置天气和建议

把根目录的 [`.env.example`](.env.example) 复制一份，改名为 `.env`。如果已有 `.env`，请直接编辑原文件，**不要覆盖**。

| 变量 | 什么时候需要 |
| --- | --- |
| `OWM_API_KEY` | 查询天气、预警和城市名时必填。请确认自己的 [OpenWeather 账户](https://home.openweathermap.org/api_keys)能访问 [One Call 3.0](https://openweathermap.org/api/one-call-3)。普通 Key 不代表已有该接口权限。 |
| `DEEPSEEK_API_KEY` | 可选。留空就只查天气，不调用模型。要启用建议，可在 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys)创建自己的 Key。 |
| `DEEPSEEK_MODEL` | 可选，默认 `deepseek-flash`。可用名称和费用见 [DeepSeek 模型文档](https://api-docs.deepseek.com/quick_start/pricing/)。 |

保存后重新运行对应系统的最后一条启动命令，刷新页面。环境变量优先于 `.env`。本地启动固定关闭 Flask 调试模式，不读取 `DEBUG`。

### 第一次查询

1. 点击「使用浏览器定位」，或手动填写纬度、经度后点「查询此位置」。未取得定位时仍可手填，坐标可以为 0。想换位置时刷新页面重新选择。
2. 看到温度和更新时间后，可点「查看历史记录」查看**同一组坐标**的历史天气。浏览器定位有轻微偏差时，历史结果可能不同。
3. 配置了 DeepSeek 后，点「给我点建议」生成一次建议。模型请求失败会显示提示，可以自行决定是否重试。
4. 「启动定时更新」只在当前页面有效，默认不启动。可设 30 至 3600 秒。天气刷新成功后才会判断是否更新建议；只看天气时不会请求模型。点「停止定时更新」或关闭页面可停止后续轮次。

### 数据与费用

- 查询的位置会发给 OpenWeather。天气、坐标和生成的建议保存在启动目录的 `weather_ai.db` 中。生成 AI 建议时，发给 DeepSeek 的天气数据也可能包含坐标。
- 天气请求和模型调用都可能产生费用。即使最终没有新建议，自动判断天气变化也可能调用模型。以 60 秒为间隔，连续运行一小时约有 60 次定时天气查询，未计手动刷新、地名查询和 AI 请求。
- 本项目默认只监听 `127.0.0.1:5000`，没有多用户登录。不要把 Flask 开发服务直接暴露到公网，也不要提交或分享 `.env`、真实坐标、数据库、接口响应或密钥。

## 常见问题

| 现象 | 处理方式 |
| --- | --- |
| 配置后仍显示首次使用 | 确认文件名不是 `.env.txt`，文件与 `app.py` 同级；重启进程，再刷新页面。 |
| 天气获取失败或服务端提示 401 | 检查 Key、One Call 3.0 的访问权限和当前用量限制。先关闭定时更新，确认能手动查询。 |
| AI 按钮不可用 | 确认已配置 DeepSeek Key、重启服务，并且天气已成功加载。天气刷新或生成建议期间按钮也会暂时停用。 |
| 有天气却生成不了建议 | 检查网络、账户可用额度和模型名称。只需要天气时可留空 AI Key。 |

## 更新与验证

停止服务，私下备份 `.env`、`weather_ai.db` 和仍存在的数据库伴随文件。在没有本地源码改动的 Git 检出中运行 `git pull --ff-only`，重新安装依赖并启动。**从旧版升级请注意**：直接运行 `app.py` 现在只监听本机；查询位置由你主动选择；模型可在 `.env` 中指定。

[离线测试](tests/test_first_run.py)使用本地替代响应，不查询真实天气、发送模型请求或写入历史。在仓库根目录运行：

- Windows：`.\.venv\Scripts\python.exe -m unittest discover -s tests`
- macOS / Linux：`.venv/bin/python -m unittest discover -s tests`

[Flask 入口](app.py) · [环境配置](config.py) · [天气与建议逻辑](core/) · [页面](templates/index.html) · [交互脚本](static/script.js)

## English quick start

Run the [commands for your OS](#本地启动) and open [the local dashboard](http://127.0.0.1:5000). No keys are needed to see the setup screen. Copy `.env.example` to `.env`, set `OWM_API_KEY` with access to One Call 3.0, then restart. Choose browser location or enter coordinates manually. Leave `DEEPSEEK_API_KEY` empty for weather-only mode.

Weather queries send coordinates to OpenWeather. AI advice may send location-bearing weather data to DeepSeek. Scheduled updates are opt-in and may incur charges. Keep the local database and credentials private.

---

仅供学习交流。使用第三方服务时请遵守相应条款。感谢 DeepSeek 和 GitHub Copilot 的支持。
