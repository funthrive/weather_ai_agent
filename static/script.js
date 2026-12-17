'use strict';

const $ = id => document.getElementById(id);
const locale = document.documentElement.lang;
const copy = JSON.parse($('strings').textContent);
const t = (key, values = {}) => copy[key].replace(/\{(\w+)\}/g, (_, name) => values[name]);
const { weatherReady, aiReady } = Object.fromEntries(
    ['weatherReady', 'aiReady'].map(key => [key, document.body.dataset[key] === 'yes'])
);

// Each committed choice owns its requests and the values those requests can update.
let locationChoice = null;
let locationInputGeneration = 0;
let timer = null;

function text(id, value) {
    $(id).textContent = value;
}

function apiPath(path) {
    return path + '?lang=' + encodeURIComponent(locale);
}

function refreshControls() {
    const busy = locationChoice?.updating || locationChoice?.advising;
    $('refresh-weather-btn').disabled = !locationChoice || busy;
    $('get-advice-btn').disabled = !aiReady || !locationChoice?.weather || busy;
    $('start-scheduler-btn').disabled = !locationChoice || timer !== null;
    $('stop-scheduler-btn').disabled = timer === null;
    $('set-interval-btn').disabled = !weatherReady;
    $('show-history-btn').disabled = !locationChoice;
}

async function requestJSON(selection, path, body) {
    let response;
    let data;
    try {
        response = await fetch(apiPath(path), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
            signal: selection.controller.signal,
        });
        data = await response.json();
    } catch {
        throw new Error(t('network_error'));
    }
    if (!response.ok) {
        const code = data?.error_code;
        throw new Error(Object.hasOwn(copy, code) ? copy[code] : t('request_error'));
    }
    return data;
}

