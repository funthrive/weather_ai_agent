# 主应用文件：创建Web服务，处理前端请求
from flask import Flask, render_template, request, jsonify
from core.weather import get_weather_data, get_weather_alerts, format_weather_data
from core.ai_advisor import get_ai_advice
from core.database import init_db, save_weather_record, save_advice_record, get_weather_history, get_advice_history
import requests
from config import DeepSeekConfig, WeatherConfig

app = Flask(__name__)
init_db()

def valid_location(lat, lon):
    return (type(lat) in (int, float) and type(lon) in (int, float)
            and -90 <= lat <= 90 and -180 <= lon <= 180)


@app.route('/')
def index():
    return render_template(
        'index.html',
        weather_ready=bool(WeatherConfig.API_KEY),
        ai_ready=bool(DeepSeekConfig.API_KEY),
    )

@app.route('/get_weather', methods=['POST'])
def get_weather():
    """
    获取天气数据：接收经纬度，返回天气数据并存库
    """
    if not WeatherConfig.API_KEY:
        return jsonify({'error': '请先在 .env 中填写 OWM_API_KEY，再重启服务。'}), 503
    try:
        data = request.get_json()
        lat = data.get('lat')
        lon = data.get('lon')

        if not valid_location(lat, lon):
            return jsonify({'error': '需要有效的纬度和经度。'}), 400

        weather_data = get_weather_data(lat, lon)

        if weather_data:
            alerts = get_weather_alerts(weather_data)
            record_id = save_weather_record(lat, lon, weather_data, alerts, source='manual')
            return jsonify({
                'success': True,
                'weather': weather_data,
                'alerts': alerts,
                'record_id': record_id
            })
        else:
            return jsonify({'error': '暂时无法获取天气，请检查网络、OWM_API_KEY 和 One Call 3.0 权限。'}), 502

    except Exception:
        return jsonify({'error': '处理天气数据失败，请稍后刷新。'}), 500

@app.route('/get_location_name', methods=['POST'])
def get_location_name():
    """
    反向地理编码：经纬度转城市名
    """
    data = request.get_json()
    lat = data.get('lat')
    lon = data.get('lon')
    try:
        api_key = WeatherConfig.API_KEY
        if not api_key or not valid_location(lat, lon):
            return jsonify({'location_name': ''})
        resp = requests.get(
            'https://api.openweathermap.org/geo/1.0/reverse',
            params={'lat': lat, 'lon': lon, 'limit': 1, 'appid': api_key},
            timeout=10,
        )
        if resp.status_code == 200 and resp.json():
            info = resp.json()[0]
            name = info.get('name', '')
            country = info.get('country', '')
            state = info.get('state', '')
            display = name
            if state:
                display += f', {state}'
            if country:
                display += f', {country}'
            return jsonify({'location_name': display})
        return jsonify({'location_name': ''})
    except (requests.RequestException, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return jsonify({'location_name': ''})

@app.route('/get_advice', methods=['POST'])
def get_advice():
    """
    获取AI建议：由前端传入天气数据和基准数据，返回建议及是否更新标志
    """
    if not DeepSeekConfig.API_KEY:
        return jsonify({'error': 'AI 建议未启用。请填写 DEEPSEEK_API_KEY 并重启服务。'}), 503
    try:
        data = request.get_json()
        weather_data = data.get('weather_data')
        last_update_weather_data = data.get('last_update_weather_data')
        record_id = data.get('record_id')
        force_update = data.get('force_update', False)

        ai_result = get_ai_advice(weather_data, last_update_weather_data, force_update)
        advice = ai_result.get('advice')
        need_update = ai_result.get('need_update', False)

        # 只在真正更新了建议时才存库
        if need_update and record_id and advice:
            save_advice_record(record_id, advice, update_type='forced' if force_update else 'auto')

        return jsonify({
            'success': True,
            'advice': advice,
            'need_update': need_update
        })

    except Exception:
        return jsonify({'error': '暂时无法生成建议，请稍后重试。'}), 502

@app.route('/get_history', methods=['POST'])
def get_history():
    """
    获取历史记录
    """
    try:
        data = request.get_json()
        lat = data.get('lat')
        lon = data.get('lon')
        limit = data.get('limit', 10)

        if not valid_location(lat, lon):
            return jsonify({'error': '需要有效的纬度和经度。'}), 400

        history = get_weather_history(lat, lon, limit)
        formatted_history = []
        for record in history:
            advice_history = get_advice_history(record['latitude'], record['longitude'], limit)
            formatted_history.append({
                'id': record['id'],
                'timestamp': record['timestamp'],
                'formatted': format_weather_data(record['weather_data']),
                'alerts': record['alerts'],
                'source': record['source'],
                'advice_history': advice_history,
                'timezone': record.get('timezone', 'Asia/Shanghai')
            })

        return jsonify({
            'success': True,
            'history': formatted_history
        })

    except Exception:
        return jsonify({'error': '获取历史记录失败，请稍后重试。'}), 500


if __name__ == '__main__':
    app.run(debug=False, host='127.0.0.1', port=5000)
