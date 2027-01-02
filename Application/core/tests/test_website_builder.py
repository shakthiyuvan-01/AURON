"""The website builder, with a pretend AI."""
import json

import pytest

from actions import website_builder as wb

PAGE = '<!doctype html><html><head><link rel="stylesheet" href="styles.css"></head><body>{}</body></html>'


class PretendAI:
    def __init__(self, pages=("index.html",), page=PAGE.format('<a href="#top">Top</a>')):
        self.plan = json.dumps({"name": "Rose Bakery", "design": "warm", "pages": [{"file": p} for p in pages]})
        self.page, self.prompts = page, []

    def __call__(self, prompt, system):
        self.prompts.append(prompt)
        if "planning" in system:
            return f"Here you go:\n{self.plan}"
        if "Write styles.css" in prompt:
            return "```css\nbody { color: #222 }\n```"
        if "Write script.js" in prompt:
            return "```js\n'use strict'\n```"
        if "linked to files that do not exist" in prompt:
            return PAGE.format("corrected")
        return f"```html\n{self.page}\n```"


@pytest.fixture
def build(monkeypatch, tmp_path):
    monkeypatch.setattr("core.user_paths.desktop_dir", lambda: tmp_path)
    opened = []
    monkeypatch.setattr(wb, "show", lambda path: opened.append(path) or True)

    def run(ai, **args):
        monkeypatch.setattr(wb, "ask_ai", ai)
        return wb.website_builder({"description": "A bakery", **args})
    run.opened, run.desktop = opened, tmp_path
    return run


def test_a_site_is_written_and_opened(build):
    answer = build(PretendAI(("index.html", "menu.html")))
    folder = build.desktop / "AURON Projects" / "Rose Bakery"
    assert sorted(p.name for p in folder.iterdir()) == ["index.html", "menu.html", "script.js", "styles.css"]
    assert (folder / "styles.css").read_text() == "body { color: #222 }\n"
    assert build.opened == [folder / "index.html"]
    assert "2 pages" in answer and str(folder) in answer


def test_an_earlier_site_is_never_replaced(build):
    build(PretendAI(), open=False)
    first = build.desktop / "AURON Projects" / "Rose Bakery" / "index.html"
    first.write_text("mine")
    assert "(2)" in build(PretendAI(), open=False)
    assert first.read_text() == "mine"
    assert build.opened == []


def test_a_requested_folder_with_files_gets_a_new_folder_inside(build):
    (build.desktop / "work").mkdir()
    build(PretendAI(), output_dir="work")
    assert (build.desktop / "work" / "index.html").exists()
    build(PretendAI(), output_dir="work")
    assert (build.desktop / "work" / "Rose Bakery" / "index.html").exists()


def test_a_dead_link_is_corrected_once(build):
    ai = PretendAI(page=PAGE.format('<a href="shop.html">Shop</a><a href="https://example.com">x</a>'))
    answer = build(ai)
    asked = ai.prompts[-1].split("do not exist: ")[1].split(". Link only")[0]
    assert asked == "shop.html"
    assert "corrected" in (build.desktop / "AURON Projects" / "Rose Bakery" / "index.html").read_text()
    assert "nowhere" not in answer


@pytest.mark.parametrize("plan", [
    "no plan", "{}", '{"name": "x", "design": "y", "pages": [{"file": "about.html"}]}',
    '{"name": "x", "design": "y", "pages": [{"file": "index.html"}, {"file": "../up.html"}]}'])
def test_an_unusable_plan_leaves_nothing_behind(build, plan):
    ai = PretendAI()
    ai.plan = plan
    assert build(ai).startswith("I couldn't build the website")
    assert not list(build.desktop.iterdir())


def test_a_description_is_needed():
    assert "what the website is for" in wb.website_builder({})
