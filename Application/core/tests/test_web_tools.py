"""Looking things up: weather, search, maps, prices, videos and pictures, with every website replaced."""
import io
import json
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

from actions import (daily_briefing, geo_data, globe_view, image_generator, live_info, video_player, weather_report,
                     web_search, youtube_video)


# ── weather ──

@pytest.fixture()
def sky(monkeypatch):
    """Open-Meteo: one known town and a week of forecasts."""
    weather_report.locate.cache_clear()
    today = date.today()
    sky = NS(asked=[], rain=[10] * 7)

    def get(url, params):
        sky.asked.append(params)
        if "geocoding" in url:
            known = params["name"] == "Pune"
            return {"results": [{"name": "Pune", "admin1": "Maharashtra", "country": "India", "latitude": 18.5, "longitude": 73.8}] if known else []}
        days = [(today + timedelta(days=i)).isoformat() for i in range(7)]
        return {"current": {"temperature_2m": 28.4, "apparent_temperature": 30.2, "relative_humidity_2m": 60, "weather_code": 2, "wind_speed_10m": 9.6},
                "daily": {"time": days, "weather_code": [61, 0, 95, 3, 3, 3, "x"], "temperature_2m_max": [31.6] * 7, "temperature_2m_min": [22.2] * 7,
                          "precipitation_probability_max": sky.rain}}
    monkeypatch.setattr(weather_report, "_get", get)
    yield sky
    weather_report.locate.cache_clear()


def test_weather_now_and_later(sky):
    now = weather_report.weather_action({"city": "Pune, Maharashtra"}, player=NS(write_log=lambda t: None))
    assert "In Pune, Maharashtra, India it's 28°C and partly cloudy, feels like 30°C, humidity 60%, wind 10 km/h." in now
    assert "Today in Pune, Maharashtra, India: light rain, high 32°C, low 22°C, 10% chance of rain." in now
    assert weather_report.weather_action({"city": "Pune", "time": "tomorrow"}).startswith("Tomorrow in Pune")
    third = date.today() + timedelta(days=2)
    for when in ("day after tomorrow", third.isoformat(), f"{third:%A}"):
        assert weather_report.report("Pune", when).startswith(f"{third:%A} in Pune, Maharashtra, India: thunderstorms")
    assert "mixed conditions" in weather_report.report("Pune", (date.today() + timedelta(days=6)).isoformat())
    assert "only have the forecast for the next seven days" in weather_report.report("Pune", "2001-01-01")
    assert weather_report.current_summary("Pune") == "28°C and partly cloudy"


def test_weather_problems(sky, monkeypatch):
    opened, remembered = [], []
    monkeypatch.setattr(weather_report.webbrowser, "open", opened.append)
    assert weather_report.weather_action({"city": "Nowhere"}) == "I couldn't find a place called Nowhere." and opened == []
    assert weather_report.weather_action() == "Which city should I check the weather for?"
    monkeypatch.setattr(weather_report, "_get", lambda *a: 1 / 0)
    memory = NS(set_last_search=lambda query, response: remembered.append(query))
    assert weather_report.weather_action({"city": "Delhi"}, session_memory=memory) == "Showing the weather for Delhi, today."
    assert "weather+in+Delhi+today" in opened[0] and remembered == ["weather Delhi today"]


# ── search ──

@pytest.fixture()
def engine(monkeypatch):
    """DuckDuckGo with one page; Gemini has no key unless a test gives it one."""
    engine = NS(rows=[{"title": "Tea", "body": "About tea", "href": "https://t", "url": "https://n", "source": "Paper"}], fail_news=False)

    class Search:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def text(self, query, max_results):
            return engine.rows

        def news(self, query, max_results):
            if engine.fail_news:
                raise RuntimeError
            return engine.rows
    monkeypatch.setattr(web_search, "_ddgs", Search)
    monkeypatch.setattr(web_search, "gemini_key_list", list)
    return engine


