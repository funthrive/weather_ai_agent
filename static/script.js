'use strict';

const $ = id => document.getElementById(id);
const locale = document.documentElement.lang;
const copy = JSON.parse($('strings').textContent);
const t = (key, values = {}) => copy[key].replace(/\{(\w+)\}/g, (_, name) => values[name]);
const { weatherReady, aiReady } = Object.fromEntries(
    ['weatherReady', 'aiReady'].map(key => [key, document.body.dataset[key] === 'yes'])
);

let locationChoice = null;
let locationSelectedAt = null;
let weather = null;
let zone = 'UTC';
let recordId = null;
let updating = false;
let advising = false;
let historyRequest = 0;
let adviceBaseline = null;
let timer = null;

function text(id, value) {
    $(id).textContent = value;
}

function apiPath(path) {
    return path + '?lang=' + encodeURIComponent(locale);
}

function refreshControls() {
    const busy = updating || advising;
    $('refresh-weather-btn').disabled = !locationChoice || busy;
    $('get-advice-btn').disabled = !aiReady || !weather || busy;
    $('start-scheduler-btn').disabled = !locationChoice || timer !== null;
    $('stop-scheduler-btn').disabled = timer === null;
    $('set-interval-btn').disabled = !weatherReady;
    $('show-history-btn').disabled = !locationChoice;
}

async function requestJSON(path, body) {
    let response;
    let data;
    try {
        response = await fetch(apiPath(path), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        data = await response.json();
    } catch {
        throw new Error(t('network_error'));
    }
    if (!response.ok) {
        throw new Error(copy[data.error_code] || t('request_error'));
    }
    return data;
}

function dateTime(date, timeZone = zone) {
    const options = { timeZone, year: 'numeric', month: 'short', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', timeZoneName: 'short' };
    if (!Number.isFinite(date.valueOf())) return '—';
    try {
        return new Intl.DateTimeFormat(locale, options).format(date);
    } catch {
        return new Intl.DateTimeFormat(locale, { ...options, timeZone: 'UTC' }).format(date);
    }
}

function number(value, unit, digits) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    return new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(value) + unit;
}

function displayWeather(data, automatic) {
    const current = data.weather.current;
    zone = data.timezone;
    weather = data.weather;
    recordId = data.record_id;

    const info = $('weather-info');
    info.replaceChildren();
    const fields = [
        ['temperature', number(current.temp, ' °C', 1) + ' (' +
            t('feels_like', { value: number(current.feels_like, ' °C', 1) }) + ')'],
        ['humidity', number(current.humidity, '%', 1)],
        ['conditions', current.weather?.[0]?.description || '—'],
        ['wind', number(current.wind_speed, ' m/s', 1)],
        ['pressure', number(current.pressure, ' hPa', 1)],
        ['timezone', zone],
    ];
    for (const [key, value] of fields) {
        const row = document.createElement('div');
        row.textContent = t(key) + ': ' + value;
        info.append(row);
    }
    text('alerts-info', data.alerts.length ? data.alerts.join('\n\n') : t('no_alerts'));
    text('alerts-count', data.alerts.length);
    $('alerts-card').hidden = data.alerts.length === 0;
    text('location-time', dateTime(locationSelectedAt));
    text('last-update', dateTime(new Date()));
    text('update-source', t(automatic ? 'auto_update' : 'manual_update'));
}

async function loadWeather(automatic = false) {
    if (!locationChoice || updating || advising) return false;
    updating = true;
    refreshControls();
    text('weather-info', t('weather_pending'));
    try {
        displayWeather(await requestJSON('/get_weather', { ...locationChoice, source: automatic ? 'auto' : 'manual' }), automatic);
        return true;
    } catch (error) {
        weather = null;
        recordId = null;
        text('weather-info', t('weather_failed', { detail: error.message }));
        text('update-source', '—');
        text('last-update', '—');
        $('alerts-card').hidden = true;
        return false;
    } finally {
        updating = false;
        refreshControls();
    }
}

function chooseLocation(lat, lon, sourceKey) {
    locationChoice = { lat, lon };
    locationSelectedAt = new Date();
    $('manual-location').hidden = true;
    const source = t(sourceKey);
    text('location-note', t('location_city_pending', { source }));
    text('current-location', t('location_coordinates', { lat: number(lat, '', 4), lon: number(lon, '', 4) }));
    text('location-time', '—');
    requestJSON('/get_location_name', locationChoice)
        .then(data => data.location_name)
        .catch(() => '')
        .then(city => {
            text('location-city', city || '—');
            text('location-note', city ? source + ' · ' + city : t('location_city_unknown', { source }));
        });
    void loadWeather();
}

function bindLocationChoice() {
    const form = $('manual-location');
    const locate = $('locate-btn');
    form.hidden = false;
    const browserLocation = Boolean(navigator.geolocation && window.isSecureContext);
    locate.hidden = !browserLocation;
    $('manual-choice').hidden = !browserLocation;
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (!locate.disabled && form.reportValidity()) {
            chooseLocation(form.elements.lat.valueAsNumber, form.elements.lon.valueAsNumber, 'location_manual');
        }
    });
    locate.addEventListener('click', () => {
        for (const control of form.elements) control.disabled = true;
        text('location-note', t('location_pending'));
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => chooseLocation(coords.latitude, coords.longitude, 'location_browser'),
            () => {
                for (const control of form.elements) control.disabled = false;
                text('location-note', t('location_rejected'));
            },
            { timeout: 10000 }
        );
    });
}

