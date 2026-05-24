// JavaScript代码：处理前端交互和API调用

// 全局变量
let currentLocation = null;
let currentWeatherData = null;
let currentRecordId = null;
let autoUpdateTimer = null;
let autoUpdateInterval = 60; // 当前定时器间隔（秒）
let lastUpdateWeatherData = null; // 上次成功推送建议时的天气数据，自动监控的比较基准

document.addEventListener('DOMContentLoaded', function () {
    initializeButtonStates();
    getCurrentLocation();
});

function initializeButtonStates() {
    setText('last-auto-update', '最后自动更新: -');
    setDisabled('get-advice-btn', true);
    setDisabled('start-scheduler-btn', true);
    setDisabled('stop-scheduler-btn', true);
    setDisabled('show-history-btn', true);
}

function getCurrentLocation() {
    const DEFAULT_LOCATION = { lat: 23.3535, lon: 116.6820 };
    const DEFAULT_CITY = '汕头';

    function useDefault(reason) {
        setText('weather-info', reason + '，已自动使用默认位置' + DEFAULT_CITY);
        setText('current-location', '默认：' + DEFAULT_CITY);
        setText('location-city', DEFAULT_CITY);
        setText('location-time', formatDateTime(new Date()));
        currentLocation = DEFAULT_LOCATION;
        enableButtons();
        getWeatherData(currentLocation.lat, currentLocation.lon);
    }

    if (!navigator.geolocation) {
        useDefault('您的浏览器不支持地理位置功能');
        return;
    }

    navigator.geolocation.getCurrentPosition(
        function (position) {
            currentLocation = {
                lat: position.coords.latitude,
                lon: position.coords.longitude
            };
            setText('current-location', `纬度: ${currentLocation.lat.toFixed(4)}, 经度: ${currentLocation.lon.toFixed(4)}`);
            setText('location-time', formatDateTime(new Date()));
            fetch('/get_location_name', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ lat: currentLocation.lat, lon: currentLocation.lon })
            })
                .then(r => r.json())
                .then(data => setText('location-city', data.location_name || '-'));
            enableButtons();
            getWeatherData(currentLocation.lat, currentLocation.lon);
        },
        function (error) {
            const msgs = {
                [error.PERMISSION_DENIED]: '用户拒绝了位置访问权限',
                [error.POSITION_UNAVAILABLE]: '位置信息不可用',
                [error.TIMEOUT]: '获取位置超时'
            };
            useDefault('无法获取位置信息：' + (msgs[error.code] || '未知错误'));
        },
        { timeout: 10000 }
    );
}

function enableButtons() {
    setDisabled('get-advice-btn', false);
    setDisabled('start-scheduler-btn', false);
    setDisabled('stop-scheduler-btn', false);
    setDisabled('show-history-btn', false);
}

function getWeatherData(lat, lon, sourceType = '手动更新') {
    getWeatherDataWithRetry(lat, lon, 0, sourceType);
}

function getWeatherDataWithRetry(lat, lon, retryCount, sourceType = '手动更新') {
    if (retryCount === 0) {
        setText('weather-info', "正在获取天气数据...");
    }
    fetch('/get_weather', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            lat: lat,
            lon: lon
        })
    })
        .then(response => {
            if (!response.ok) {
                throw new Error(`HTTP错误! 状态码: ${response.status}`);
            }
            return response.json();
        })
        .then(data => {
            if (data.success) {
                updateWeatherDisplay(data, sourceType);
            } else {
                throw new Error(data.error || '获取天气数据失败');
            }
        })
        .catch(error => {
            if (retryCount < 4) {
                setText('weather-info', `请求失败，正在重试第${retryCount + 1}次...`);
                setTimeout(() => getWeatherDataWithRetry(lat, lon, retryCount + 1, sourceType), 2000);
            } else {
                setText('weather-info', `获取天气数据失败: ${error.message}`);
                console.error('获取天气数据失败:', error);
            }
        });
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

// 自动刷新天气和AI建议
function autoUpdateWeatherAndAdvice() {
    if (!currentLocation) return;
    getWeatherDataWithRetry(currentLocation.lat, currentLocation.lon, 0, '自动更新');
    setTimeout(() => {
        getAdviceWithRetry(currentWeatherData, lastUpdateWeatherData, currentRecordId, false, 0);
    }, 1000);
}

function getAdvice() {
    if (!currentWeatherData) {
        alert('请等待天气数据加载完成');
        return;
    }
    const button = document.getElementById('get-advice-btn');
    if (button) {
        button.disabled = true;
        button.textContent = '生成中...';
    }
    setText('advice-info', 'AI正在生成建议...');
    getAdviceWithRetry(currentWeatherData, lastUpdateWeatherData, currentRecordId, true, 0, button);
}

// lastWeatherSnapshot：调用时传入的基准数据快照，与全局 lastUpdateWeatherData 同名参数已改名，
// 避免遮蔽全局变量（shadowing bug），确保回调内能正确更新全局基准数据。
function getAdviceWithRetry(weatherData, lastWeatherSnapshot, recordId, forceUpdate, retryCount, button) {
    fetch('/get_advice', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            weather_data: weatherData,
            last_update_weather_data: lastWeatherSnapshot,
            record_id: recordId,
            force_update: forceUpdate
        })
    })
        .then(response => {
            if (!response.ok) {
                throw new Error(`HTTP错误! 状态码: ${response.status}`);
            }
            return response.json();
        })
        .then(data => {
            if (!forceUpdate) {
                setText('last-auto-update', '最后自动更新: ' + formatDateTime(new Date()));
            }
            if (data.success) {
                // 只在真正有新建议时才更新显示和基准数据
                if (data.need_update && data.advice) {
                    setHTML('advice-info', marked.parse(data.advice));
                    setText('advice-update-type', forceUpdate ? '手动更新' : '自动更新');
                    setText('advice-update-time', formatDateTime(new Date()));
                    // 更新全局基准数据，下次自动监控以此为比较基准
                    lastUpdateWeatherData = weatherData;
                }
                if (button) {
                    button.disabled = false;
                    button.textContent = '💬 给我点建议';
                }
            } else {
                throw new Error(data.error || '生成建议失败');
            }
        })
        .catch(error => {
            if (retryCount < 4) {
                setText('advice-info', `建议请求失败，正在重试第${retryCount + 1}次...`);
                setTimeout(() => getAdviceWithRetry(weatherData, lastWeatherSnapshot, recordId, forceUpdate, retryCount + 1, button), 2000);
            } else {
                setText('advice-info', `获取建议失败: ${error.message}`);
                if (button) {
                    button.disabled = false;
                    button.textContent = '💬 给我点建议';
                }
                console.error('获取AI建议失败:', error);
            }
        });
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
    setDisabled('start-scheduler-btn', true);
    setDisabled('stop-scheduler-btn', false);
}

function stopScheduler() {
    if (autoUpdateTimer) {
        clearInterval(autoUpdateTimer);
        autoUpdateTimer = null;
    }
    alert('定时天气更新已停止');
    setText('scheduler-status', '未启动');
    document.getElementById('scheduler-status').className = 'status-off';
    setDisabled('start-scheduler-btn', false);
    setDisabled('stop-scheduler-btn', true);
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