def gemini(monkeypatch, replies):
    from google import genai
    asked = []

    def client(api_key):
        def generate(model, contents, config=None):
            asked.append(contents)
            reply = replies[api_key]
            if isinstance(reply, Exception):
                raise reply
            return NS(text=reply, candidates=[NS(content=NS(parts=[NS(text=reply)]))] if reply else [])
        return NS(models=NS(generate_content=generate))
    monkeypatch.setattr(genai, "Client", client)
    monkeypatch.setattr(web_search, "gemini_key_list", lambda: list(replies))
    return asked


def test_search_without_gemini(engine):
    assert web_search.web_search({"query": " green   tea "}, player=NS(write_log=lambda t: None)) == \
        "Search results for: green tea\n\n1. Tea (Paper)\n   About tea\n   https://t"
    assert "Latest news: tea" in web_search.web_search({"query": "tea", "mode": "news"})
    engine.fail_news = True
    assert web_search.news("tea")[0]["url"] == "https://t"
    assert "\nA:\n  - About tea (https://t)" in web_search.web_search({"items": ["A", "B"], "aspect": "price"})
    assert "for: tea price" in web_search.web_search({"query": "tea", "mode": "price"})
    engine.rows = []
    assert web_search.web_search({"query": "tea"}) == "Nothing found for: Search results for: tea"
    assert "couldn't find news about tea" in web_search.web_search({"query": "tea", "mode": "news"})
    assert web_search.web_search() == "What should I search for?"


def test_search_with_gemini_uses_the_next_key_when_one_is_empty(engine, monkeypatch):
    asked = gemini(monkeypatch, {"full": RuntimeError("429"), "quiet": "", "good": "Tea is a drink."})
    assert web_search.web_search({"query": "tea"}) == "Tea is a drink." and len(asked) == 3
    assert web_search.web_search({"query": "tea", "mode": "research"}) == "Tea is a drink." and "thoroughly" in asked[-1]
    gemini(monkeypatch, {"bad": RuntimeError("500. x")})
    assert "1. Tea" in web_search.web_search({"query": "tea"})


# ── maps ──

PLACES = {"Pune": ("Pune, India", 18.52, 73.85), "Mumbai": ("Mumbai, India", 19.07, 72.87)}


@pytest.fixture()
def maps(monkeypatch):
    geo_data.find_place.cache_clear()
    maps = NS(replies={}, shown=[], opened=0)

    def fetch(url, params=None, **k):
        if "nominatim" in url:
            hit = PLACES.get(params["q"])
            return [{"display_name": hit[0], "lat": hit[1], "lon": hit[2], "type": "city", "boundingbox": ["1", "2", "3", "4"]}] if hit else []
        reply = next((r for part, r in maps.replies.items() if part in url), None)
        if reply is None:
            raise geo_data.GeoError("the map service didn't answer")
        return reply
    monkeypatch.setattr(geo_data, "_json", fetch)
    monkeypatch.setattr(globe_view, "_window", lambda: NS(call=lambda *a: maps.shown.append(a)))
    yield maps
    geo_data.find_place.cache_clear()


def globe(**args):
    return globe_view.globe_view(args)


def test_places_and_routes(maps):
    assert globe() == "Opened the globe." and globe(location="Pune") == "Showing Pune on the globe."
    assert maps.shown[-1][1]["bbox"] == [1, 2, 3, 4] and globe(action="location") == "Which place should I show?"
    flight = globe(action="flight_route", origin="Pune", destination="Mumbai")
    assert flight.startswith("Pune to Mumbai is 120 km as the crow flies, about 39 min")
    middle = maps.shown[-1][1]["mid"]
    assert 18.7 < middle["lat"] < 18.9 and 73.2 < middle["lon"] < 73.5
    maps.replies["osrm"] = {"routes": [{"distance": 150_000, "duration": 3 * 3600, "geometry": {"coordinates": [[73.8, 18.5]]}}]}
    assert globe(action="driving_route", origin="Pune", destination="Mumbai") == "Pune to Mumbai is 150 km by road, about 3 h 0 min."
    assert maps.shown[-1][1]["path"] == [[18.5, 73.8]]
    maps.replies["osrm"] = {}
    assert "there's no road route" in globe(action="driving_route", origin="Pune", destination="Mumbai")
    assert "couldn't find a place called Xyz" in globe(location="Xyz") and "starts and ends" in globe(action="flight_route") + globe(action="driving_route")


