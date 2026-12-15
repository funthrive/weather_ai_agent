# AI建议生成模块：负责调用DeepSeek API生成天气建议和判断是否需要更新

import requests
import json
from config import DeepSeekConfig


def extract_brief_current(weather):
    """
    提取 current 部分（去掉 sunrise/sunset）及 alerts，用于基准数据比对
    """
    if not weather or 'current' not in weather:
        return {}
    current = dict(weather['current'])
    current.pop('sunrise', None)
    current.pop('sunset', None)
    return {
        "current": current,
        "alerts": weather.get('alerts', [])
    }


def _call_api(system_prompt, user_message, json_mode=False):
    """
    封装 DeepSeek API 调用，返回响应文本，失败时返回 None
    """
    headers = {
        "Authorization": f"Bearer {DeepSeekConfig.API_KEY}",
        "Content-Type": "application/json"
    }
    data = {
        "model": DeepSeekConfig.MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message}
        ],
        "thinking": {"type": "disabled"},
        "stream": False
    }
    if json_mode:
        data["response_format"] = {"type": "json_object"}

    try:
        response = requests.post(
            f"{DeepSeekConfig.API_URL}/chat/completions",
            headers=headers,
            json=data,
            timeout=(10, 60),
        )
        if response.status_code == 200:
            return response.json()['choices'][0]['message']['content']
        else:
            print(f"DeepSeek API请求失败，状态码: {response.status_code}")
            return None
    except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
        print("DeepSeek 请求失败或返回内容不完整")
        return None


def _judge_weather_change(current_weather_data, last_update_weather_data):
    """
    第一步：判断天气变化是否显著，返回判断结果和原因。
    :return: {"need_update": bool, "reasons": str}
    """
    system_prompt = """你是一个天气监控系统的判断模块。请比较以下两份天气数据，判断当前天气相比上次推送时是否发生了显著变化。

显著变化的判断标准（满足其一即可）：
- 体感温度（feels_like）变化超过 3°C
- 天气状态发生明显变化（如晴转雨、雨转晴等）
- 风速变化超过 5m/s 或风向偏转超过 45°
- 出现新的气象预警信息
- 湿度变化超过 20%

请严格按以下 JSON 格式输出，不要有任何额外文字：

变化不显著时：
{"need_update": false, "reasons": ""}

变化显著时：
{"need_update": true, "reasons": "简要列出发生了哪些显著变化及具体数值（如：体感温度从28°C升至33°C；风速从2m/s增至9m/s）"}"""

    # 两侧统一使用 extract_brief_current，确保字段对称（均去除 sunrise/sunset）
    current_for_judge = extract_brief_current(current_weather_data)
    last_for_judge = extract_brief_current(last_update_weather_data)
    user_message = (
        f"当前天气数据：\n{json.dumps(current_for_judge, indent=2)}"
        f"\n\n上次推送建议时的基准数据（用于对比）：\n{json.dumps(last_for_judge, indent=2)}"
    )

    raw = _call_api(system_prompt, user_message, json_mode=True)
    if raw is None:
        print("判断模块API调用失败，跳过本次更新判断")
        return {"need_update": False, "reasons": "", "api_error": True}

    try:
        result = json.loads(raw)
        return {
            "need_update": bool(result.get("need_update", False)),
            "reasons": result.get("reasons", "")
        }
    except Exception as e:
        print(f"判断模块JSON解析失败: {e}")
        return {"need_update": False, "reasons": "", "api_error": True}


def _generate_advice(current_weather_data, reasons=""):
    """
    第二步（或强制更新）：基于天气数据生成建议文本。
    :param reasons: 自动监控时由判断模块传入的变化原因；force_update 时为空
    :return: 建议文本（markdown 格式），失败返回 None
    """
    # 根据是否有变化原因，使用不同的章节结构
    if reasons:
        chapters = """1. 今日建议：针对当前天气给出实用建议。
2. 本次变化说明：根据提供的变化原因，说明此次发生了哪些变化，并给出针对性建议。
3. 未来几日提醒：如果有未来天气趋势，给出提醒。
4. 安全建议：针对天气和预警给出安全方面的建议。
5. 预警信息特别建议（只有有预警信息才需要）：如果有预警信息，请单独给出特别提醒。"""
    else:
        chapters = """1. 今日建议：针对当前天气给出实用建议。
2. 未来几日提醒：如果有未来天气趋势，给出提醒。
3. 安全建议：针对天气和预警给出安全方面的建议。
4. 预警信息特别建议（只有有预警信息才需要）：如果有预警信息，请单独给出特别提醒。
5. 其他你认为需要给出的建议"""

    system_prompt = f"""你是一个专业的天气助手。请根据提供的天气数据生成一份结构化的天气建议。
务必采用 markdown 格式规范回答以保证美观，但不要用代码块（```）包裹，内容包括：
{chapters}
建议要具体、实用、简洁，适合普通用户的日常生活。"""

    user_message = f"当前天气数据（完整）：\n{json.dumps(current_weather_data, indent=2)}"
    if reasons:
        user_message += f"\n\n本次变化原因（请在'本次变化说明'部分重点体现）：{reasons}"

    return _call_api(system_prompt, user_message, json_mode=False)


def get_ai_advice(current_weather_data, last_update_weather_data=None, force_update=False):
    """
    基于天气数据获取AI建议
    :param current_weather_data: 当前天气数据字典
    :param last_update_weather_data: 上次推送建议时的天气数据（用于判断变化显著性）
    :param force_update: 是否强制更新建议（"给我点建议"时使用）
    :return: {"advice": str, "need_update": bool}
    """
    if not current_weather_data:
        return {"advice": "无法获取天气数据，请检查网络连接或API配置", "need_update": False}

    try:
        # 去除 daily 中无关的天文字段，减少 token 消耗
        if 'daily' in current_weather_data:
            for day in current_weather_data['daily']:
                for key in ('sunrise', 'sunset', 'moonrise', 'moonset', 'moon_phase'):
                    day.pop(key, None)

        if force_update:
            # 强制更新：直接生成建议，无需判断
            advice = _generate_advice(current_weather_data)
            if not advice:
                return {"advice": "抱歉，暂时无法生成建议。请稍后再试。", "need_update": False}
            return {"advice": advice, "need_update": True}

        else:
            # 自动监控：两步走
            # 第一步：判断天气变化是否显著
            if last_update_weather_data:
                judgment = _judge_weather_change(current_weather_data, last_update_weather_data)
            else:
                # 无基准数据（首次）：直接推送，reasons 留空以使用无"变化说明"的章节结构
                judgment = {"need_update": True, "reasons": ""}

            if judgment.get("api_error"):
                return {"advice": "暂时无法判断天气变化，请检查 AI 服务配置。", "need_update": False}
            if not judgment["need_update"]:
                print("天气变化不显著，无需更新建议")
                return {"advice": "", "need_update": False}

            # 第二步：变化显著，带原因生成建议
            print(f"天气变化显著，原因：{judgment['reasons']}，开始生成建议")
            advice = _generate_advice(current_weather_data, reasons=judgment["reasons"])
            if not advice:
                return {"advice": "抱歉，暂时无法生成建议。请稍后再试。", "need_update": False}
            return {"advice": advice, "need_update": True}

    except Exception as e:
        print(f"AI建议生成错误: {e}")
        return {"advice": "抱歉，暂时无法生成建议。请稍后再试。", "need_update": False}