function dateTime(date, timeZone = locationChoice?.zone ?? 'UTC') {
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

function resetAdvice(selection, message) {
    selection.adviceBaseline = null;
    text('advice-status', '');
    text('advice-info', message);
    text('advice-update-type', '—');
    text('advice-update-time', '—');
}

function adviceFailed(selection, message) {
    // Keep the rendered Markdown and its generation time together, not the error.
    if (selection.adviceBaseline) text('advice-status', t('advice_previous'));
    else resetAdvice(selection, message);
}

// Never show the previous recommendation through an alert change, or through
// clear shifts in conditions while the model is unavailable or still deciding.
function adviceIsOutdated(previous, next) {
    if (JSON.stringify(previous.alerts ?? []) !== JSON.stringify(next.alerts ?? [])) return true;
    const before = previous.current;
    const now = next.current;
    // Some feeds keep an alert in the list after its validity window changes.
    const crossed = time => Number.isFinite(time) && before.dt < time && time <= now.dt;
    if (Array.isArray(next.alerts) && next.alerts.some(alert => crossed(alert?.start) || crossed(alert?.end))) return true;
    const delta = key => Number.isFinite(now[key]) && Number.isFinite(before[key])
        ? Math.abs(now[key] - before[key]) : 0;
    const wind = delta('wind_deg') % 360;
    const condition = current => current.weather?.[0]?.id ?? current.weather?.[0]?.description;
    return condition(before) !== condition(now) ||
        delta('temp') > 3 || delta('feels_like') > 3 || delta('wind_speed') > 5 ||
        Math.min(wind, 360 - wind) > 45 || delta('humidity') > 20;
}

function displayWeather(selection, data, automatic) {
    const current = data.weather.current;
    selection.zone = data.timezone;
    selection.weather = data.weather;
    selection.recordId = data.record_id;
    if (selection.adviceBaseline && adviceIsOutdated(selection.adviceBaseline, selection.weather)) {
        resetAdvice(selection, t('advice_changed'));
    }

    const info = $('weather-info');
    info.replaceChildren();
    const fields = [
        ['temperature', number(current.temp, ' °C', 1) + ' (' +
            t('feels_like', { value: number(current.feels_like, ' °C', 1) }) + ')'],
        ['humidity', number(current.humidity, '%', 1)],
        ['conditions', current.weather?.[0]?.description || '—'],
        ['wind', number(current.wind_speed, ' m/s', 1)],
        ['pressure', number(current.pressure, ' hPa', 1)],
        ['timezone', selection.zone],
    ];
    for (const [key, value] of fields) {
        const row = document.createElement('div');
        row.textContent = t(key) + ': ' + value;
        info.append(row);
    }
    if (data.record_id == null) {
        const notice = document.createElement('p');
        notice.textContent = t('weather_not_saved');
        info.append(notice);
    }
    text('alerts-info', data.alerts.length ? data.alerts.join('\n\n') : t('no_alerts'));
    text('alerts-count', data.alerts.length);
    $('alerts-card').hidden = data.alerts.length === 0;
    text('location-time', dateTime(selection.selectedAt));
    text('last-update', dateTime(new Date()));
    text('update-source', t(automatic ? 'auto_update' : 'manual_update'));
}

function clearAlerts() {
    $('alerts-card').hidden = true;
    text('alerts-count', '0');
    text('alerts-info', t('no_alerts'));
}

async function loadWeather(automatic = false) {
    const selection = locationChoice;
    if (!selection || selection.updating || selection.advising) return false;
    selection.updating = true;
    refreshControls();
    text('weather-info', t('weather_pending'));
    try {
        const data = await requestJSON(selection, '/get_weather', {
            ...selection.coords, source: automatic ? 'auto' : 'manual',
        });
        if (selection !== locationChoice) return false;
        displayWeather(selection, data, automatic);
        return true;
    } catch (error) {
        if (selection !== locationChoice) return false;
        selection.weather = null;
        selection.recordId = null;
        if (selection.adviceBaseline) text('advice-status', t('advice_previous'));
        text('weather-info', t('weather_failed', { detail: error.message }));
        text('update-source', '—');
        text('last-update', '—');
        clearAlerts();
        return false;
    } finally {
        if (selection === locationChoice) {
            selection.updating = false;
            refreshControls();
        }
    }
}

async function loadPlace(selection, source) {
    let place = '';
    try {
        const result = await requestJSON(selection, '/get_location_name', selection.coords);
        place = result.location_name;
    } catch {
        // A place name is optional. Coordinates are enough for the forecast.
    }
    if (selection !== locationChoice) return;
    text('location-city', place || '—');
    text('location-note', place ? source + ' · ' + place : t('location_city_unknown', { source }));
}

function closeLocationInput() {
    // Browser geolocation cannot be aborted. Invalidate its callbacks instead.
    ++locationInputGeneration;
    $('locate-btn').disabled = false;
    text('location-input-status', '');
    $('manual-location').hidden = true;
    $('change-location-btn').hidden = false;
    $('change-location-btn').focus({ preventScroll: true });
}

function chooseLocation(lat, lon, sourceKey) {
    const previous = locationChoice;
    const selection = {
        coords: { lat, lon },
        sourceKey,
        controller: new AbortController(),
        selectedAt: new Date(),
        zone: 'UTC',
        weather: null,
        recordId: null,
        adviceBaseline: null,
        historyRequest: 0,
        updating: false,
        advising: false,
    };
    locationChoice = selection;
    previous?.controller.abort();

    closeLocationInput();
    stopScheduler();
    const source = t(sourceKey);
    text('location-note', t('location_city_pending', { source }));
    text('current-location', t('location_coordinates', { lat: number(lat, '', 4), lon: number(lon, '', 4) }));
    text('location-city', '—');
    for (const id of ['location-time', 'last-update', 'update-source', 'last-auto-update']) text(id, '—');
    clearAlerts();
    text('get-advice-btn', t('get_advice'));
    resetAdvice(selection, t(aiReady ? 'ai_info' : 'ai_setup'));
    text('history-info', t('loading'));
    void loadWeather();
    void loadPlace(selection, source);
    if (!$('history-card').hidden) void loadHistory();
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
        if (form.reportValidity()) {
            chooseLocation(form.elements.lat.valueAsNumber, form.elements.lon.valueAsNumber, 'location_manual');
        }
    });
    locate.addEventListener('click', () => {
        const attempt = ++locationInputGeneration;
        locate.disabled = true;
        text('location-input-status', t('location_pending'));
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => {
                if (attempt === locationInputGeneration) {
                    chooseLocation(coords.latitude, coords.longitude, 'location_browser');
                }
            },
            () => {
                if (attempt !== locationInputGeneration) return;
                locate.disabled = false;
                text('location-input-status', t('location_rejected'));
            },
            { timeout: 10000 }
        );
    });
    bind('change-location-btn', () => {
        // Reopening after Cancel should not submit leftover coordinates.
        const manual = locationChoice.sourceKey === 'location_manual';
        form.elements.lat.value = manual ? locationChoice.coords.lat : '';
        form.elements.lon.value = manual ? locationChoice.coords.lon : '';
        form.hidden = false;
        $('cancel-location-btn').hidden = false;
        $('change-location-btn').hidden = true;
        form.elements.lat.focus();
    });
    bind('cancel-location-btn', closeLocationInput);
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
    const selection = locationChoice;
    if (!aiReady || !selection?.weather || selection.updating || selection.advising) return;
    selection.advising = true;
    refreshControls();
    text('get-advice-btn', t('generating_button'));
    if (!selection.adviceBaseline) text('advice-info', t('advice_pending'));
    try {
        const data = await requestJSON(selection, '/get_advice', {
            weather_data: selection.weather, last_update_weather_data: selection.adviceBaseline,
            record_id: selection.recordId, force_update: forceUpdate,
        });
        if (selection !== locationChoice) return;
        if (data.need_update === true && typeof data.advice === 'string' && data.advice.trim()) {
            showMarkdown(data.advice);
            text('advice-status', '');
            text('advice-update-type', t(forceUpdate ? 'manual_update' : 'auto_update'));
            text('advice-update-time', dateTime(new Date()));
            selection.adviceBaseline = selection.weather;
        } else if (data.discard_previous) {
            resetAdvice(selection, data.advice || t('advice_missing'));
        } else if (!forceUpdate && selection.adviceBaseline && data.need_update === false && data.advice === '') {
            // A successful "unchanged" check is not a new generation.
            text('advice-status', '');
        } else {
            adviceFailed(selection, data.advice || t('advice_missing'));
        }
    } catch (error) {
        if (selection !== locationChoice) return;
        adviceFailed(selection, t('advice_failed', { detail: error.message }));
    } finally {
        if (selection === locationChoice) {
            selection.advising = false;
            text('get-advice-btn', t('get_advice'));
            refreshControls();
        }
    }
}

