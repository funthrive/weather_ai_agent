"""Optional live-browser regression against local, deterministically delayed fixtures.

Run from the repository root with Playwright and a browser installed:
    python tests/browser_location_race.py --channel msedge
With no channel, use Playwright's installed Chromium. No upstream requests.
"""
from argparse import ArgumentParser
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock, Thread
from unittest.mock import patch
from urllib.parse import urlsplit
import json
import logging
import os
import sys
import tempfile
import time

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
STRINGS = json.loads((ROOT / "locales.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT))

# Observe actual browser requests. Make abort ineffective in some cases so both HTTP
# responses and their body parsing really finish, out of order, in the browser.
INSTRUMENT = """({ ignoreAbort }) => {
    window.fixture = { adviceIds: [], requested: [], aborted: [], completed: [], geolocation: null };
    navigator.geolocation.getCurrentPosition = (success, fail) => {
        window.fixture.geolocation = { success, fail };
    };
    const realFetch = window.fetch.bind(window);
    window.fetch = (value, options) => {
        const path = new URL(value, location.href).pathname;
        const body = JSON.parse(options.body);
        if (path === '/get_advice') window.fixture.adviceIds.push(body.record_id);
        const locationTag = (body.lat ?? (body.record_id === 101 ? 0 : 1)) === 0 ? 'A' : 'B';
        const key = path + ':' + locationTag;
        window.fixture.requested.push(key);
        options.signal?.addEventListener('abort', () => window.fixture.aborted.push(key), { once: true });
        const { signal, ...withoutSignal } = options;
        return realFetch(value, ignoreAbort ? withoutSignal : options).then(response => {
            const realJSON = response.json.bind(response);
            response.json = async () => {
                const data = await realJSON();
                window.fixture.completed.push(key);
                return data;
            };
            return response;
        });
    };
}"""


@dataclass
class Reply:
    hold: bool
    failure: bool
    started: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    details: dict = field(default_factory=dict)


class Fixtures:
    def __init__(self):
        self.lock = Lock()
        self.expected = defaultdict(deque)
        self.replies = []
        self.unsaved = False
        self.record_id = None
        self.saved_advice = []
        self.conditions = {}
        self.unexpected = []

    def queue(self, kind, city, hold=False, failure=False):
        reply = Reply(hold, failure)
        self.expected[(kind, city)].append(reply)
        self.replies.append(reply)
        return reply

    def take(self, kind, lat, **details):
        city = "A" if lat == 0 else "B"
        with self.lock:
            pending = self.expected[(kind, city)]
            if not pending:
                self.unexpected.append((kind, city))
                raise AssertionError("Unexpected request")
            reply = pending.popleft()
        reply.details.update(details)
        reply.started.set()
        if reply.hold and not reply.release.wait(15):
            raise AssertionError("Fixture release was not signalled")
        return reply.failure, city

    def verify(self):
        assert not self.unexpected, self.unexpected
        assert not any(self.expected.values()), "Missing expected request"

    def forecast(self, lat, lon, locale):
        fail, city = self.take("weather", lat, locale=locale)
        return None if fail else {
            "lat": lat,
            "current": {"temp": 20 + lat, "weather": [{"description": f"Fixture {city} weather"}]},
            "timezone": "UTC",
            "alerts": [{"event": f"Fixture {city} alert"}],
            **self.conditions,
        }

    def place(self, _url, *, params, timeout):
        fail, city = self.take("place", params["lat"])

        class Response:
            status_code = 503 if fail else 200

            def json(self):
                return [{"name": f"Fixture {city} place"}]

        return Response()

    def advice(self, weather, baseline, force, locale):
        fail, city = self.take("advice", weather["lat"], weather=weather, baseline=baseline, force=force, locale=locale)
        if fail:
            raise RuntimeError("Controlled advice failure")
        return {"need_update": True, "advice": f"**Fixture {city} advice**"}

    def save_weather(self, lat, *args, **kw):
        return None if self.unsaved else self.record_id or 101 + lat

    def save_advice(self, record_id, advice, update_type):
        self.saved_advice.append((record_id, advice, update_type))

    def history(self, lat, lon, limit):
        fail, city = self.take("history", lat)
        if fail:
            raise RuntimeError("Controlled history failure")
        return [{
            "id": 101 + lat, "timestamp": "2026-01-01 00:00:00",
            "observed_at": "2026-01-01T00:00:00+00:00", "timezone": "UTC",
            "weather_data": {"current": {"weather": [{"description": f"Fixture {city} history"}]}},
            "alerts": [], "source": "manual",
        }]


def wait_started(page, *replies):
    deadline = time.monotonic() + 5
    while not all(reply.started.is_set() for reply in replies):
        assert time.monotonic() < deadline, "Browser did not send an expected request"
        page.wait_for_timeout(20)  # pump Playwright while Python's server handles the request


def choose(page, city):
    button = page.locator("#change-location-btn")
    if button.is_visible():
        button.click()
    page.locator("input[name=lat]").fill(str(int(city == "B")))
    page.locator("input[name=lon]").fill("0")
    page.locator("#manual-location button[type=submit]").click()


def completed(page, *keys):
    page.wait_for_function("keys => keys.every(key => window.fixture.completed.includes(key))", arg=keys)


def not_a(page):
    for pane in ("weather-info", "location-city", "location-note", "alerts-info", "advice-info", "history-info"):
        assert "Fixture A" not in page.locator("#" + pane).text_content(), pane


def pending_weather_and_place(page, f, locale, old_failure=False):
    a_weather = f.queue("weather", "A", hold=True, failure=old_failure)
    a_place = f.queue("place", "A", hold=True, failure=old_failure)
    choose(page, "A")
    wait_started(page, a_weather, a_place)

    b_weather = f.queue("weather", "B", hold=True)
    b_place = f.queue("place", "B")
    choose(page, "B")
    wait_started(page, b_weather, b_place)
    expect(page.locator("#location-city")).to_have_text("Fixture B place")
    expect(page.locator("#weather-info")).to_have_text(STRINGS[locale]["weather_pending"])
    expect(page.locator("#refresh-weather-btn")).to_be_disabled()
    expect(page.locator("#alerts-card")).to_be_hidden()

    # The transport ignored abort. Ignore the obsolete response *and* its cleanup.
    a_weather.release.set()
    a_place.release.set()
    completed(page, "/get_weather:A", "/get_location_name:A")
    assert sorted(page.evaluate("window.fixture.aborted")) == ["/get_location_name:A", "/get_weather:A"]
    not_a(page)
    expect(page.locator("#location-city")).to_have_text("Fixture B place")
    expect(page.locator("#weather-info")).to_have_text(STRINGS[locale]["weather_pending"])
    expect(page.locator("#refresh-weather-btn")).to_be_disabled()
    expect(page.locator("#last-update")).to_have_text("—")

    b_weather.release.set()
    expect(page.locator("#weather-info")).to_contain_text("Fixture B weather")
    expect(page.locator("#alerts-info")).to_contain_text("Fixture B alert")


def obsolete_failures(page, f, locale):
    pending_weather_and_place(page, f, locale, old_failure=True)


def pending_history_and_advice(page, f, locale):
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    expect(page.locator("#location-city")).to_have_text("Fixture A place")
    f.queue("advice", "A")
    page.locator("#get-advice-btn").click()
    expect(page.locator("#advice-info")).to_contain_text("Fixture A advice")
    f.queue("history", "A")
    page.locator("#show-history-btn").click()
    expect(page.locator("#history-info")).to_contain_text("Fixture A history")

    old_history = f.queue("history", "A", hold=True)
    old_advice = f.queue("advice", "A", hold=True)
    page.locator("#refresh-history-btn").click()
    page.locator("#get-advice-btn").click()
    wait_started(page, old_history, old_advice)
    assert old_advice.details["baseline"] is not None
    # A second model request cannot race the pending one.
    page.evaluate("loadAdvice()")
    expect(page.locator("#advice-info")).to_contain_text("Fixture A advice")

    # Cancel editing and try again. Also try a non-cancelable geolocation callback;
    # it must not win over the manual choice below.
    page.locator("#change-location-btn").click()
    page.locator("input[name=lat]").fill("45")
    page.locator("#cancel-location-btn").click()
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    page.locator("#change-location-btn").click()
    expect(page.locator("input[name=lat]")).to_have_value("0")
    page.locator("#locate-btn").click()

    fail_weather = f.queue("weather", "B", hold=True, failure=True)
    fail_place = f.queue("place", "B", failure=True)
    fail_history = f.queue("history", "B", failure=True)
    choose(page, "B")
    wait_started(page, fail_weather, fail_place, fail_history)
    not_a(page)

    # Deliver the obsolete location callback with A's coordinates.
    page.evaluate("window.fixture.geolocation.success({ coords: { latitude: 0, longitude: 0 } })")
    expect(page.locator("#location-city")).to_have_text("—")
    expect(page.locator("#location-note")).to_contain_text(
        STRINGS[locale]["location_city_unknown"].split(" · ")[-1]
    )
    expect(page.locator("#history-info")).to_contain_text(STRINGS[locale]["history_data_error"])
    fail_weather.release.set()
    expect(page.locator("#weather-info")).to_contain_text(STRINGS[locale]["weather_provider_error"])
    expect(page.locator("#alerts-card")).to_be_hidden()
    expect(page.locator("#get-advice-btn")).to_be_disabled()

    old_history.release.set()
    old_advice.release.set()
    page.wait_for_function("""() =>
        window.fixture.completed.filter(k => k === '/get_history:A').length === 2 &&
        window.fixture.completed.filter(k => k === '/get_advice:A').length === 2""")
    not_a(page)
    expect(page.locator("#history-info")).to_contain_text(STRINGS[locale]["history_data_error"])
    expect(page.locator("#get-advice-btn")).to_be_disabled()
    expect(page.locator("#get-advice-btn")).to_have_text(STRINGS[locale]["get_advice"])

    f.queue("weather", "B")
    page.locator("#refresh-weather-btn").click()
    expect(page.locator("#weather-info")).to_contain_text("Fixture B weather")
    f.queue("history", "B")
    page.locator("#refresh-history-btn").click()
    expect(page.locator("#history-info")).to_contain_text("Fixture B history")
    new_advice = f.queue("advice", "B", hold=True)
    page.locator("#get-advice-btn").click()
    wait_started(page, new_advice)
    assert new_advice.details["baseline"] is None and new_advice.details["locale"] == locale
    new_advice.release.set()
    expect(page.locator("#advice-info")).to_contain_text("Fixture B advice")
    assert page.evaluate("window.fixture.adviceIds") == [101, 101, 102]


def unsaved_weather(page, f, locale):
    f.unsaved = True
    f.queue("weather", "B")
    f.queue("place", "B")
    choose(page, "B")
    expect(page.locator("#weather-info")).to_contain_text("Fixture B weather")
    expect(page.locator("#weather-info")).to_contain_text(STRINGS[locale]["weather_not_saved"])
    f.unsaved = False
    f.queue("weather", "B")
    page.locator("#refresh-weather-btn").click()
    expect(page.locator("#weather-info")).to_contain_text("Fixture B weather")
    expect(page.locator("#weather-info")).not_to_contain_text(STRINGS[locale]["weather_not_saved"])


def scheduled_switch(page, f, locale):
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    page.locator("#start-scheduler-btn").click()
    still_working = f.queue("weather", "A", hold=True)
    page.evaluate("window.routine = scheduledUpdate(); void 0")
    wait_started(page, still_working)
    f.queue("weather", "B")
    f.queue("place", "B")
    choose(page, "B")
    expect(page.locator("#weather-info")).to_contain_text("Fixture B weather")
    expect(page.locator("#scheduler-status")).to_have_text(STRINGS[locale]["auto_off"])
    still_working.release.set()
    page.evaluate("window.routine")
    # The scheduler must not request follow-up advice at either location.
    assert "/get_weather:A" in page.evaluate("window.fixture.aborted")
    not_a(page)


def advice_recovery(page, f, locale):
    # Exercise the real advisor, stubbing only its upstream model responses.
    from core.ai_advisor import get_ai_advice

    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    advice = page.locator("#advice-info")
    status = page.locator("#advice-status")
    when = page.locator("#advice-update-time")
    source = page.locator("#advice-update-type")
    button = page.locator("#get-advice-btn")
    previous = STRINGS[locale]["advice_previous"]
    unchanged = json.dumps({"need_update": False, "reasons": ""})
    changed = json.dumps({"need_update": True, "reasons": "New conditions"})

    def tick():
        f.queue("weather", "A")
        page.evaluate("scheduledUpdate()")

    with patch("app.get_ai_advice", get_ai_advice), patch("core.ai_advisor._call_api") as model:
        model.side_effect = ["**First advice**", None, unchanged]
        button.click()
        expect(advice.locator("strong")).to_have_text("First advice")
        original_time = when.inner_text()
        assert original_time != "—"
        page.clock.set_fixed_time(1893456000)
        page.locator("#start-scheduler-btn").click()
        tick()
        expect(status).to_have_text(previous)
        expect(advice.locator("strong")).to_have_text("First advice")
        expect(when).to_have_text(original_time)
        expect(page.locator("#alerts-info")).to_contain_text("Fixture A alert")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        tick()
        expect(status).to_be_empty()
        expect(when).to_have_text(original_time)
        expect(source).to_have_text(STRINGS[locale]["manual_update"])
        expect(advice.locator("strong")).to_have_text("First advice")
        assert model.call_count == 3  # no extra generation to recover

        # A weather outage should not make another model call or erase the advice.
        f.queue("weather", "A", failure=True)
        page.evaluate("scheduledUpdate()")
        expect(status).to_have_text(previous)
        expect(when).to_have_text(original_time)
        expect(button).to_be_disabled()
        assert model.call_count == 3
        model.side_effect = [unchanged]
        tick()
        expect(status).to_be_empty()
        expect(when).to_have_text(original_time)
        expect(advice.locator("strong")).to_have_text("First advice")

        # An HTTP error and a manual retry must not clobber the last good value.
        model.side_effect = [RuntimeError("fixture"), None, "Manual retry", changed, "Updated"]
        tick()
        expect(status).to_have_text(previous)
        button.click()
        expect(button).to_be_enabled()
        expect(status).to_have_text(previous)
        expect(advice).to_have_text("First advice")
        expect(when).to_have_text(original_time)
        button.click()
        expect(advice).to_have_text("Manual retry")
        expect(when).not_to_have_text(original_time)
        expect(status).to_be_empty()
        tick()
        expect(advice).to_have_text("Updated")
        expect(source).to_have_text(STRINGS[locale]["auto_update"])

        # If a change was confirmed but generation failed, old advice is unsafe.
        model.side_effect = [changed, None, "Recovered"]
        tick()
        expect(when).to_have_text("—")
        expect(advice).to_have_text(STRINGS[locale]["advice_unavailable"])
        expect(status).to_be_empty()
        tick()
        expect(advice).to_have_text("Recovered")

        # New and withdrawn alerts invalidate old advice even before comparison.
        model.side_effect = [None, "Severe weather", None, "Clear skies", None]
        f.conditions["alerts"] = [{"event": "New warning"}]
        tick()
        expect(page.locator("#alerts-info")).to_have_text("New warning")
        expect(advice).to_have_text(STRINGS[locale]["advice_unavailable"])
        expect(when).to_have_text("—")
        tick()
        expect(advice).to_have_text("Severe weather")
        f.conditions["alerts"] = []
        tick()
        expect(page.locator("#alerts-card")).to_be_hidden()
        expect(advice).to_have_text(STRINGS[locale]["advice_unavailable"])
        tick()
        expect(advice).to_have_text("Clear skies")
        f.conditions["current"] = {"temp": 35, "weather": [{"description": "Fixture A weather"}]}
        tick()
        expect(page.locator("#weather-info")).to_contain_text("35 °C")
        expect(advice).to_have_text(STRINGS[locale]["advice_unavailable"])
        expect(when).to_have_text("—")

        # An alert can expire even if the provider keeps its original payload.
        model.side_effect = ["Active advisory", None]
        f.conditions["alerts"] = [{"event": "Fixture window", "start": 50, "end": 150}]
        f.conditions["current"]["dt"] = 100
        tick()
        expect(advice).to_have_text("Active advisory")
        f.conditions["current"]["dt"] = 151
        tick()
        expect(advice).to_have_text(STRINGS[locale]["advice_unavailable"])
        expect(page.locator("#alerts-info")).to_contain_text("Fixture window")

        f.conditions.clear()
        model.side_effect = ["Prior advice", None]
        tick()
        tick()
        expect(status).to_have_text(previous)
        f.queue("weather", "B")
        f.queue("place", "B")
        choose(page, "B")
        expect(page.locator("#weather-info")).to_contain_text("Fixture B weather")
        expect(status).to_be_empty()
        expect(advice).to_have_text(STRINGS[locale]["ai_info"])
        expect(when).to_have_text("—")



def advice_and_significant_weather(page, f, locale):
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    weather = page.locator("#refresh-weather-btn")
    button = page.locator("#get-advice-btn")
    advice = page.locator("#advice-info")
    alerts = page.locator("#alerts-info")
    when = page.locator("#advice-update-time")
    changed = STRINGS[locale]["advice_changed"]
    pending = f.queue("advice", "A", hold=True)
    button.click()
    wait_started(page, pending)

    # Refresh from the UI, before the advice server has responded.
    f.record_id = 102
    f.conditions["alerts"] = [{"event": "New warning"}]
    f.queue("weather", "A")
    expect(weather).to_be_enabled()
    weather.click()
    expect(alerts).to_have_text("New warning")
    expect(advice).to_have_text(changed)
    expect(button).to_be_disabled()
    expect(when).to_have_text("—")
    assert pending.details["weather"]["alerts"] == [{"event": "Fixture A alert"}]
    pending.release.set()
    expect(button).to_be_enabled()
    expect(advice).to_have_text(changed)
    expect(alerts).to_have_text("New warning")
    expect(when).to_have_text("—")
    assert f.saved_advice == [(101, "**Fixture A advice**", "forced")]
    assert page.evaluate("window.fixture.adviceIds") == [101]

    # A deliberate retry uses the new forecast and record, not A.
    retry = f.queue("advice", "A")
    button.click()
    expect(advice).to_have_text("Fixture A advice")
    assert retry.details["weather"]["alerts"] == [{"event": "New warning"}]
    assert retry.details["baseline"] is None
    assert f.saved_advice[-1][0] == 102
    expect(when).not_to_have_text("—")

    # Exercise the interval itself; no manual call to scheduledUpdate here.
    page.clock.install()
    page.locator("#start-scheduler-btn").click()
    interval = int(page.locator("#update-interval").input_value()) * 1000
    pending = f.queue("advice", "A", hold=True, failure=True)
    button.click()
    wait_started(page, pending)
    f.record_id = 103
    f.conditions["alerts"] = []
    f.queue("weather", "A")
    page.clock.fast_forward(interval)
    expect(page.locator("#alerts-card")).to_be_hidden()
    expect(page.locator("#last-auto-update")).not_to_have_text("—")
    expect(advice).to_have_text(changed)
    expect(button).to_be_disabled()
    pending.release.set()
    expect(button).to_be_enabled()
    expect(advice).to_have_text(changed)  # a late failure must not replace this either
    expect(when).to_have_text("—")
    assert page.evaluate("window.fixture.adviceIds") == [101, 102, 102]
    assert len(f.saved_advice) == 2


def advice_and_equivalent_weather(page, f, locale):
    # A same-condition refresh can change the record, pressure/temperature a
    # little, and order of distinct active warnings without invalidating advice.
    f.conditions["alerts"] = [{"event": "Watch 1"}, {"event": "Watch 2"}]
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    button = page.locator("#get-advice-btn")
    advice = page.locator("#advice-info")
    when = page.locator("#advice-update-time")
    f.queue("advice", "A")
    button.click()
    expect(advice).to_have_text("Fixture A advice")
    prior_time = when.inner_text()
    assert prior_time != "—"
    page.clock.set_fixed_time(1893456000)
    pending = f.queue("advice", "A", hold=True)
    button.click()
    wait_started(page, pending)
    f.record_id = 102
    f.conditions.update(
        current={"temp": 20.2, "pressure": 1014, "weather": [{"description": "Fixture A weather"}]},
        alerts=[{"event": "Watch 2", "irrelevant_metadata": 1}, {"event": "Watch 1"}],
    )
    f.queue("weather", "A")
    page.locator("#refresh-weather-btn").click()
    expect(page.locator("#weather-info")).to_contain_text("20.2 °C")
    expect(advice).to_have_text("Fixture A advice")
    expect(when).to_have_text(prior_time)
    pending.release.set()
    expect(button).to_be_enabled()
    expect(when).not_to_have_text(prior_time)
    assert f.saved_advice[-1][0] == 101

    # Next comparison receives A as the advice baseline, despite newer B.
    # This response may finish before or after the pending weather refresh.
    pending = f.queue("advice", "A", hold=True)
    page.locator("#start-scheduler-btn").click()
    f.record_id = 103
    f.queue("weather", "A")
    page.evaluate("window.firstTick = scheduledUpdate(); void 0")
    wait_started(page, pending)
    assert pending.details["baseline"]["current"]["temp"] == 20
    assert pending.details["weather"]["current"]["temp"] == 20.2
    expect(page.locator("#advice-update-type")).to_have_text(STRINGS[locale]["manual_update"])
    overlapping_weather = f.queue("weather", "A", hold=True)
    f.record_id = 104
    page.evaluate("window.nextTick = scheduledUpdate(); void 0")
    wait_started(page, overlapping_weather)
    pending.release.set()
    page.evaluate("window.firstTick")
    assert f.saved_advice[-1][0] == 103
    overlapping_weather.release.set()
    page.evaluate("window.nextTick")
    expect(button).to_be_enabled()
    expect(page.locator("#advice-update-type")).to_have_text(STRINGS[locale]["auto_update"])
    assert page.evaluate("window.fixture.adviceIds") == [101, 101, 103]

    # Stop while weather is still in flight: keep its data, but don't start AI.
    final_weather = f.queue("weather", "A", hold=True)
    page.evaluate("window.lastTick = scheduledUpdate(); void 0")
    wait_started(page, final_weather)
    page.locator("#stop-scheduler-btn").click()
    final_weather.release.set()
    page.evaluate("window.lastTick")
    expect(page.locator("#scheduler-status")).to_have_text(STRINGS[locale]["auto_off"])
    expect(button).to_be_enabled()
    assert page.evaluate("window.fixture.adviceIds") == [101, 101, 103]


def late_advice_alert_boundary(page, f, locale):
    # An alert can expire before the reply even when the provider data is cached.
    page.clock.set_fixed_time(1893456000)
    f.conditions["alerts"] = [{"event": "Brief alert", "start": 1893455800, "end": 1893456010}]
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#alerts-info")).to_contain_text("Brief alert")
    pending = f.queue("advice", "A", hold=True)
    button = page.locator("#get-advice-btn")
    button.click()
    wait_started(page, pending)
    page.clock.set_fixed_time(1893456011)
    pending.release.set()
    expect(button).to_be_enabled()
    expect(page.locator("#advice-info")).to_have_text(STRINGS[locale]["advice_changed"])
    expect(page.locator("#advice-update-time")).to_have_text("—")
    expect(page.locator("#alerts-info")).to_contain_text("Brief alert")
    assert page.evaluate("window.fixture.adviceIds") == [101]


def advice_and_weather_outage(page, f, locale):
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    button = page.locator("#get-advice-btn")
    pending = f.queue("advice", "A", hold=True)
    button.click()
    wait_started(page, pending)
    f.queue("weather", "A", failure=True)
    page.locator("#refresh-weather-btn").click()
    expect(page.locator("#advice-info")).to_have_text(STRINGS[locale]["advice_weather_missing"])
    pending.release.set()
    completed(page, "/get_advice:A")
    expect(button).to_be_disabled()
    expect(page.locator("#advice-update-time")).to_have_text("—")

    # New forecast and an explicit retry recover without auto-generating.
    f.record_id = 102
    f.queue("weather", "A")
    page.locator("#refresh-weather-btn").click()
    expect(button).to_be_enabled()
    assert page.evaluate("window.fixture.adviceIds") == [101]
    f.queue("advice", "A")
    button.click()
    expect(page.locator("#advice-info")).to_have_text("Fixture A advice")
    assert f.saved_advice[-1][0] == 102


def advice_and_language_switch(page, f, locale):
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Fixture A weather")
    pending = f.queue("advice", "A", hold=True)
    page.locator("#get-advice-btn").click()
    wait_started(page, pending)
    change_language(page, locale)
    pending.release.set()
    expect(page.locator("#advice-info")).to_have_text(
        STRINGS["zh-CN" if locale == "en" else "en"]["ai_info"]
    )
    assert page.evaluate("window.fixture.requested") == []


def change_language(page, from_locale):
    target = "中文" if from_locale == "en" else "English"
    with page.expect_navigation():
        page.get_by_role("link", name=target, exact=True).click()
    page.wait_for_load_state("networkidle")



PRECIP_EPOCH = 1893456000


def advice_with_new_rain(page, f, locale, hold):
    page.clock.set_fixed_time(PRECIP_EPOCH + 600)
    f.conditions.update(
        alerts=[],
        current={"dt": PRECIP_EPOCH + 600, "temp": 20, "weather": [{"id": 800, "description": "Clear"}]},
        hourly=[{"dt": PRECIP_EPOCH, "pop": 0.05, "weather": [{"id": 800}]}],
    )
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Clear")
    button = page.locator("#get-advice-btn")
    advice = page.locator("#advice-info")
    when = page.locator("#advice-update-time")
    changed = STRINGS[locale]["advice_changed"]
    dry, wet = (
        ("未来一小时无雨。", "未来一小时有雨，出门带伞。") if locale == "zh-CN" else
        ("No rain in the next hour.", "Rain in the next hour; bring an umbrella.")
    )

    def answer(weather, baseline, force, language):
        f.advice(weather, baseline, force, language)
        return {"need_update": True, "advice": dry if weather["hourly"][0]["pop"] < 0.2 else wet}

    with patch("app.get_ai_advice", answer):
        first = f.queue("advice", "A", hold=hold)
        button.click()
        wait_started(page, first)
        if not hold:
            expect(advice).to_have_text(dry)
        # Same current conditions, no alert change. Only the hourly outlook changes.
        f.record_id = 102
        f.conditions["hourly"] = [{"dt": PRECIP_EPOCH, "pop": 0.95, "rain": {"1h": 4}, "weather": [{"id": 501}]}]
        f.queue("weather", "A")
        if hold:
            page.locator("#start-scheduler-btn").click()
            page.evaluate("scheduledUpdate()")
            expect(page.locator("#last-auto-update")).not_to_have_text("—")
        else:
            page.locator("#refresh-weather-btn").click()
            expect(page.locator("#refresh-weather-btn")).to_be_enabled()
        expect(page.locator("#weather-info")).to_contain_text("Clear")
        expect(page.locator("#alerts-card")).to_be_hidden()
        if hold:
            first.release.set()
            expect(button).to_be_enabled()
        expect(advice).to_have_text(changed)
        expect(when).to_have_text("—")
        assert f.saved_advice == [(101, dry, "forced")]
        assert page.evaluate("window.fixture.adviceIds") == [101]
        retry = f.queue("advice", "A")
        button.click()
        expect(advice).to_have_text(wet)
        assert retry.details["baseline"] is None
        assert f.saved_advice[-1] == (102, wet, "forced")
        # Clear the opposite stale claim when the same hour is now forecast dry.
        f.conditions["hourly"] = [{"dt": PRECIP_EPOCH, "pop": 0.05, "weather": [{"id": 800}]}]
        f.record_id = 103
        f.queue("weather", "A")
        page.locator("#refresh-weather-btn").click()
        expect(advice).to_have_text(changed)
        expect(when).to_have_text("—")
        assert page.evaluate("window.fixture.adviceIds") == [101, 102]


def late_advice_new_rain(page, f, locale):
    advice_with_new_rain(page, f, locale, hold=True)


def shown_advice_new_rain(page, f, locale):
    advice_with_new_rain(page, f, locale, hold=False)



def advice_near_term_no_false_changes(page, f, locale):
    # Refresh across the hour: a rainy bucket falls out, an unpaired rainy bucket
    # arrives at the far edge, and the same observed hour is still dry.
    start = PRECIP_EPOCH + 3540
    page.clock.set_fixed_time(start)
    f.conditions.update(
        alerts=[],
        current={"dt": start, "temp": 20, "weather": [{"id": 800, "description": "Clear"}]},
        hourly=[
            {"dt": PRECIP_EPOCH, "pop": 0.92, "rain": {"1h": 4}},
            {"dt": PRECIP_EPOCH + 3600, "pop": 0.1, "weather": [{"id": 800}]},
            {"dt": PRECIP_EPOCH + 10800, "pop": 0.05},
        ],
        minutely=[
            {"dt": start + 60 * i, "precipitation": 2 if i == 0 else 0} for i in range(60)
        ],
    )
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Clear")
    button = page.locator("#get-advice-btn")
    weather = page.locator("#refresh-weather-btn")
    advice = page.locator("#advice-info")
    when = page.locator("#advice-update-time")
    f.queue("advice", "A")
    button.click()
    expect(advice).to_have_text("Fixture A advice")
    original = when.inner_text()
    assert original != "—"

    def refresh(hours, minutes):
        if hours is None:
            f.conditions.pop("hourly", None)
        else:
            f.conditions["hourly"] = hours
        f.conditions["minutely"] = minutes
        f.queue("weather", "A")
        weather.click()
        expect(weather).to_be_enabled()
        expect(advice).to_have_text("Fixture A advice")
        expect(when).to_have_text(original)
        expect(page.locator("#advice-status")).to_be_empty()
        assert page.evaluate("window.fixture.adviceIds") == [101]

    f.record_id = 102
    at = start + 120
    page.clock.set_fixed_time(at)
    f.conditions["current"]["dt"] = at
    refresh(
        [{"dt": PRECIP_EPOCH + 3600, "pop": 0.28, "weather": [{"id": 801}]},
         {"dt": PRECIP_EPOCH + 7200, "pop": 0.95, "rain": {"1h": 6}},
         {"dt": PRECIP_EPOCH + 10800, "pop": 0.95}],
        [{"dt": at + i * 60, "precipitation": 2 if i in (5, 59) else 0.2} for i in range(60)],
    )
    # Missing data at a matched instant must not be taken to mean dry (or wet).
    refresh([{"dt": PRECIP_EPOCH + 3600, "pop": None, "weather": []}],
            [{"dt": at + i * 60} for i in range(8)])
    refresh(None, None)
    # A rapid alternation between missing and wet values is not a sustained change.
    refresh(None, [{"dt": at + i * 60, "precipitation": 2 if i % 2 else None} for i in range(12)])


def advice_near_term_minutely_change(page, f, locale):
    at = PRECIP_EPOCH + 600
    page.clock.set_fixed_time(at)
    f.conditions.update(
        alerts=[],
        current={"dt": at, "temp": 20, "weather": [{"id": 800, "description": "Clear"}]},
        minutely=[{"dt": at + 60 * i, "precipitation": 0} for i in range(8)],
    )
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Clear")
    f.queue("advice", "A")
    page.locator("#get-advice-btn").click()
    expect(page.locator("#advice-info")).to_have_text("Fixture A advice")

    f.record_id = 102
    f.conditions["minutely"] = [{"dt": at + 60 * i, "precipitation": 3} for i in range(8)]
    f.queue("weather", "A")
    page.locator("#refresh-weather-btn").click()
    expect(page.locator("#advice-info")).to_have_text(STRINGS[locale]["advice_changed"])
    expect(page.locator("#advice-update-time")).to_have_text("—")
    expect(page.locator("#alerts-card")).to_be_hidden()
    assert page.evaluate("window.fixture.adviceIds") == [101]



def advice_near_term_unknown_is_not_dry(page, f, locale):
    at = PRECIP_EPOCH + 600
    page.clock.set_fixed_time(at)
    f.conditions.update(
        alerts=[],
        current={"dt": at, "temp": 20, "weather": [{"id": 800, "description": "Clear"}]},
        hourly=[
            {"dt": PRECIP_EPOCH, "pop": 0.95, "rain": {"1h": 4}, "weather": [{"id": 501}]},
            {"dt": PRECIP_EPOCH + 3600},
        ],
        minutely=[{"dt": at + i * 60, "precipitation": 4 if i < 6 else None} for i in range(12)],
    )
    f.queue("weather", "A")
    f.queue("place", "A")
    choose(page, "A")
    expect(page.locator("#weather-info")).to_contain_text("Clear")
    f.queue("advice", "A")
    page.locator("#get-advice-btn").click()
    advice = page.locator("#advice-info")
    expect(advice).to_have_text("Fixture A advice")
    when = page.locator("#advice-update-time")
    original = when.inner_text()
    assert original != "—"
    # In one window wet data disappear; in another they become available for
    # the first time. Neither is evidence of a change from/to dry conditions.
    f.record_id = 102
    f.conditions["hourly"] = [
        {"dt": PRECIP_EPOCH},
        {"dt": PRECIP_EPOCH + 3600, "pop": 0.95, "rain": {"1h": 4}, "weather": [{"id": 501}]},
    ]
    f.conditions["minutely"] = [{"dt": at + i * 60, "precipitation": None if i < 6 else 4} for i in range(12)]
    f.queue("weather", "A")
    weather = page.locator("#refresh-weather-btn")
    weather.click()
    expect(weather).to_be_enabled()
    expect(advice).to_have_text("Fixture A advice")
    expect(when).to_have_text(original)
    assert page.evaluate("window.fixture.adviceIds") == [101]


def main(channel):
    os.environ.update(OWM_API_KEY="", DEEPSEEK_API_KEY="")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory(prefix="weather-browser-fixture-") as tmp:
        os.environ["WEATHER_DB_PATH"] = str(Path(tmp) / "fixture.db")
        import app

        app.WeatherConfig.API_KEY = "browser-fixture-weather"
        app.DeepSeekConfig.API_KEY = "browser-fixture-advice"
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        origin = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as p, patch(
                "requests.sessions.Session.request", side_effect=AssertionError("External request")
            ) as external:
                browser = p.chromium.launch(channel=channel, headless=True)
                for locale in ("en", "zh-CN"):
                    for case in (pending_weather_and_place, obsolete_failures, pending_history_and_advice,
                                 scheduled_switch, unsaved_weather, advice_recovery,
                                 advice_and_significant_weather, advice_and_equivalent_weather,
                                 late_advice_alert_boundary, advice_and_weather_outage,
                                 advice_and_language_switch, late_advice_new_rain, shown_advice_new_rain,
                                 advice_near_term_no_false_changes, advice_near_term_minutely_change,
                                 advice_near_term_unknown_is_not_dry):
                        f = Fixtures()
                        context = browser.new_context(locale=locale, service_workers="block",
                                                      viewport={"width": 320 if locale == "en" else 390, "height": 852})
                        outside = []
                        def local_only(route):
                            scheme_domain = urlsplit(route.request.url)
                            if scheme_domain.scheme == "http" and scheme_domain.netloc == urlsplit(origin).netloc:
                                return route.continue_()
                            outside.append(True)
                            return route.abort()
                        context.route("**/*", local_only)
                        page = context.new_page()
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.set_default_timeout(7000)
                        setting = json.dumps({"ignoreAbort": case != scheduled_switch})
                        page.add_init_script(f"({INSTRUMENT})({setting})")
                        with patch.multiple(
                            app, get_weather_data=f.forecast, get_ai_advice=f.advice,
                            get_weather_history=f.history, get_advice_history=lambda *args: [],
                            save_weather_record=f.save_weather, save_advice_record=f.save_advice,
                        ), patch.object(app.requests, "get", side_effect=f.place):
                            try:
                                assert page.goto(origin).status == 200
                                case(page, f, locale)
                                change_language(page, page.locator("html").get_attribute("lang"))
                                assert page.evaluate("window.fixture.requested") == []
                                expect(page.locator("#manual-location")).to_be_visible()
                                expect(page.locator("#get-advice-btn")).to_be_disabled()
                                expect(page.locator("#advice-status")).to_be_empty()
                                expect(page.locator("#advice-update-time")).to_have_text("—")
                                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                                assert not errors and not outside, (errors, outside)
                                f.verify()
                            finally:
                                for reply in f.replies:
                                    reply.release.set()
                                context.close()
                        print(f"PASS {locale} {case.__name__}")
                external.assert_not_called()
                browser.close()
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default=None)
    main(parser.parse_args().channel)
