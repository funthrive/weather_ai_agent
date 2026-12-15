// JavaScript代码：处理前端交互和API调用

// 全局变量
let currentLocation = null;
let currentWeatherData = null;
let currentRecordId = null;
let autoUpdateTimer = null;
let autoUpdateInterval = 60; // 当前定时器间隔（秒）
let lastUpdateWeatherData = null; // 上次成功推送建议时的天气数据，自动监控的比较基准

const weatherReady = document.body.dataset.weatherReady === 'yes';
const aiReady = document.body.dataset.aiReady === 'yes';
let weatherPending = false;
let advicePending = false;

document.addEventListener('DOMContentLoaded', function () {
    updateControls();
    if (weatherReady) setupLocationChoice();
});

function updateControls() {
    const busy = weatherPending || advicePending;
    const canRefresh = weatherReady && currentLocation !== null;
    setDisabled('refresh-weather-btn', !canRefresh || busy);
    setDisabled('get-advice-btn', !aiReady || !currentWeatherData || busy);
    setDisabled('start-scheduler-btn', !canRefresh || autoUpdateTimer !== null);
    setDisabled('stop-scheduler-btn', autoUpdateTimer === null);
    setDisabled('show-history-btn', !canRefresh);
    setDisabled('set-interval-btn', !weatherReady);
}

function setupLocationChoice() {
    const form = document.getElementById('manual-location');
    const locate = document.getElementById('locate-btn');
    form.hidden = false;
    locate.hidden = !navigator.geolocation;

    form.addEventListener('submit', (event) => {
        event.preventDefault();
        if (locate.disabled || !form.reportValidity()) return;
        form.hidden = true;
        setLocation(form.elements.lat.valueAsNumber, form.elements.lon.valueAsNumber, '手动位置');
    });
    locate.addEventListener('click', () => {
        for (const control of form.elements) control.disabled = true;
        setText('location-note', '正在获取位置…');
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => {
                form.hidden = true;
                setLocation(coords.latitude, coords.longitude, '浏览器定位');
            },
            () => {
                for (const control of form.elements) control.disabled = false;
                setText('location-note', '未取得位置，尚未查询天气。你可以直接输入经纬度。');
            },
            { timeout: 10000 }
        );
    });
}

function setLocation(lat, lon, source) {
    currentLocation = { lat, lon };
    setText('location-note', source + ' · 正在确认城市…');
    setText('current-location', `纬度: ${lat.toFixed(4)}, 经度: ${lon.toFixed(4)}`);
    setText('location-time', formatDateTime(new Date()));
    fetch('/get_location_name', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(currentLocation)
    })
        .then(r => r.json())
        .then(data => data.location_name)
        .catch(() => '')
        .then(city => {
            setText('location-city', city || '-');
            setText('location-note', city ? source + ' · ' + city : source + ' · 按所选坐标查询');
        });
    getWeatherData(lat, lon);
}

async function postJSON(url, body) {
    const response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok || !data.success) {
        throw new Error(data.error || '请求未完成，请稍后重试。');
    }
    return data;
}

async function getWeatherData(lat, lon, sourceType = '手动更新') {
    if (!weatherReady || weatherPending || advicePending) return false;
    weatherPending = true;
    updateControls();
    setText('weather-info', '正在获取天气数据…');
    try {
        const data = await postJSON('/get_weather', { lat, lon });
        updateWeatherDisplay(data, sourceType);
        return true;
    } catch (error) {
        currentWeatherData = null;
        currentRecordId = null;
        setText('weather-info', '天气加载失败：' + error.message);
        setText('update-source', '-');
        setText('last-update', '-');
        document.getElementById('alerts-card').style.display = 'none';
        return false;
    } finally {
        weatherPending = false;
        updateControls();
    }
}

