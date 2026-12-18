# Weather AI Agent · 天气助手

**简体中文** · [English](README.en.md)

在自己的电脑查天气、看预警和历史记录。用自己的 OpenWeather Key 查天气；DeepSeek 建议可选，无需注册本项目的账号。

[本地启动](#本地启动) · [配置](#配置) · [第一次使用](#第一次使用) · [更新与验证](#更新与验证)

## 本地启动

需要 Git 和 Python 3。以下命令在 Windows 的 Python 3.14 上验证过；macOS 和 Linux 使用下列对应路径。

```sh
git clone https://github.com/funthrive/weather_ai_agent.git
cd weather_ai_agent
```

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

Windows Python 3.14 下想复现本次验收的依赖组合，可将安装命令中的 requirements.txt 换成 [requirements-win-py314.lock.txt](requirements-win-py314.lock.txt)。其他环境使用常规依赖文件。

打开 [http://127.0.0.1:5000](http://127.0.0.1:5000)。没有密钥时，页面显示配置帮助，不会请求定位、天气或模型。Ctrl+C 停止。

## 配置

将 [`.env.example`](.env.example) 复制为同目录的 `.env`。已有 `.env` 请直接编辑，不要覆盖。保存后重启服务。环境变量优先于 `.env`。

| 变量 | 用途 |
| --- | --- |
| `OWM_API_KEY` | 查询天气、预警和地点时必填。自己的 [OpenWeather Key](https://home.openweathermap.org/api_keys) 需要能访问 [One Call 3.0](https://openweathermap.org/api/one-call-3)。 |
| `DEEPSEEK_API_KEY` | 可选。[自行创建](https://platform.deepseek.com/api_keys)。留空就只查天气，不请求模型。 |
| `DEEPSEEK_MODEL` | 可选，默认 `deepseek-flash`。[模型名和费用](https://api-docs.deepseek.com/quick_start/pricing/)。 |
| `WEATHER_DB_PATH` | 可选，默认是项目目录内的 `weather_ai.db`。可用绝对路径或相对项目目录的路径。父目录需已存在，并且运行账号可写。 |

**OpenWeather 配额。** [One Call FAQ](https://openweathermap.org/faq) 列出的免费额度是每天前 **1,000 次** One Call 调用，默认日调用上限是 **2,000 次**。上限不是免费额度，超出免费额度的调用可能收费。首次查询前，请在 [OpenWeather 账户](https://home.openweathermap.org/)的 **Billing plans** 核对 One Call 日上限；若希望控制在免费额度内，确保上限不高于 **1,000 次/天**。以自己账户显示的资格和设置为准。

长期运行也仅作为**个人本机服务**。`app.py` 固定监听 `127.0.0.1:5000`，不读取 `DEBUG`；没有多用户认证，不要直接对公网开放 Flask 服务或代理。

## 第一次使用

1. 顶部可选「中文」或「English」。未选时跟随浏览器偏好，支持简体中文和英语，其他语言回落英语。语言选择保存在这个浏览器；切换会重新加载页面并停止定时更新，不会重新查询上次位置。
2. 先选位置：「使用浏览器定位」，或手填经纬度后点「查询此位置」。拒绝定位仍可手填，不会给你代选城市。点「更换位置」可在当前页重新选择。提交后会清掉上一地点的显示并停止定时更新；旧请求即使后来返回，也不会显示在新地点上。
3. 温度显示后可点「查看历史记录」，查看**同一组坐标**的以往天气。时间按天气地点的时区显示，供应商未给有效时区时使用 UTC。数据单位保持 °C、m/s 和 hPa，语言切换不改单位或历史。
4. 配置 DeepSeek 后可点「获取建议」。新建议跟随所选语言；天气描述、地名、历史文字和机构预警可能保留来源语言。
5. 定时更新可选（30–3600 秒）。如果开启，建议从 **600 秒（10 分钟）**开始，符合 [One Call 3.0 的刷新建议](https://openweathermap.org/api/one-call-3)。定时更新仅在本页打开时运行；当轮天气成功后才会尝试生成建议。关闭页面或点「停止定时更新」会停止后续轮次，不会撤销已经发出的请求。

### 数据与费用

- OpenWeather 收到查询坐标；历史与生成的建议保存在自己的 SQLite 文件中。DeepSeek 收到天气内容，不接收应用发送的经纬度字段，但天气和预警文字可能包含地名。
- 单个标签页按 600 秒间隔连续运行 24 小时，约有 **144 次**定时 One Call 查询。为手动刷新、其他标签页，以及使用同一订阅的其他应用和 Key 留出余量。地名和 DeepSeek 查询不在这 144 次里。
- DeepSeek 可能按用量收费；即使没有新建议，判断变化也可能调用模型。恶劣天气以当地气象部门预警为准。
- 不要提交或分享 `.env`、数据库、真实坐标、接口响应或 API Key。

## 常见问题

| 现象 | 先检查 |
| --- | --- |
| 重启后仍显示首次使用 | `.env` 与 `app.py` 必须同级，注意不要保存成 `.env.txt`。 |
| 天气获取失败或日志出现 401 | 核对 Key、One Call 3.0 权限和用量。先关闭定时更新，只试一次手动查询。 |
| 日志显示 OpenWeather 返回 `429` | 先停用定时更新，在 **Billing plans** 核对上游配额和用量，留意同订阅下的其他请求。等可用额度恢复后再手动试一次。`429` 本身不能说明触发了哪项限制或有无扣费。 |
| 没有定位按钮 | 浏览器定位需要可信页面（本机地址通常满足）；仍可手动输入坐标。 |
| AI 按钮不可用或生成失败 | 先成功加载天气，再检查 DeepSeek 的 Key、账户额度及模型名。不使用建议可清空 Key 后重启。 |
| 旧历史看不到 | 历史按坐标查询。旧版如果从其他目录启动，数据库可能在那里；按下面的升级说明指定路径。 |

## 更新与验证

停止服务，私下备份 `.env`、SQLite 数据库和仍存在的伴随文件。工作区干净时运行 `git pull --ff-only`，重新安装依赖并启动。从旧版升级时，如果数据库不在项目目录，请将 `WEATHER_DB_PATH` 指向原文件；不需要公开、转换或覆盖旧历史。

用 [离线测试](tests/test_first_run.py) 检查启动和密钥边界；[双语、时区和文档测试](tests/test_i18n.py) 也包含在下列命令中。测试不访问真实供应商，不使用已有历史：

- Windows：`.\.venv\Scripts\python.exe -m unittest discover -s tests`
- macOS / Linux：`.venv/bin/python -m unittest discover -s tests`

可选的[浏览器回归测试](tests/browser_location_race.py)：在虚拟环境里安装 Playwright 后，Windows 有 Edge 可运行 `.\.venv\Scripts\python.exe tests/browser_location_race.py --channel msedge`；macOS / Linux 有 Playwright Chromium 可运行 `.venv/bin/python tests/browser_location_race.py`。测试用本地延迟替代服务验证中英界面快速换位置、失败和语言切换，不访问真实供应商。

[Flask 入口](app.py) · [环境配置](config.py) · [界面翻译](locales.json) · [页面](templates/index.html)

仅供学习交流。使用第三方服务请遵守相应条款。感谢 DeepSeek 和 GitHub Copilot 的支持。