def test_live_layers(maps):
    maps.replies = {
        "wheretheiss": {"latitude": "1.23", "longitude": "4"},
        "usgs": {"features": [{"properties": {"mag": m, "place": f"P{m}"}, "geometry": {"coordinates": [1, 2]}} for m in (1.0, 5.5, 3.0)] + [{}]},
        "opensky": {"states": [["", " AI1 ", "India", 0, 0, 1, 2, None, False], ["", "x", "y", 0, 0, 1, 2, 9, True], ["", "x", "y", 0, 0, None, 2, 9, False]]},
        "rainviewer": {"radar": {"past": [{"path": "/old"}, {"path": "/new"}]}},
        "kumi": {"elements": [{"tags": {"name": "Cafe A"}, "lat": 1, "lon": 2}, {"tags": {"name": "B"}, "center": {"lat": 1, "lon": 2}}, {"lat": 1}]},
    }
    assert globe(action="iss") == "The space station is over 1.2, 4.0 right now."
    assert globe(action="earthquakes") == "2 earthquakes in the last day. The largest was M5.5, P5.5."
    assert "No earthquakes" in globe(action="earthquakes", min_magnitude=9) and "2 earthquakes" in globe(action="earthquakes", min_magnitude="x")
    assert globe(action="flights") == "1 aircraft in the air worldwide." and globe(action="flights", location="Pune").endswith("around Pune.")
    assert globe(action="nearby", location="Pune", query="cafes") == "Found 2 cafes near Pune: Cafe A, B."
    assert globe(action="nearby") == "Near which place?"
    assert globe(action="weather_radar") == "Rain radar is on." and "/new/256/" in maps.shown[-1][1]
    assert globe(action="weather_radar", enable="off") == "Rain radar is off." and "don't know" in globe(action="spin")
    maps.replies = {"rainviewer": {}}
    assert "no radar picture" in globe(action="weather_radar") and "didn't answer" in globe(action="nearby", location="Pune")


def test_map_services_that_fail(monkeypatch):
    requests = geo_data.requests

    def request(*a, **k):
        if isinstance(reply, Exception):
            raise reply
        return NS(raise_for_status=lambda: None, json=lambda: json.loads(reply))
    monkeypatch.setattr(requests, "request", request)
    for reply, why in ((requests.ConnectionError(), "didn't answer"), ("<html>", "couldn't read")):
        with pytest.raises(geo_data.GeoError, match=why):
            geo_data._json("https://x")
    reply = "[1]"
    assert geo_data._json("https://x") == [1]


# ── live numbers ──

def test_prices_and_scores(monkeypatch):
    replies = {}

    def get(url, params=None, headers=None, timeout=None, stream=False):
        body = next(v for k, v in replies.items() if k in url)
        if isinstance(body, Exception):
            raise body
        return NS(status_code=404 if body is None else 200, raise_for_status=lambda: None, json=lambda: body, content=body)
    monkeypatch.setattr(live_info.requests, "get", get)
    replies["coingecko"] = {"bitcoin": {"usd": 60000, "inr": 5000000, "usd_24h_change": 1.234}}
    assert live_info.live_info({"kind": "crypto", "symbol": "BTC"}) == "Bitcoin is $60,000.00 (₹5,000,000), +1.23% in the last 24 hours."
    assert "don't know a coin called 'zz'" in live_info.live_info({"kind": "coin", "query": "zz"})
    replies["yahoo"] = {"chart": {"result": [{"meta": {"regularMarketPrice": 110, "previousClose": 100, "longName": "Apple", "currency": "USD"}}]}}
    assert live_info.live_info({"kind": "stock", "symbol": "aapl"}) == "Apple (AAPL): 110.00 USD, +10.00% since the last close."
    replies["yahoo"] = {}
    assert "No current price" in live_info.share_price("X") and "Which stock?" in live_info.share_price("")
    replies["yahoo"] = None
    assert "no stock with the symbol X" in live_info.share_price("X")
    replies["cricinfo"] = b"<rss><item><title>IND  v AUS</title></item><item><title/></item></rss>"
    assert live_info.live_info({"kind": "cricket"}) == "Live cricket: IND v AUS."
    replies["cricinfo"] = b"<rss/>"
    assert "No cricket" in live_info.cricket_scores() and "Choose one of" in live_info.live_info()
    replies["cricinfo"] = live_info.requests.ConnectionError()
    assert live_info.live_info({"kind": "cricket"}) == "I couldn't reach the data source (ConnectionError)."