// 更新天气显示
function updateWeatherDisplay(data, sourceType = '手动更新') {
    currentWeatherData = data.weather;
    currentRecordId = data.record_id;

    // 获取当前天气数据
    const weather = data.weather.current;
    const timezone = data.weather.timezone;

    // 个性化标签栏图标为当前天气图标
    if (weather.weather && weather.weather[0] && weather.weather[0].icon) {
        const iconId = weather.weather[0].icon;
        const iconUrl = `https://openweathermap.org/img/wn/${iconId}.png`;
        const favicon = document.getElementById('favicon');
        if (favicon) {
            favicon.type = 'image/png';
            favicon.href = iconUrl;
        }
    }

    setHTML('weather-info', `
        <div>🌡️ 温度: ${Number(weather.temp).toFixed(1)}°C (体感 ${Number(weather.feels_like).toFixed(1)}°C)</div>
        <div>💧 湿度: ${weather.humidity}%</div>
        <div>🌤️ 天气: ${weather.weather[0].description}</div>
        <div>🌬️ 风速: ${weather.wind_speed} m/s</div>
        <div>📊 气压: ${weather.pressure} hPa</div>
        <div>📍 时区: ${timezone}</div>
    `);
    setText('last-update', formatDateTime(new Date()));
    setText('update-source', sourceType);

    // 预警信息模块动画显示/隐藏
    const alertsCard = document.getElementById('alerts-card');
    const hasAlerts = data.alerts && data.alerts.length > 0;

    if (alertsCard) {
        if (hasAlerts) {
            setText('alerts-info', data.alerts.join('\n\n'));
            setText('alerts-count', data.alerts.length);

            // 显示并动画
            alertsCard.style.display = 'block';
            alertsCard.classList.add('alert-fade-in');
            setTimeout(() => {
                alertsCard.classList.remove('alert-fade-in');
            }, 800);
        } else {
            // 动画隐藏
            alertsCard.classList.add('alert-fade-out');
            setTimeout(() => {
                alertsCard.classList.remove('alert-fade-out');
                alertsCard.style.display = 'none';
            }, 800);
        }
    }

}

// 不在天气请求完成前生成建议，也不在用户停止定时器后追加请求。
async function autoUpdateWeatherAndAdvice() {
    const timer = autoUpdateTimer;
    if (!timer || !currentLocation) return;
    const loaded = await getWeatherData(currentLocation.lat, currentLocation.lon, '自动更新');
    if (!loaded || timer !== autoUpdateTimer) return;
    setText('last-auto-update', '最后自动更新: ' + formatDateTime(new Date()));
    if (aiReady) await getAdvice(false);
}

async function getAdvice(forceUpdate = true) {
    if (!aiReady || !currentWeatherData || weatherPending || advicePending) return;
    advicePending = true;
    updateControls();
    const weatherData = currentWeatherData;
    const button = document.getElementById('get-advice-btn');
    button.textContent = '生成中…';
    if (forceUpdate) setText('advice-info', 'AI 正在生成建议…');
    try {
        // 计费请求失败后由用户决定何时重试，不自动重复生成。
        const data = await postJSON('/get_advice', {
            weather_data: weatherData,
            last_update_weather_data: lastUpdateWeatherData,
            record_id: currentRecordId,
            force_update: forceUpdate
        });
        if (data.need_update && data.advice) {
            setHTML('advice-info', marked.parse(data.advice));
            setText('advice-update-type', forceUpdate ? '手动更新' : '自动更新');
            setText('advice-update-time', formatDateTime(new Date()));
            lastUpdateWeatherData = weatherData;
        } else if (data.advice || forceUpdate) {
            setText('advice-info', data.advice || '未生成建议，请稍后重试。');
            setText('advice-update-type', '-');
            setText('advice-update-time', '-');
        }
    } catch (error) {
        setText('advice-info', '建议加载失败：' + error.message);
        setText('advice-update-type', '-');
        setText('advice-update-time', '-');
    } finally {
        advicePending = false;
        button.textContent = '💬 给我点建议';
        updateControls();
    }
}

function startScheduler() {
    if (!currentLocation) {
        alert('请等待位置信息获取完成');
        return;
    }
    const interval = parseInt(document.getElementById('update-interval').value);
    if (isNaN(interval) || interval < 30 || interval > 3600) {
        alert('请输入有效的更新间隔（30-3600秒）');
        return;
    }
    if (autoUpdateTimer) clearInterval(autoUpdateTimer);
    autoUpdateInterval = interval;
    autoUpdateTimer = setInterval(autoUpdateWeatherAndAdvice, interval * 1000);
    alert(`定时天气更新已启动，间隔: ${interval}秒`);
    setText('scheduler-status', '运行中');
    document.getElementById('scheduler-status').className = 'status-on';
    updateControls();
}

