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
            "current": {"temp": 20 + lat, "weather": [{"description": f"Fixture {city} weather"}]},
            "timezone": "UTC",
            "alerts": [{"event": f"Fixture {city} alert"}],
        }

    def place(self, _url, *, params, timeout):
        fail, city = self.take("place", params["lat"])

        class Response:
            status_code = 503 if fail else 200

            def json(self):
                return [{"name": f"Fixture {city} place"}]

        return Response()

    def advice(self, weather, baseline, force, locale):
        lat = weather["current"]["temp"] - 20
        fail, city = self.take("advice", lat, baseline=baseline, locale=locale)
        if fail:
            raise RuntimeError("Controlled advice failure")
        return {"need_update": True, "advice": f"**Fixture {city} advice**"}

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
    assert new_advice.details == {"baseline": None, "locale": locale}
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
                    for case in (pending_weather_and_place, obsolete_failures, pending_history_and_advice, scheduled_switch, unsaved_weather):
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
                            save_weather_record=lambda lat, *args, **kw: None if f.unsaved else 101 + lat,
                            save_advice_record=lambda *args, **kw: None,
                        ), patch.object(app.requests, "get", side_effect=f.place):
                            try:
                                assert page.goto(origin).status == 200
                                case(page, f, locale)
                                target = "中文" if locale == "en" else "English"
                                with page.expect_navigation():
                                    page.get_by_role("link", name=target, exact=True).click()
                                page.wait_for_load_state("networkidle")
                                assert page.evaluate("window.fixture.requested") == []
                                expect(page.locator("#manual-location")).to_be_visible()
                                expect(page.locator("#get-advice-btn")).to_be_disabled()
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
