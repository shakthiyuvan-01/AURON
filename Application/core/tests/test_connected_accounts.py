"""The user's own accounts: Instagram, YouTube and apps linked through Composio.

A small fake of each service answers; nothing leaves this computer.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import social_instagram as ig  # noqa: E402
from actions import social_youtube as yt  # noqa: E402
from core import composio_integration as apps  # noqa: E402


# ── Instagram ────────────────────────────────────────────────────────────────

class Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.ok, self.text = data, status, status < 400, json.dumps(data)

    def json(self):
        return self.data


@pytest.fixture()
def insta(tmp_path, monkeypatch):
    """Returns ``connect(token, answers, **config)``; ``answers`` maps the end of a path to a reply."""
    config = tmp_path / "api_keys.json"
    monkeypatch.setattr(ig, "CONFIG_PATH", config)
    monkeypatch.setattr(ig, "_last_comments", [])
    calls = []

    def connect(token="IGAAtest", answers=None, **extra):
        import time
        config.write_text(json.dumps({"instagram_access_token": token,
                                      "instagram_token_saved_at": int(time.time()), **extra}))

        def request(method, url, params=None, data=None, timeout=None):
            sent = params or data
            calls.append((method, url, sent))
            for ending, answer in (answers or {}).items():
                if url.endswith(ending):
                    answer = answer(sent) if callable(answer) else answer
                    return answer if isinstance(answer, Reply) else Reply(answer)
            return Reply({"error": {"code": 1, "message": f"nothing at {url}"}}, 400)

        monkeypatch.setattr(ig._session, "request", request)
        return calls

    connect.config = lambda: json.loads(config.read_text())
    return connect


def test_instagram_profile_finds_the_account_and_adds_the_days_numbers(insta):
    def insights(sent):
        return {"reach": {"data": [{"total_value": {"value": 1500}}]},
                "views": {"data": [{"values": [{"value": 1}, {"value": 42}]}]}}.get(
            sent["metric"], Reply({"error": {"code": 100, "message": "unknown metric"}}, 400))

    insta(answers={"/me": {"user_id": "77", "username": "yuvan"}, "/77/insights": insights,
                   "/77": {"username": "yuvan", "followers_count": 12345, "follows_count": 10, "media_count": None}})
    said = ig.instagram_account({"action": "profile"})
    assert said == ("@yuvan has 12,345 followers, follows 10 and has 0 posts. "
                    "In the last day: 1,500 accounts reached, 42 views.")
    assert insta.config()["instagram_user_id"] == "77"


def test_a_facebook_token_finds_the_linked_page(insta):
    calls = insta("EAAtoken", {"/me/accounts": {"data": [
        {"id": "p0"}, {"id": "p1", "instagram_business_account": {"id": "88"}}]}})
    assert ig.user_id() == "88"
    assert insta.config()["instagram_page_id"] == "p1"
    assert calls[0][1].startswith("https://graph.facebook.com/v23.0/")

    insta("EAAtoken", {"/me/accounts": {"data": [{"id": "p0"}]}})
    assert "No Instagram Business account is linked" in ig.instagram_account({"action": "posts"})


def test_latest_posts_name_their_kind_and_numbers(insta):
    insta(instagram_user_id="7", answers={"/7/media": {"data": [
        {"media_type": "VIDEO", "caption": "Beach\nday", "like_count": 1200, "comments_count": 3, "timestamp": "bad"},
        {"media_type": "IMAGE", "timestamp": "2020-01-01T00:00:00+0000"}]}})
    lines = ig.instagram_account({"action": "posts", "count": "many"}).splitlines()
    assert lines[1] == "1. reel, recently: Beach day — 1,200 likes, 3 comments"
    assert lines[2].startswith("2. photo, ") and "d ago: (no caption)" in lines[2]
    insta(instagram_user_id="7", answers={"/7/media": {"data": []}})
    assert ig.instagram_account({"action": "posts"}) == "You have no Instagram posts yet."


def test_how_long_ago_something_happened():
    from datetime import datetime, timedelta, timezone

    def ago(**back):
        return ig._ago((datetime.now(timezone.utc) - timedelta(**back)).strftime("%Y-%m-%dT%H:%M:%S+0000"))
    assert (ago(seconds=5), ago(minutes=12), ago(hours=5), ago(days=3)) == (
        "1 min ago", "12 min ago", "5 h ago", "3 d ago")
    assert ig._ago(None) == "recently"


def test_direct_messages_say_who_wrote_last(insta):
    talks = {"data": [
        {"participants": {"data": [{"username": "yuvan"}, {"username": "ana"}]},
         "messages": {"data": [{"message": "See you", "from": {"username": "yuvan"}}]}},
        {"participants": {"data": [{"username": "bo"}]}, "messages": {"data": [{"from": {"username": "bo"}}]}}]}
    insta(instagram_user_id="7", answers={"/me/conversations": talks, "/7": {"username": "yuvan"}})
    assert ig.instagram_account({"action": "dms"}).splitlines()[1:] == [
        "1. @ana, recently — You: See you", "2. @bo, recently — @bo: (attachment)"]

    calls = insta("EAAuser", {"/p1/conversations": {"data": []}, "/p1": {"access_token": "page-token"},
                              "/7": {"username": "yuvan"}}, instagram_user_id="7", instagram_page_id="p1")
    assert ig.instagram_account({"action": "dms"}) == "No Instagram DM conversations found."
    assert calls[-1][2]["access_token"] == "page-token"      # the Page's inbox needs the Page's own token


@pytest.mark.parametrize("error, says", [
    ({"code": 10, "message": "no"}, "missing a permission"),
    ({"code": 4, "message": "slow down"}, "rate limit"),
    ({"code": 9004, "message": "bad"}, "public https URL"),
    ({}, "HTTP 500"),
])
def test_instagram_errors_are_explained(insta, error, says):
    insta(instagram_user_id="7", answers={"/7/media": Reply({"error": error} if error else {}, 500)})
    assert says in ig.instagram_account({"action": "posts"})


def test_instagram_out_of_reach(insta, monkeypatch):
    insta(instagram_user_id="7")

    def offline(*a, **k):
        raise ig.requests.ConnectionError("no network")
    monkeypatch.setattr(ig._session, "request", offline)
    assert ig.instagram_account({"action": "posts"}) == (
        "Instagram posts failed: couldn't reach Instagram (ConnectionError).")


def test_an_old_instagram_token_is_renewed_quietly(insta, monkeypatch):
    insta("IGold", instagram_token_saved_at=1)
    monkeypatch.setattr(ig._session, "get", lambda *a, **k: Reply({"access_token": "IGnew"}))
    ig.maybe_refresh_token()
    assert ig._token() == "IGnew"
    monkeypatch.setattr(ig._session, "get", lambda *a, **k: pytest.fail("renewed twice"))
    ig.maybe_refresh_token()


def test_a_new_instagram_token_forgets_the_old_account(insta):
    insta(instagram_user_id="7")
    assert ig.save_credentials(" IGother ") == ["Instagram token"]
    assert "instagram_user_id" not in insta.config()
    assert ig.save_credentials(user_id="9", page_id="p") == ["Instagram user id", "Facebook Page id"]
    assert ig.save_credentials() == [] and ig.is_configured()
    assert not ig.save_credentials("REPLACE_WITH_TOKEN") == [] and not ig.is_configured()


def test_posting_a_reel_uploads_waits_and_links(insta, monkeypatch, tmp_path):
    video = tmp_path / "trip.mp4"
    video.write_bytes(b"0" * 2048)
    states = iter([{"status_code": "IN_PROGRESS"}, {"status_code": "FINISHED"}])
    calls = insta(instagram_user_id="7", answers={
        "/7/media": {"id": "box"}, "/box": lambda _: next(states),
        "/7/media_publish": {"id": "post"}, "/post": {"permalink": "https://instagram.com/reel/x"}})
    uploads, progress = [], []
    monkeypatch.setattr(ig._session, "post", lambda url, data, timeout, headers: (
        uploads.append((url, data.read(), headers)), Reply({}))[1])
    monkeypatch.setattr(ig.time, "sleep", lambda s: None)
    job = {"action": "post", "path": str(video), "caption": "Hi"}
    title, detail = ig.describe_write(job)
    assert title == "Post this reel to Instagram?" and "Caption:\nHi" in detail
    assert ig.run_write(job, progress.append) == "Reel posted on Instagram: https://instagram.com/reel/x."
    url, body, headers = uploads[0]
    assert url.endswith("/box") and len(body) == 2048 and headers["file_size"] == "2048"
    assert progress[-1] == "Instagram is processing the video…"
    assert calls[0][2]["upload_type"] == "resumable"

    monkeypatch.setattr(ig._session, "post", lambda *a, **k: Reply({}, 403))
    assert "upload was refused (403" in ig.run_write(job)


def test_a_reel_instagram_cannot_process(insta):
    insta(instagram_user_id="7", answers={"/7/media": {"id": "box"},
                                          "/box": {"status_code": "ERROR", "status": "bad codec"}})
    said = ig.run_write({"action": "post", "url": "https://x.com/a.mp4"})
    assert said == "Instagram post failed: Instagram couldn't process the media (bad codec)."


@pytest.mark.parametrize("job, says", [
    ({}, "What should I post"),
    ({"url": "https://x.com/page"}, "photo or a reel"),
    ({"url": "http://x.com/a.jpg"}, "needs an https link"),
    ({"path": "/nowhere/a.mp4"}, "couldn't find the file"),
])
def test_an_unclear_post_is_asked_about(insta, job, says):
    insta()
    assert says in ig.run_write({"action": "post", **job})


def test_choosing_an_instagram_comment(monkeypatch):
    monkeypatch.setattr(ig, "_last_comments", [{"id": "abc", "author": "ana", "text": "Hey"}])
    assert ig.resolve_comment("#1")["author"] == ig.resolve_comment("abc")["author"] == "ana"
    assert ig.resolve_comment("17900000001")["id"] == "17900000001"
    with pytest.raises(ValueError, match="Which comment"):
        ig.resolve_comment("5")


def test_instagram_never_writes_without_confirmation(insta):
    insta()
    assert ig.instagram_account({"action": "post"}) == "That needs your confirmation on screen first."
    assert ig.is_write({"action": "Reply"}) and not ig.is_write({"action": "posts"})
    assert "can't do 'dance'" in ig.instagram_account({"action": "dance"})
    assert "Unknown" in ig.run_write({"action": "dance"})
    for job in ({"action": "dance"}, {"action": "reply", "text": ""}):
        with pytest.raises(ValueError):
            ig.describe_write(job)


# ── YouTube ──────────────────────────────────────────────────────────────────

class Tube:
    """The parts of Google's YouTube client that AURON calls."""

    def __init__(self, **answers):
        self.answers, self.sent = answers, []

    def __getattr__(self, group):
        def ask(method):
            def call(**kwargs):
                self.sent.append((group, method, kwargs))
                answer = self.answers.get(group, {"items": []})
                return NS(execute=lambda: answer, next_chunk=lambda: answer.pop(0))
            return call
        return lambda: NS(list=ask("list"), insert=ask("insert"))