function stopScheduler() {
    if (autoUpdateTimer) {
        clearInterval(autoUpdateTimer);
        autoUpdateTimer = null;
    }
    alert('定时天气更新已停止');
    setText('scheduler-status', '未启动');
    document.getElementById('scheduler-status').className = 'status-off';
    updateControls();
}

// 更新自动更新间隔（若定时器正在运行则立即重启）
function setUpdateInterval() {
    const interval = parseInt(document.getElementById('update-interval').value);
    if (isNaN(interval) || interval < 30 || interval > 3600) {
        alert('请输入有效的更新间隔（30-3600秒）');
        return;
    }
    autoUpdateInterval = interval;
    if (autoUpdateTimer) {
        clearInterval(autoUpdateTimer);
        autoUpdateTimer = setInterval(autoUpdateWeatherAndAdvice, interval * 1000);
        alert(`更新间隔已更新为 ${interval} 秒（定时器已重启）`);
    } else {
        alert(`更新间隔已设置为 ${interval} 秒`);
    }
}

function refreshWeather() {
    if (!currentLocation) {
        alert('请等待位置信息获取完成');
        return;
    }
    getWeatherData(currentLocation.lat, currentLocation.lon, '手动更新');
}

function toggleHistory() {
    const historyCard = document.getElementById('history-card');
    const showHistoryBtn = document.getElementById('show-history-btn');

    if (historyCard && showHistoryBtn) {
        if (historyCard.style.display === 'none') {
            historyCard.style.display = 'block';
            showHistoryBtn.textContent = '📜 隐藏历史记录';
            loadHistory();
        } else {
            historyCard.style.display = 'none';
            showHistoryBtn.textContent = '📜 查看历史记录';
        }
    }
}

function loadHistory() {
    if (!currentLocation) {
        alert('请等待位置信息获取完成');
        return;
    }
    const limit = document.getElementById('history-limit').value;
    setText('history-info', '加载中...');

    fetch('/get_history', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            lat: currentLocation.lat,
            lon: currentLocation.lon,
            limit: parseInt(limit)
        })
    })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                displayHistory(data.history);
            } else {
                throw new Error(data.error || '加载历史记录失败');
            }
        })
        .catch(error => {
            console.error('加载历史记录失败:', error);
            setText('history-info', `加载失败: ${error.message}`);
        });
}

function displayHistory(history) {
    const historyInfo = document.getElementById('history-info');
    if (!historyInfo) return;
    if (!history || history.length === 0) {
        historyInfo.innerHTML = '<div class="history-item">暂无历史记录</div>';
        return;
    }
    let html = '';
    history.forEach(record => {
        html += `
        <div class="history-item">
            <div class="history-time">📅 ${formatDateTimeWithTimezone(record.timestamp, record.timezone)}</div>
            <div class="history-content">${record.formatted}</div>
        </div>
        `;
    });
    historyInfo.innerHTML = html;
}

// 时间格式化
function formatDateTime(date) {
    const d = date instanceof Date ? date : new Date(date);
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    const hh = String(d.getHours()).padStart(2, '0');
    const min = String(d.getMinutes()).padStart(2, '0');
    const ss = String(d.getSeconds()).padStart(2, '0');
    return `${yyyy}/${mm}/${dd} ${hh}:${min}:${ss}`;
}

// 按时区格式化时间（用于历史记录）
function formatDateTimeWithTimezone(date, timezone) {
    const d = date instanceof Date ? date : new Date(date);
    try {
        return new Intl.DateTimeFormat('zh-CN', {
            year: 'numeric', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', second: '2-digit',
            timeZone: timezone || 'Asia/Shanghai'
        }).format(d);
    } catch (e) {
        return formatDateTime(d); // 回退
    }
}

function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}

function setHTML(id, html) {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
}

function setDisabled(id, disabled) {
    const el = document.getElementById(id);
    if (el) el.disabled = disabled;
}