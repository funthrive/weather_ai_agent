"""OpenWeather lookup and locale-aware presentation."""
from datetime import datetime, timezone

import pytz
import requests
from config import WeatherConfig
from core.i18n import tr


def weather_zone(name):
    try:
        return pytz.timezone(name) if isinstance(name, str) and name else pytz.UTC
    except pytz.UnknownTimeZoneError:
        return pytz.UTC


def get_weather_data(lat, lon, locale="en"):
    try:
        response = requests.get(
            WeatherConfig.API_URL,
            params={
                "lat": lat, "lon": lon, "appid": WeatherConfig.API_KEY,
                "units": WeatherConfig.UNITS, "lang": "zh_cn" if locale == "zh-CN" else "en",
            },
            timeout=10,
        )
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict) and isinstance(data.get("current"), dict):
                return data
        print(f"OpenWeather request did not return weather ({response.status_code})")
    except (requests.RequestException, ValueError):
        print("OpenWeather request failed")
    return None


def rows(weather_data, locale):
    current = weather_data.get("current") or {}
    conditions = current.get("weather") or [{}]
    description = conditions[0].get("description") if isinstance(conditions[0], dict) else None

    def value(key, unit):
        number = current.get(key)
        if type(number) not in (int, float):
            return "—"
        return f"{number:g}{unit}"

    feels = value("feels_like", " °C")
    return [
        (tr(locale, "temperature"), value("temp", " °C") + f" ({tr(locale, 'feels_like', value=feels)})"),
        (tr(locale, "humidity"), value("humidity", "%")),
        (tr(locale, "conditions"), description or "—"),
        (tr(locale, "wind"), value("wind_speed", " m/s")),
        (tr(locale, "pressure"), value("pressure", " hPa")),
        (tr(locale, "timezone"), weather_zone(weather_data.get("timezone")).zone),
    ]


def format_weather_data(weather_data, locale="en"):
    return "\n".join(f"{label}: {value}" for label, value in rows(weather_data, locale))


def get_weather_alerts(weather_data, locale="en"):
    zone = weather_zone(weather_data.get("timezone"))
    texts = []
    for alert in weather_data.get("alerts") or []:
        if not isinstance(alert, dict) or not alert.get("event"):
            continue
        text = [str(alert["event"])]
        try:
            start, end = (datetime.fromtimestamp(alert[key], tz=timezone.utc).astimezone(zone)
                          for key in ("start", "end"))
            text.append(tr(locale, "alert_time", start=start.strftime("%Y-%m-%d %H:%M %Z"),
                           end=end.strftime("%Y-%m-%d %H:%M %Z")))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            pass
        if alert.get("description"):
            text.append(str(alert["description"]))
        if alert.get("sender_name"):
            text.append(tr(locale, "alert_issuer", issuer=alert["sender_name"]))
        texts.append("\n".join(text))
    return texts