def test_the_speed_test_measures_what_arrives(monkeypatch):
    clock = iter(range(100))
    monkeypatch.setattr(live_info, "time", NS(perf_counter=lambda: next(clock)))

    class Reply:
        content = b""
        raise_for_status = staticmethod(lambda: None)
        __enter__ = lambda self: self
        __exit__ = lambda self, *a: None

        def iter_content(self, chunk_size):
            return [bytes(1_000_000)] * 5
    monkeypatch.setattr(live_info.requests, "get", lambda *a, **k: Reply())
    monkeypatch.setattr(live_info.requests, "post", lambda *a, **k: Reply())
    assert live_info.live_info({"kind": "speed"}, player=NS(write_log=lambda t: None)).startswith("Internet speed: 40.0 Mbps down, 67.1 Mbps up, 1000 ms ping")


# ── YouTube ──

VIDEO = {"videoRenderer": {"videoId": "abcdefghijk", "title": {"runs": [{"text": "Tea "}, {"text": "101"}]}, "ownerText": {"simpleText": "Chai"}}}
LOCKUP = {"lockupViewModel": {"contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "contentId": "kkkkkkkkkkk", "metadata": {"lockupMetadataViewModel": {
    "title": {"content": "New"}, "metadata": {"contentMetadataViewModel": {"metadataRows": [{"metadataParts": [{"text": {"content": "Chan"}}]}]}}}}}}


@pytest.fixture()
def tube(monkeypatch):
    from actions import computer_control
    from actions.browser_control import browsers
    tube = NS(opened=[], pages={})

    def fetch(url, timeout=12):
        for part, page in tube.pages.items():
            if part in url:
                return page
        raise OSError("offline")
    monkeypatch.setattr(youtube_video, "_fetch", fetch)
    monkeypatch.setattr("actions.browser_control.open_in_browser", tube.opened.append)
    monkeypatch.setattr(browsers, "last_opened_url", "", raising=False)
    monkeypatch.setattr(computer_control, "clipboard_text", lambda: "")
    return tube


def youtube(**args):
    return youtube_video.youtube_video(args, player=NS(write_log=lambda t: None))


def results_page(*videos):
    return f"<script>var ytInitialData = {json.dumps({'contents': list(videos)})};</script>"


def test_playing_and_searching(tube):
    assert youtube(query="tea") == "I opened the YouTube results for tea." and "search_query=tea" in tube.opened[0]
    tube.pages["results"] = results_page(VIDEO, VIDEO, {"channelRenderer": {}}, LOCKUP)
    assert youtube(query="tea") == 'Playing "Tea 101" by Chai.' and tube.opened[-1].endswith("watch?v=abcdefghijk")
    assert youtube(action="search", query="tea") == "Top results for tea:\n1. Tea 101 (Chai)\n2. New (Chan)"
    assert "about tea:\n1. Tea 101" in youtube(action="trending", query="tea", region="us")
    tube.pages["results"] = "nothing"
    assert "I opened the YouTube results" in youtube(action="search", query="tea") and "couldn't get this week's" in youtube(action="trending")
    assert youtube() == "What should I play?" and "What should I search" in youtube(action="search") and "For YouTube I can" in youtube(action="fly")