async function scheduledUpdate() {
    const selection = locationChoice;
    const active = timer;
    if (active === null || !await loadWeather(true) || timer !== active || selection !== locationChoice) return;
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

function stopScheduler() {
    clearInterval(timer);
    timer = null;
    text('scheduler-note', '');
    setScheduler(false);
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
    const selection = locationChoice;
    if (!selection) return;
    const id = ++selection.historyRequest;
    const isCurrent = () => selection === locationChoice && id === selection.historyRequest;
    text('history-info', t('loading'));
    try {
        const data = await requestJSON(selection, '/get_history', {
            ...selection.coords, limit: Number($('history-limit').value),
        });
        if (!isCurrent()) return;
        $('history-info').replaceChildren();
        if (!data.history.length) text('history-info', t('no_history'));
        else data.history.forEach(addHistoryCard);
    } catch (error) {
        if (isCurrent()) text('history-info', t('history_failed', { detail: error.message }));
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
bind('stop-scheduler-btn', stopScheduler);
bind('refresh-history-btn', loadHistory);
bind('apply-history-btn', loadHistory);
bind('show-history-btn', () => {
    const panel = $('history-card');
    panel.hidden = !panel.hidden;
    $('show-history-btn').setAttribute('aria-expanded', String(!panel.hidden));
    text('show-history-btn', t(panel.hidden ? 'history_show' : 'history_hide'));
    if (!panel.hidden) void loadHistory();
});