CHANNEL = {"items": [{"id": "UC1", "snippet": {"title": "Yuvan Builds"},
                      "statistics": {"subscriberCount": "1500", "viewCount": "20000", "videoCount": "12"},
                      "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}


@pytest.fixture()
def tube(monkeypatch):
    def use(**answers):
        service = Tube(**{"channels": CHANNEL, **answers})
        monkeypatch.setattr(yt, "_service", lambda: service)
        return service
    monkeypatch.setattr(yt, "_last_comments", [])
    return use


def test_youtube_channel_numbers(tube):
    tube()
    assert yt.youtube_account({}) == "Yuvan Builds has 1,500 subscribers, 20,000 total views and 12 videos."
    tube(channels={"items": []})
    assert yt.youtube_account({}) == "YouTube stats failed: This Google account has no YouTube channel."


def test_youtube_latest_videos(tube):
    service = tube(playlistItems={"items": [{"contentDetails": {"videoId": "v1"}}, {"contentDetails": {"videoId": "v2"}}]},
                   videos={"items": [
                       {"snippet": {"title": "One"}, "statistics": {"viewCount": "5000", "likeCount": "9"},
                        "status": {"privacyStatus": "private"}},
                       {"snippet": {"title": "Two"}, "status": {"privacyStatus": "public"}}]})
    assert yt.youtube_account({"action": "videos", "count": 99}).splitlines()[1:] == [
        "1. One (private): 5,000 views, 9 likes, hidden comments",
        "2. Two: hidden views, hidden likes, hidden comments"]
    assert service.sent[1][2]["maxResults"] == 25
    tube()
    assert yt.youtube_account({"action": "videos"}) == "Your channel has no uploads yet."


def test_read_youtube_comments_then_answer_one(tube):
    service = tube(videos={"items": [{"id": "v1", "snippet": {"title": "One"}}]}, commentThreads={"items": [
        {"snippet": {"videoId": "v1", "topLevelComment": {
            "id": "Ug1", "snippet": {"authorDisplayName": "Bo", "textDisplay": " Nice! "}}}}]})
    assert yt.youtube_account({"action": "comments"}).endswith('1. Bo on "One": Nice!')
    assert yt.run_write({"action": "reply", "comment": "1", "text": "Thanks"}) == "Reply posted on YouTube."
    assert service.sent[-1][2]["body"] == {"snippet": {"parentId": "Ug1", "textOriginal": "Thanks"}}
    assert yt.resolve_comment("Ug1")["author"] == "Bo" and yt.resolve_comment("Ugother")["id"] == "Ugother"
    tube()
    assert "no comments" in yt.youtube_account({"action": "comments"}) and yt._last_comments == []


def test_uploading_to_youtube_stays_private_and_reports_progress(tube, tmp_path):
    video = tmp_path / "trip.mp4"
    video.write_bytes(b"0" * 100)
    steps = [(NS(progress=lambda: 0.3), None), (NS(progress=lambda: 0.31), None),
             (NS(progress=lambda: 0.8), None), (None, {"id": "abc"})]
    service = tube(videos=steps)
    progress = []
    said = yt.run_write({"action": "upload", "path": f'"{video}"', "privacy": "everyone", "tags": "a, b,"}, progress.append)
    assert said.startswith('Uploaded "trip" to YouTube: https://youtu.be/abc') and "Private for now" in said
    body = service.sent[-1][2]["body"]
    assert body["status"]["privacyStatus"] == "private" and body["snippet"]["tags"] == ["a", "b"]
    assert progress == ["YouTube upload 30%", "YouTube upload 80%"]


def test_this_video_means_the_newest_one(private_files, monkeypatch):
    import os
    private_files()
    home = Path.home()
    monkeypatch.setattr(yt.Path, "home", classmethod(lambda cls: home))
    with pytest.raises(FileNotFoundError, match="Which video"):
        yt.find_video()
    for folder, name, when in (("Videos", "old.mp4", 100), ("Downloads", "new.mov", 200), ("Desktop", "notes.txt", 300)):
        (home / folder).mkdir()
        (home / folder / name).write_text("x")
        os.utime(home / folder / name, (when, when))
    assert yt.find_video().name == "new.mov"
    assert "couldn't find the video" in yt.run_write({"action": "upload", "path": "/nowhere.mp4"})


def test_youtube_sign_in_and_out(monkeypatch, tmp_path, tube):
    from google_auth_oauthlib.flow import InstalledAppFlow
    monkeypatch.setattr(yt, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(yt, "CLIENT_SECRET_PATH", tmp_path / "client.json")
    monkeypatch.setattr(yt, "TOKEN_PATH", tmp_path / "token.json")
    assert "Add your YouTube OAuth client" in yt.youtube_account({"action": "connect"})
    assert yt.status().startswith("Not set up")
    download = tmp_path / "download.json"
    download.write_text(json.dumps({"web": {"client_id": "abc"}}))
    assert "Web client" in yt.save_client_secret(str(download))
    assert yt.save_client_secret("  ") == ""
    with pytest.raises(ValueError, match="not found"):
        yt.save_client_secret("/nowhere.json")
    assert yt.status().startswith("Client saved")

    token = {"token": "t", "refresh_token": "r", "client_id": "abc", "client_secret": "s",
             "expiry": "2999-01-01T00:00:00Z"}
    flow = NS(run_local_server=lambda **k: NS(to_json=lambda: json.dumps(token)))
    monkeypatch.setattr(InstalledAppFlow, "from_client_config", lambda config, scopes: flow)
    tube()
    assert yt.youtube_account({"action": "connect"}) == "Connected to YouTube as Yuvan Builds."
    assert yt.status() == "Connected." and yt._credentials().refresh_token == "r"
    yt.disconnect()
    yt.disconnect()
    with pytest.raises(yt.NotConnected, match="isn't signed in"):
        yt._credentials()


def test_an_expired_youtube_sign_in(monkeypatch, tmp_path):
    from google.oauth2.credentials import Credentials
    monkeypatch.setattr(yt, "CLIENT_SECRET_PATH", tmp_path / "client.json")
    monkeypatch.setattr(yt, "TOKEN_PATH", tmp_path / "token.json")
    old = {"token": "old", "refresh_token": "r", "client_id": "a", "client_secret": "s", "expiry": "2020-01-01T00:00:00Z"}
    yt.save_secret_json(yt.CLIENT_SECRET_PATH, {"installed": {}})
    yt.save_secret_json(yt.TOKEN_PATH, old)

    def renew(self, request):
        self.token, self.expiry = "fresh", None
    monkeypatch.setattr(Credentials, "refresh", renew)
    assert yt._credentials().token == "fresh"
    assert yt.load_secret_json(yt.TOKEN_PATH)["token"] == "fresh"

    def refused(self, request):
        raise RuntimeError("revoked")
    monkeypatch.setattr(Credentials, "refresh", refused)
    yt.save_secret_json(yt.TOKEN_PATH, old)
    assert "sign-in has expired" in yt.youtube_account({"action": "stats"})


def test_youtube_errors_are_explained():
    from googleapiclient.errors import HttpError

    def error(reason, message="Raw message"):
        body = {"error": {"message": message, "errors": [{"reason": reason}]}}
        return yt._explain(HttpError(NS(status=403, reason="no"), json.dumps(body).encode()))
    assert "quota is used up" in error("quotaExceeded")
    assert "no YouTube channel" in error("channelNotFound")
    assert error("other") == "Raw message"


def test_youtube_never_writes_without_confirmation(tube):
    tube()
    assert yt.youtube_account({"action": "upload"}) == "That needs your confirmation on screen first."
    assert "can't do 'dance'" in yt.youtube_account({"action": "dance", "count": "x"})
    assert "Unknown" in yt.run_write({"action": "dance"}) and yt.is_write({"action": "upload"})
    for job in ({"action": "dance"}, {"action": "reply", "text": " "}):
        with pytest.raises(ValueError):
            yt.describe_write(job)


# ── Apps linked through Composio ─────────────────────────────────────────────

class Composio:
    def __init__(self, accounts=(), tools=()):
        self.pages = [NS(items=list(accounts), next_cursor=None)]
        self.found, self.ran, self.listed, self.sessions_for = list(tools), [], [], []
        self.connected_accounts = NS(list=self._list)
        self.tools = NS(get_raw_composio_tools=lambda **k: self.found, execute=self._execute,
                        get_raw_composio_tool_by_slug=lambda slug: {"slug": slug, "toolkit": {"slug": slug.split("_")[0]}})
        self.sessions = NS(create=self._session)
        self.link = "https://connect.example/1"

    def _list(self, **kwargs):
        self.listed.append(kwargs)
        return self.pages[1 if kwargs.get("cursor") else 0]

    def _execute(self, slug, **kwargs):
        self.ran.append((slug, kwargs))
        return {"successful": True, "data": {"slug": slug}}

    def _session(self, **kwargs):
        self.sessions_for.append(kwargs)
        return NS(authorize=lambda toolkit: NS(redirect_url=self.link))


def account(toolkit, user="auron-local-user", status="ACTIVE", ident="acc"):
    return {"id": ident, "toolkit": {"slug": toolkit}, "user_id": user, "status": status}


ISSUE = {"slug": "GITHUB_CREATE_AN_ISSUE", "toolkit": {"slug": "github"}, "version": "20250101"}


@pytest.fixture()
def composio(monkeypatch):
    import webbrowser

    def use(*accounts, tools=()):
        fake = Composio(accounts, tools)
        monkeypatch.setitem(sys.modules, "composio", NS(Composio=lambda api_key: fake))
        apps._client = apps._accounts_cache = None
        apps._discovered.clear()
        return fake
    for name in ("COMPOSIO_TOOLKITS", "COMPOSIO_USER_IDS", "COMPOSIO_USER_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COMPOSIO_API_KEY", "ck_secret")
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    opened = use.opened = []
    yield use
    apps._client = apps._accounts_cache = None
    apps._discovered.clear()


def test_composio_needs_a_key(composio, monkeypatch):
    monkeypatch.delenv("COMPOSIO_API_KEY")
    assert "Add COMPOSIO_API_KEY" in apps.run_composio({})


def test_linked_apps_are_listed(composio):
    composio(account("github"), account("github", "other"), account("gmail", status="EXPIRED"))
    said = apps.run_composio({"action": "status"})
    assert "- github (2 accounts)" in said and "Needs reconnecting: gmail" in said
    composio()
    assert "no app is connected yet" in apps.run_composio({})


def test_only_the_allowed_apps_and_people_count(composio, monkeypatch):
    monkeypatch.setenv("COMPOSIO_TOOLKITS", "gmail, GitHub")
    monkeypatch.setenv("COMPOSIO_USER_IDS", "b,a")
    fake = composio(account("github"), account("slack"))
    fake.pages[0].next_cursor = "more"
    fake.pages.append(NS(items=[account("gmail")], next_cursor=None))
    assert apps.connected_toolkits() == ["github", "gmail"]
    assert fake.listed[0]["user_ids"] == ["a", "b"] and fake.listed[1]["cursor"] == "more"
    apps.connected_toolkits()
    assert len(fake.listed) == 2                      # remembered for a minute
    assert "'slack' is not enabled" in apps.run_composio({"action": "connect", "toolkit": "slack"})
    assert "'slack' is not enabled" in apps.run_composio({"action": "search", "query": "x", "toolkit": "slack"})


def test_connecting_an_app_opens_its_sign_in(composio):
    fake = composio()
    assert "Name the app" in apps.run_composio({"action": "connect"})
    said = apps.run_composio({"action": "connect", "toolkit": "GitHub"})
    assert said.endswith(fake.link) and composio.opened == [fake.link]
    assert fake.sessions_for == [{"user_id": "auron-local-user", "toolkits": ["github"]}]
    fake.link = None
    assert "did not return a Connect Link" in apps.run_composio({"action": "connect", "toolkit": "github"})


def test_find_an_action_then_run_it_as_the_right_person(composio):
    fake = composio(account("github", "guest", ident="guest"), account("github", ident="mine"), tools=[ISSUE])
    run = {"action": "execute", "tool_slug": "github_create_an_issue", "arguments": '{"title": "Bug"}'}
    assert "Search for that action first" in apps.run_composio(run)
    found = json.loads(apps.run_composio({"action": "search", "query": "open an issue"}))
    assert found[0]["connected"] is True
    assert json.loads(apps.run_composio(run))["successful"] is True
    slug, sent = fake.ran[0]
    assert slug == "GITHUB_CREATE_AN_ISSUE" and sent["arguments"] == {"title": "Bug"}
    assert (sent["connected_account_id"], sent["version"]) == ("mine", "20250101")


def test_what_composio_will_not_run(composio):
    composio(tools=[ISSUE])
    assert "Describe the action" in apps.run_composio({"action": "search"})
    assert "No app is connected" in apps.run_composio({"action": "search", "query": "mail"})
    assert "exact tool slug" in apps.run_composio({"action": "execute", "tool_slug": "rm -rf"})
    apps.run_composio({"action": "search", "query": "issue", "toolkit": "github"})
    assert "must be a JSON object" in apps.run_composio(
        {"action": "execute", "tool_slug": ISSUE["slug"], "arguments": "[1]"})
    assert "Unknown Composio action" in apps.run_composio({"action": "dance"})


def test_errors_never_show_the_key(composio):
    fake = composio()

    def fail(**k):
        raise RuntimeError("401 for ck_secret")
    fake.connected_accounts.list = fail
    assert apps.run_composio({}) == "Composio error: 401 for [redacted]"
    assert apps.read_recent_gmail() == "Composio Gmail error: 401 for [redacted]"


def test_reading_recent_gmail(composio, monkeypatch):
    fake = composio()
    assert "Gmail is not connected" in apps.read_recent_gmail()
    fake = composio(account("gmail"))
    apps.read_recent_gmail(100)
    assert fake.ran[0][0] == "GMAIL_FETCH_EMAILS" and fake.ran[0][1]["arguments"]["max_results"] == 15
    assert fake.ran[0][1]["dangerously_skip_version_check"] is True
    monkeypatch.setenv("COMPOSIO_TOOLKITS", "github")
    assert "Gmail is not enabled" in apps.read_recent_gmail()


def test_tool_details_from_an_object():
    tool = NS(slug="GMAIL_SEND_EMAIL", description="Send", input_parameters={"to": {}}, toolkit={})
    details = apps._schema(tool)
    assert (details["toolkit"], details["version"], details["arguments_schema"]) == ("gmail", "latest", {"to": {}})