def test_video_details(tube):
    assert youtube(action="info") == "Which video? Give me its link."
    link = "https://youtu.be/abcdefghijk"
    tube.pages = {"oembed": '{"title": "Tea 101", "author_name": "Chai"}', "watch": '"viewCount":"12345" "lengthSeconds":"3725" "publishDate":"2024-01-02T00"'}
    assert youtube(action="get_info", url=link) == "Tea 101\nChannel: Chai\nViews: 12,345\nLength: 1:02:05\nPublished: 2024-01-02"
    tube.pages = {"watch": '"lengthSeconds":"65"'}
    assert youtube(action="info", url=link).endswith("Length: 1:05")


def test_summaries(tube, monkeypatch, tmp_path):
    from actions import file_controller, file_processor
    asked = []
    monkeypatch.setattr(file_processor, "ask", lambda p: asked.append(p) or "Short.")
    monkeypatch.setattr(file_controller, "folder", lambda key: tmp_path)
    assert "Which video?" in youtube(action="summarize")
    from actions.browser_control import browsers
    browsers.last_opened_url = "https://youtu.be/abcdefghijk"
    chosen = NS(fetch=lambda: [NS(text="boil"), NS(text="water")])

    class Listing(list):
        def find_transcript(self, languages):
            raise RuntimeError("none of these")
    api = type("Api", (), {"list": lambda self, vid: Listing([chosen]), "fetch": None})
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", NS(YouTubeTranscriptApi=api))
    said = []
    reply = youtube_video.youtube_video({"action": "summarize", "save": True}, speak=said.append)
    assert reply.startswith("Short.\n\nSaved to") and "boil water" in asked[0] and said
    assert next(tmp_path.glob("YouTube summary*.txt")).read_text(encoding="utf-8").endswith("Short.\n")
    old = type("Api", (), {"get_transcript": staticmethod(lambda vid, languages: [{"text": "old way"}])})
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", NS(YouTubeTranscriptApi=old))
    youtube(action="summarize")
    assert "old way" in asked[1]
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", None)
    gemini(monkeypatch, {"a": RuntimeError("429"), "b": " Watched. "})
    assert youtube(action="summarize") == "Watched."
    gemini(monkeypatch, {})
    assert "no captions and no Gemini key" in youtube(action="summarize")


# ── AURON's own video player ──

@pytest.fixture()
def player_window(monkeypatch):
    from core import video_window
    window = NS(active=False, state={}, sent=[])
    for name in ("open", "pause", "mute", "seek", "close"):
        setattr(window, f"{name}_sig", NS(emit=lambda *a, _n=name: window.sent.append((_n, *a))))
    window.is_open = False
    monkeypatch.setattr(video_window.VideoWindow, "is_open", lambda: window.is_open)
    monkeypatch.setattr(video_window.VideoWindow, "instance", lambda: window)
    monkeypatch.setattr(video_player.threading, "Thread", lambda target, **k: NS(start=target))
    return window


def video(**args):
    return video_player.video_player(args, player=NS(write_log=lambda t: None))


def test_playing_files_links_and_searches(player_window, monkeypatch, tmp_path):
    f = tmp_path / "trip.mp4"
    f.touch()
    (tmp_path / "a.txt").touch()
    assert video(source=str(f)) == "Playing trip.mp4 with the sound off." and player_window.sent[-1] == ("open", str(f), "", "trip", True)
    assert "doesn't look like a video" in video(source=str(tmp_path / "a.txt"))
    assert video(source="https://a.b/c.mp4", sound="yes") == "Playing that link." and player_window.sent[-1][-1] is False
    monkeypatch.setattr(video_player, "resolve_youtube", lambda s: {"video": "v", "sound": "s", "title": "Dune"})
    assert "Finding it on YouTube" in video(source="dune trailer") and player_window.sent[-1] == ("open", "v", "s", "Dune", True)
    monkeypatch.setattr(video_player, "resolve_youtube", lambda s: (video(action="stop"), {"video": "late"})[1])
    count = len(player_window.sent)
    video(source="dune")
    assert len(player_window.sent) == count              # "stop" while searching wins
    monkeypatch.setattr(video_player, "resolve_youtube", lambda s: {"error": "none"})
    video(source="dune")
    assert len(player_window.sent) == count


