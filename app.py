"""A local-only weather dashboard. External requests require configured keys."""
from flask import Flask, g, jsonify, make_response, render_template, request
import requests

from config import DeepSeekConfig, WeatherConfig
from core.ai_advisor import get_ai_advice
from core.database import init_db, save_weather_record, save_advice_record, get_weather_history, get_advice_history
from core.i18n import CATALOGUE, LOCALE_COOKIE, choose_locale, language_tag, tr
from core.weather import get_weather_data, get_weather_alerts, format_weather_data, weather_zone

app = Flask(__name__)
init_db()


@app.before_request
def set_locale():
    preferences = [tag for tag, quality in request.accept_languages if quality > 0]
    g.locale = choose_locale(request.args.get("lang"), request.cookies.get(LOCALE_COOKIE), preferences)


@app.after_request
def response_headers(response):
    if request.endpoint != "static":
        response.headers["Content-Language"] = g.get("locale", "en")
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.vary.update(["Accept-Language", "Cookie"])
    return response


def valid_location(lat, lon):
    return (type(lat) in (int, float) and type(lon) in (int, float)
            and -90 <= lat <= 90 and -180 <= lon <= 180)


def payload():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def error(key, status):
    return jsonify(error=tr(g.locale, key), error_code=key), status


@app.get("/")
def index():
    locale = g.locale
    response = make_response(render_template(
        "index.html",
        locale=locale,
        strings=CATALOGUE[locale],
        t=lambda key, **values: tr(locale, key, **values),
        weather_ready=bool(WeatherConfig.API_KEY),
        ai_ready=bool(DeepSeekConfig.API_KEY),
    ))
    if language_tag(request.args.get("lang")):
        response.set_cookie(LOCALE_COOKIE, locale, max_age=365 * 24 * 60 * 60,
                            samesite="Lax", httponly=True, secure=request.is_secure)
    return response


@app.post("/get_weather")
def get_weather():
    if not WeatherConfig.API_KEY:
        return error("weather_config_error", 503)
    data = payload()
    if data is None:
        return error("request_invalid", 400)
    lat, lon = data.get("lat"), data.get("lon")
    if not valid_location(lat, lon):
        return error("coordinate_error", 400)
    try:
        weather = get_weather_data(lat, lon, g.locale)
        if not weather:
            return error("weather_provider_error", 502)
        alerts = get_weather_alerts(weather, g.locale)
        zone = weather_zone(weather.get("timezone")).zone
        source = "auto" if data.get("source") == "auto" else "manual"
        record_id = save_weather_record(lat, lon, weather, alerts, source=source)
        return jsonify(success=True, weather=weather, timezone=zone, alerts=alerts, record_id=record_id)
    except Exception:
        return error("weather_data_error", 500)


@app.post("/get_location_name")
def get_location_name():
    data = payload()
    if data is None:
        return error("request_invalid", 400)
    lat, lon = data.get("lat"), data.get("lon")
    if WeatherConfig.API_KEY and valid_location(lat, lon):
        try:
            result = requests.get(
                "https://api.openweathermap.org/geo/1.0/reverse",
                params={"lat": lat, "lon": lon, "limit": 1, "appid": WeatherConfig.API_KEY},
                timeout=10,
            )
            if result.status_code == 200:
                places = result.json()
                if places:
                    place = places[0]
                    names = place.get("local_names") or {}
                    language = "zh" if g.locale == "zh-CN" else "en"
                    name = names.get(language) or place.get("name")
                    # Names and alerts from providers may be in a local language. Keep their meaning.
                    parts = [name, place.get("state"), place.get("country")]
                    return jsonify(location_name=", ".join(p for p in parts if isinstance(p, str) and p))
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError, AttributeError):
            pass
    return jsonify(location_name="")


@app.post("/get_advice")
def get_advice():
    if not DeepSeekConfig.API_KEY:
        return error("ai_config_error", 503)
    data = payload()
    if data is None:
        return error("request_invalid", 400)
    try:
        weather = data.get("weather_data")
        baseline = data.get("last_update_weather_data")
        record_id = data.get("record_id")
        force_update = data.get("force_update") is True
        result = get_ai_advice(weather, baseline, force_update, g.locale)
        advice = result.get("advice")
        need_update = result.get("need_update")
        if need_update and type(record_id) is int and record_id > 0 and advice:
            save_advice_record(record_id, advice, update_type="forced" if force_update else "auto")
        return jsonify(success=True, advice=advice, need_update=need_update,
                       discard_previous=result.get("discard_previous", False))
    except Exception:
        return error("advice_unavailable", 502)


@app.post("/get_history")
def get_history():
    data = payload()
    if data is None:
        return error("request_invalid", 400)
    lat, lon = data.get("lat"), data.get("lon")
    if not valid_location(lat, lon):
        return error("coordinate_error", 400)
    limit = data.get("limit", 10)
    limit = max(1, min(limit, 100)) if type(limit) is int else 10
    try:
        history = get_weather_history(lat, lon, limit)
        advice_history = get_advice_history(lat, lon, limit)
        formatted = []
        for record in history:
            weather = record["weather_data"]
            formatted.append({
                "id": record["id"],
                "timestamp": record["timestamp"],
                "observed_at": record["observed_at"],
                "formatted": format_weather_data(weather, g.locale),
                "alerts": get_weather_alerts(weather, g.locale) if "alerts" in weather else record["alerts"],
                "source": record["source"],
                "advice_history": advice_history,
                "timezone": record["timezone"],
            })
        return jsonify(success=True, history=formatted)
    except Exception:
        return error("history_data_error", 500)


if __name__ == "__main__":
    app.run(debug=False, host="127.0.0.1", port=5000)