// Rebuild only the Markdown formatting we support. No generated attributes or external media.
const formatting = new Set(['p', 'strong', 'b', 'em', 'i', 'del', 'code', 'pre', 'blockquote',
    'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'br', 'hr', 'table', 'thead',
    'tbody', 'tr', 'th', 'td']);
function showMarkdown(value) {
    if (!window.marked) return text('advice-info', value);
    const raw = document.createElement('template');
    raw.innerHTML = window.marked.parse(value);
    const out = document.createDocumentFragment();
    function append(nodes, parent) {
        for (const node of nodes) {
            if (node.nodeType === Node.TEXT_NODE) {
                parent.append(document.createTextNode(node.textContent));
            } else if (node.nodeType === Node.ELEMENT_NODE) {
                if (formatting.has(node.localName)) {
                    const clean = document.createElement(node.localName);
                    append(node.childNodes, clean);
                    parent.append(clean);
                } else if (node.localName === 'a' || node.localName === 'span' || node.localName === 'div') {
                    append(node.childNodes, parent);
                }
            }
        }
    }
    append(raw.content.childNodes, out);
    $('advice-info').replaceChildren(out);
}

async function loadAdvice(forceUpdate = true) {
    if (!aiReady || !weather || updating || advising) return;
    advising = true;
    refreshControls();
    text('get-advice-btn', t('generating_button'));
    if (forceUpdate) text('advice-info', t('advice_pending'));
    try {
        const data = await requestJSON('/get_advice', {
            weather_data: weather, last_update_weather_data: adviceBaseline,
            record_id: recordId, force_update: forceUpdate,
        });
        if (data.need_update && data.advice) {
            showMarkdown(data.advice);
            text('advice-update-type', t(forceUpdate ? 'manual_update' : 'auto_update'));
            text('advice-update-time', dateTime(new Date()));
            adviceBaseline = weather;
        } else if (data.advice || forceUpdate) {
            text('advice-info', data.advice || t('advice_missing'));
            text('advice-update-type', '—');
            text('advice-update-time', '—');
        }
    } catch (error) {
        text('advice-info', t('advice_failed', { detail: error.message }));
        text('advice-update-type', '—');
        text('advice-update-time', '—');
    } finally {
        advising = false;
        text('get-advice-btn', t('get_advice'));
        refreshControls();
    }
}

async function scheduledUpdate() {
    const active = timer;
    if (active === null || !await loadWeather(true) || timer !== active) return;
    text('last-auto-update', dateTime(new Date()));
    if (aiReady) await loadAdvice(false);
}

function readInterval() {
    const seconds = $('update-interval').valueAsNumber;
    if (Number.isInteger(seconds) && seconds >= 30 && seconds <= 3600) return seconds;
    text('scheduler-note', t('interval_error'));
    return null;
}

function setScheduler(active) {
    const status = $('scheduler-status');
    status.className = active ? 'status-on' : 'status-off';
    status.textContent = t(active ? 'auto_on' : 'auto_off');
    refreshControls();
}

function changeInterval(start) {
    const seconds = readInterval();
    if (seconds === null) return;
    if (start || timer !== null) {
        clearInterval(timer);
        timer = setInterval(scheduledUpdate, seconds * 1000);
        setScheduler(true);
    }
    text('scheduler-note', t('interval_set', { seconds }));
}

function addHistoryCard(record) {
    const card = document.createElement('article');
    card.className = 'history-item';
    const time = document.createElement('p');
    time.className = 'history-time';
    time.textContent = dateTime(new Date(record.observed_at), record.timezone);
    const content = document.createElement('p');
    content.className = 'history-content';
    content.textContent = record.formatted;
    card.append(time, content);
    $('history-info').append(card);
}

async function loadHistory() {
    if (!locationChoice) return;
    const id = ++historyRequest;
    text('history-info', t('loading'));
    try {
        const data = await requestJSON('/get_history', { ...locationChoice, limit: Number($('history-limit').value) });
        if (id !== historyRequest) return;
        $('history-info').replaceChildren();
        if (!data.history.length) text('history-info', t('no_history'));
        else data.history.forEach(addHistoryCard);
    } catch (error) {
        if (id === historyRequest) text('history-info', t('history_failed', { detail: error.message }));
    }
}

function bind(id, action) {
    $(id).addEventListener('click', action);
}

refreshControls();
if (weatherReady) bindLocationChoice();
bind('refresh-weather-btn', () => void loadWeather());
bind('get-advice-btn', () => void loadAdvice());
bind('start-scheduler-btn', () => changeInterval(true));
bind('set-interval-btn', () => changeInterval(false));
bind('stop-scheduler-btn', () => {
    clearInterval(timer);
    timer = null;
    text('scheduler-note', '');
    setScheduler(false);
});
bind('refresh-history-btn', loadHistory);
bind('apply-history-btn', loadHistory);
bind('show-history-btn', () => {
    const panel = $('history-card');
    panel.hidden = !panel.hidden;
    $('show-history-btn').setAttribute('aria-expanded', String(!panel.hidden));
    text('show-history-btn', t(panel.hidden ? 'history_show' : 'history_hide'));
    if (!panel.hidden) void loadHistory();
});