def test_controlling_the_player(player_window):
    assert video(action="stop") == "No video is playing." and video(action="play") == "No video is open. Tell me what to play."
    player_window.is_open = True
    for action, reply, sent in (("pause", "Paused.", ("pause", True)), ("play", "Playing.", ("pause", False)), ("sound on", "Sound on.", ("mute", False)), ("mute", "Sound off.", ("mute", True))):
        assert video(action=action) == reply and player_window.sent[-1] == sent
    assert video(action="back", seconds="2 minutes") == "Back 120 seconds." and player_window.sent[-1] == ("seek", -120000, True)
    assert video(action="forward", seconds=30) == "Forward 30 seconds." and video(action="jump_to", seconds="1:20") == "Jumped there."
    assert player_window.sent[-1] == ("seek", 80000, False) and "How far" in video(action="seek") and "How far" in video(action="seek", seconds="far")
    assert "nothing is loaded" in video(action="status") and "I can play" in video(action="dance")
    player_window.state = {"title": "Dune", "playing": True, "position_ms": 61000, "duration_ms": 120000, "muted": True}
    assert video(action="status").startswith("Dune is playing at 1:01 of 2:00, sound off.")
    assert video(action="stop") == "Closed the video." and player_window.sent[-1] == ("close",)


def test_choosing_a_stream(monkeypatch):
    info = {"title": "T"}

    class Downloader:
        def __init__(self, options):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def extract_info(self, query, download):
            assert query.startswith("ytsearch1:")
            if info is None:
                raise RuntimeError("gone")
            return {"entries": [info]} if info else {}
    monkeypatch.setitem(sys.modules, "yt_dlp", NS(YoutubeDL=Downloader))
    stream = lambda url, v, a, **k: {"url": url, "protocol": "https", "vcodec": v, "acodec": a, **k}
    info["formats"] = [stream("dub", "h", "a", height=360, language_preference=-1, tbr=9), stream("original", "h", "a", height=360, language_preference=10),
                       stream("huge", "h", "a", height=2160, language_preference=10, tbr=99), {"url": "x", "protocol": "m3u8"}]
    assert video_player.resolve_youtube("dune") == {"video": "original", "sound": "", "title": "T"}
    info["formats"] = [stream("pic", "h", "none", ext="mp4", height=720), stream("webm", "h", "none", ext="webm"), stream("snd", "none", "a", ext="m4a")]
    assert video_player.resolve_youtube("dune") == {"video": "pic", "sound": "snd", "title": "T"}
    info["formats"] = []
    assert "no stream" in video_player.resolve_youtube("dune")["error"]
    info = {}
    assert "Nothing on YouTube" in video_player.resolve_youtube("dune")["error"]
    info = None
    assert "would not give me" in video_player.resolve_youtube("dune")["error"]
    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    assert "not installed" in video_player.resolve_youtube("dune")["error"]


# ── pictures ──

