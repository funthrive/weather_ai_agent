# Weather AI Agent

[简体中文](README.md) · **English**

Check current weather, alerts, and recent history on your own computer. Use your own OpenWeather key, and optionally a DeepSeek key for advice. The app does not require its own account.

[Run locally](#run-locally) · [Configuration](#configuration) · [First use](#first-use) · [Updates and verification](#updates-and-verification)

## Run locally

Install Git and Python 3. The commands were checked on Windows with Python 3.14. Use the matching paths below on macOS and Linux.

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

To reproduce the verified dependency set on Windows with Python 3.14, substitute [requirements-win-py314.lock.txt](requirements-win-py314.lock.txt) for requirements.txt in the install command. Use the regular requirements file elsewhere.

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). With no keys, you see setup help; the app does not request location or call either provider. Press Ctrl+C to stop.

## Configuration

Copy [`.env.example`](.env.example) to `.env` in the same directory. If `.env` already exists, edit it instead of replacing it. Save and restart. Environment variables take precedence over `.env`.

| Variable | Purpose |
| --- | --- |
| `OWM_API_KEY` | Required for weather, alerts, and place lookup. Your [OpenWeather key](https://home.openweathermap.org/api_keys) needs access to [One Call 3.0](https://openweathermap.org/api/one-call-3). |
| `DEEPSEEK_API_KEY` | Optional. [Create your own key](https://platform.deepseek.com/api_keys). Leave it empty to check weather without model calls. |
| `DEEPSEEK_MODEL` | Optional; defaults to `deepseek-flash`. See [model names and pricing](https://api-docs.deepseek.com/quick_start/pricing/). |
| `WEATHER_DB_PATH` | Optional; defaults to `weather_ai.db` in the project directory. Set an absolute path or a path relative to the project. The parent directory must already exist and be writable. |

**OpenWeather allowance.** The [One Call FAQ](https://openweathermap.org/faq) lists the first **1,000 One Call requests per day** as free, with a default daily limit of **2,000 requests**. The limit is not the free allowance, and requests beyond the allowance may be billed. Before your first query, check the One Call daily limit under **Billing plans** in [your OpenWeather account](https://home.openweathermap.org/). To stay within the free allowance, make sure the limit is at most **1,000 requests per day**. Check your account for your actual eligibility and settings.

This is a **local, personal service**. `app.py` listens on `127.0.0.1:5000` and ignores `DEBUG`. It has no multi-user authentication. Do not expose the Flask server or a proxy to it on the public internet.

## First use

1. Pick “中文” or “English” at the top. Until you choose, the app follows browser preferences, supporting Simplified Chinese and English; other languages fall back to English. Your choice is remembered in this browser. Switching languages reloads the page and stops scheduled updates without re-querying your previous location.
2. Choose a location before making a request. Click “Use browser location” or enter latitude and longitude and click “Check this location.” Declining browser location leaves manual input available; no city is selected for you. Use “Change location” to pick another place without reloading. Submitting clears the previous place and stops scheduled updates. Late results from that place cannot appear under the new one.
3. When the temperature appears, “Show history” lists past weather for **the same coordinates**. Times use the weather location’s time zone, or UTC if the provider does not supply a valid zone. Units stay °C, m/s, and hPa; changing language does not change units or history.
4. With DeepSeek configured, click “Get advice.” New advice follows the selected language. Weather descriptions, place names, saved text, and alerts may retain the source language.
5. Scheduled updates are optional (30–3600 seconds). If you enable them, start at **600 seconds (10 minutes)**, the [recommended interval for One Call 3.0](https://openweathermap.org/api/one-call-3). Updates run only while this page stays open. An advice check waits for that round’s weather request to succeed. Closing the page or selecting “Stop scheduled updates” stops future rounds, not a request that has already been sent.

### Data and charges

- OpenWeather receives coordinates. The app stores forecasts and generated advice in your SQLite file. DeepSeek receives weather content without the app’s latitude and longitude fields, but forecasts or alert text can still mention places.
- One tab running for 24 hours at 600-second intervals makes about **144 scheduled One Call requests**. Leave room for manual refreshes, other tabs, and other apps and keys on the same subscription. That count does not include place lookups or DeepSeek calls.
- DeepSeek may charge for usage. A change check may call the model even when there is no new advice. For severe weather, follow your local weather authority.
- Do not commit or share `.env`, databases, real coordinates, provider responses, or API keys.

## Troubleshooting

| What you see | First check |
| --- | --- |
| Still on setup after restarting | `.env` must be next to `app.py`, not saved as `.env.txt`. |
| Weather fails or a 401 appears in the log | Check the key, One Call 3.0 access, and usage limits. Stop scheduled updates and make one manual request. |
| The log shows an OpenWeather `429` response | Pause scheduled updates first. Check the upstream limits and usage in **Billing plans**, including other requests on the same subscription. Once you have capacity, try one manual refresh. A `429` alone does not tell you which limit was hit or whether any charges were incurred. |
| No location button | Browser location needs a trusted origin (the local address normally qualifies); you can still enter coordinates. |
| Advice is disabled or fails | Load weather first, then check the DeepSeek key, account balance, and model name. Clear the key and restart to disable advice. |
| Missing older history | History uses exact coordinates. If you started an older build from a different directory, the database may be there; see the upgrade note below. |

## Updates and verification

Stop the service and privately back up `.env`, the SQLite database, and any remaining SQLite companion files. With a clean checkout, run `git pull --ff-only`, reinstall dependencies, and restart. When upgrading from a version that kept its database outside the project directory, point `WEATHER_DB_PATH` at the original file. No conversion or upload is required.

The [first-run tests](tests/test_first_run.py) check configuration and provider boundaries; the [language, time-zone, and documentation tests](tests/test_i18n.py) run with the same command. The suite does not call providers or read your history:

- Windows: `.\.venv\Scripts\python.exe -m unittest discover -s tests`
- macOS / Linux: `.venv/bin/python -m unittest discover -s tests`

For an optional [browser regression check](tests/browser_location_race.py), install Playwright in the virtual environment. On Windows with Edge, run `.\.venv\Scripts\python.exe tests/browser_location_race.py --channel msedge`. On macOS or Linux with Playwright Chromium installed, run `.venv/bin/python tests/browser_location_race.py`. Local fixtures simulate slow requests and cover quick location changes, failures, and switching languages in both locales without calling providers.

[Flask entry point](app.py) · [Configuration](config.py) · [UI translations](locales.json) · [Page template](templates/index.html)

For learning and personal use. Follow the terms of the services you use. Thanks to DeepSeek and GitHub Copilot.