def test_pictures_fall_back_to_the_free_service(private_files, monkeypatch):
    from google import genai
    from PIL import Image
    private_files(image_generator)
    data = io.BytesIO()
    Image.new("RGB", (4, 4)).save(data, "JPEG")
    opened, shown, urls = [], [], []
    monkeypatch.setattr(image_generator, "_open_image", opened.append)
    monkeypatch.setattr(image_generator, "load_api_keys", lambda: {"huggingface_api_key": "h", "gemini_api_key": "g"})

    def post(url, **k):
        urls.append(url)
        raise image_generator.requests.exceptions.HTTPError("503")

    def refuse(api_key):
        urls.append("gemini")
        raise RuntimeError("quota")
    monkeypatch.setattr(image_generator.requests, "post", post)
    monkeypatch.setattr(genai, "Client", refuse)
    monkeypatch.setattr(image_generator.requests, "get", lambda url, timeout: NS(raise_for_status=lambda: None, content=data.getvalue()))
    player = NS(write_log=lambda t: None, show_content=lambda *a: shown.append(a))
    reply = image_generator.image_generator({"prompt": "a red  cat"}, player=player, speak=lambda t: None)
    assert reply.startswith("Generated 4 images for 'a red  cat' (via pollinations)") and len(urls) == 2      # a failed engine is not tried again
    assert len(list(image_generator.IMAGES_DIR.glob("a_red_cat_*.jpg"))) == 4 and len(opened) == 1 and shown[0][0] == "IMAGE GENERATION"
    monkeypatch.setattr(image_generator.requests, "get", post)
    assert "failed" in image_generator.image_generator({"prompt": "x"}) and "description" in image_generator.image_generator()


def test_a_picture_from_gemini(monkeypatch):
    from google import genai
    parts = [NS(inline_data=None), NS(inline_data=NS(data=b"PNG"))]
    reply = NS(candidates=[NS(content=NS(parts=parts))])
    monkeypatch.setattr(genai, "Client", lambda api_key: NS(models=NS(generate_content=lambda **k: reply)))
    monkeypatch.setattr(image_generator, "load_api_keys", lambda: {"gemini_api_key": "g"})
    assert image_generator._generate_single_gemini("x", 1) == b"PNG"
    parts.pop()
    assert image_generator._generate_single_gemini("x", 1) is None


# ── the daily briefing ──

def test_the_briefing_leaves_out_what_it_cannot_know(monkeypatch, tmp_path):
    import psutil

    from actions import file_controller
    monkeypatch.setenv("USER_NAME", "Asha")
    monkeypatch.setattr(daily_briefing, "_city", lambda: "Pune")
    monkeypatch.setattr(weather_report, "report", lambda city, when: f"{city} is sunny.")
    monkeypatch.setattr(file_controller, "folder", lambda key: tmp_path / key)
    (tmp_path / "downloads").mkdir()
    for i in range(41):
        (tmp_path / "downloads" / str(i)).touch()
    monkeypatch.setattr(psutil, "sensors_battery", lambda: NS(percent=12.0, power_plugged=False), raising=False)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: NS(percent=91))
    monkeypatch.setattr(daily_briefing.shutil, "disk_usage", lambda p: NS(free=5 * 1024 ** 3))

    def offline(*a, **k):
        raise OSError
    monkeypatch.setattr(daily_briefing.socket, "create_connection", offline)
    tomorrow = date.today() + timedelta(days=1)
    tasks = f'"\\AURON Reminder {date.today()} 18.30","x"\n"\\AURON Reminder {date.today()} 09.05","x"\n"\\AURON Reminder {tomorrow} 07.00","x"\n'
    monkeypatch.setattr(daily_briefing.sys, "platform", "win32")
    monkeypatch.setattr(daily_briefing.subprocess, "run", lambda *a, **k: NS(stdout=tasks))
    text = daily_briefing.compile_daily_briefing()
    for part in ("Asha. It's", "Pune is sunny.", "You have 2 reminders today, at 9:05 AM, 6:30 PM.", "Battery is at 12 percent.", "5 gigabytes are free",
                 "Memory is already 91 percent", "seem to be offline", "41 files arrived", "plug in the charger", "Storage is getting tight", "Downloads is getting crowded"):
        assert part in text
    off = {f"daily_briefing_include_{k}": False for k in ("weather", "system_status", "workspace_summary", "ai_suggestions")}
    monkeypatch.setattr(daily_briefing.subprocess, "run", offline)
    assert daily_briefing.compile_daily_briefing({**off, "daily_briefing_voice_greeting": False}) == "Hello, Asha.\n\nWhat would you like to start with?"
    assert "sort them into folders" in daily_briefing.suggestions({}, {"desktop_files": 20})
    monkeypatch.setattr(weather_report, "report", offline)
    assert daily_briefing.weather() == ""
