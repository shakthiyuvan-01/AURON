"""Builds a small static website from a description.

The AI plans the pages, then writes the shared style sheet, the script and every page.
The files go into a new folder, so an earlier site is never replaced, and the site
needs no server: index.html opens straight from the disk.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from actions.dev_agent import ProjectError, ask_ai, code_in
from core.documents.files import file_name, free_path, log, show
from core.safe_paths import inside

_MAX_PAGES = 6
_PAGE_FILE = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\.html")
_STYLE, _SCRIPT = "styles.css", "script.js"

_RULES = (
    "The site is plain HTML, CSS and JavaScript that works when index.html is opened from the disk. "
    f"Every page links {_STYLE} and {_SCRIPT}. Load nothing from the internet: no web fonts, frameworks, "
    "scripts or stock photos. Draw pictures with CSS or inline SVG. It must look finished and distinctive, "
    "fit phones and large screens, have enough contrast, and be usable with a keyboard and a screen reader. "
    "Write real text for this subject. Never invent customers, reviews, prices, addresses or phone numbers: "
    "where the user has to add a fact, write a clearly marked placeholder in square brackets."
)


@dataclass
class Site:
    name: str
    design: str                       # the look, in words, so every file follows the same one
    pages: dict[str, str]             # file name: what the page contains


# ── Planning ─────────────────────────────────────────────────────────────────

def read_plan(reply: str) -> Site:
    try:
        data = json.loads(reply[reply.find("{"):reply.rfind("}") + 1])
        pages = {str(p["file"]).strip().lower(): str(p.get("content", "")) for p in data["pages"]}
        name, design = str(data["name"]).strip(), str(data["design"]).strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ProjectError("the AI's plan could not be read") from None
    if "index.html" not in pages:
        raise ProjectError("the plan has no index.html")
    if len(pages) > _MAX_PAGES or not all(_PAGE_FILE.fullmatch(p) for p in pages):
        raise ProjectError("the plan has too many pages or an unusable page name")
    return Site(name or "Website", design, pages)


def plan_site(description: str) -> Site:
    return read_plan(ask_ai(
        f"The website:\n{description}",
        "You are a web designer planning a small static website. Reply with one JSON object and nothing else: "
        '{"name": "site name", "design": "colours as hex values, fonts from the system, layout, mood, and the '
        'CSS class names the pages share", "pages": [{"file": "index.html", "content": "sections, in order"}]}. '
        f"Use one page unless the description needs more, and never more than {_MAX_PAGES}. "
        f"Page names are lower case and end in .html. {_RULES}"))


# ── Writing ──────────────────────────────────────────────────────────────────

class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.found += [value for name, value in attrs if name in ("href", "src") and value]


def missing_links(page: str, files: set[str]) -> list[str]:
    """The site's own files that ``page`` links to but that do not exist."""
    links = _Links()
    links.feed(page)
    missing = []
    for link in links.found:
        parts = urlsplit(link)
        path = unquote(parts.path).removeprefix("./")
        if path and not parts.scheme and not parts.netloc and path not in files and link not in missing:
            missing.append(link)
    return missing


def write_site(site: Site, description: str, progress) -> dict[str, str]:
    """Every file of the site, by name."""
    outline = "\n".join(f"- {page}: {content}" for page, content in site.pages.items())
    brief = f"Website: {site.name}\n{description}\n\nDesign:\n{site.design}\n\nPages:\n{outline}"
    role = f"You write one file of a website. Reply with the complete file in a single code block. {_RULES}"

    progress("Writing the style sheet")
    files = {_STYLE: code_in(ask_ai(f"{brief}\n\nWrite {_STYLE} for all pages.", role))}
    progress("Writing the script")
    files[_SCRIPT] = code_in(ask_ai(
        f"{brief}\n\n{_STYLE}:\n{files[_STYLE]}\n\nWrite {_SCRIPT}: the menu on phones and whatever the pages "
        "need to work. It runs on every page, so check that an element exists before using it.", role))

    names = {*site.pages, _STYLE, _SCRIPT}
    for page in site.pages:
        progress(f"Writing {page}")
        request = (f"{brief}\n\n{_STYLE}:\n{files[_STYLE]}\n\n{_SCRIPT}:\n{files[_SCRIPT]}\n\n"
                   + (f"index.html, whose header and footer every page repeats:\n{files['index.html']}\n\n"
                      if "index.html" in files else "")
                   + f"Write {page}.")
        text = code_in(ask_ai(request, role))
        missing = missing_links(text, names)
        if missing:
            progress(f"Correcting links in {page}")
            text = code_in(ask_ai(f"{request}\n\nYour last version linked to files that do not exist: "
                                  f"{', '.join(missing)}. Link only to {', '.join(sorted(names))}.\n\n{text}", role))
        if "<html" not in text.lower():
            raise ProjectError(f"the AI did not write {page}")
        files[page] = text
    return files


def save_site(folder: Path, files: dict[str, str]) -> None:
    """Writes all files, or none when one of them would leave the folder."""
    targets = {inside(folder, name): text for name, text in files.items()}
    for target, text in targets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def new_folder(name: str, requested: str = "") -> Path:
    """An empty folder for the site: the requested one if it is free, else one beside or in it."""
    from core.user_paths import desktop_dir
    base = desktop_dir()
    if requested:
        folder = base / Path(requested).expanduser()
        if folder.is_dir() and any(folder.iterdir()):
            folder = free_path(folder / file_name(name, "Website"))
        elif folder.is_file():
            folder = free_path(folder)
    else:
        folder = free_path(base / "AURON Projects" / file_name(name, "Website"))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# ── The tool ─────────────────────────────────────────────────────────────────

def website_builder(parameters: dict | None = None, player=None) -> str:
    args = parameters or {}
    description = str(args.get("description") or "").strip()
    if not description:
        return "Tell me what the website is for."

    def progress(message: str) -> None:
        log(player, f"[Website] {message}")

    try:
        progress("Planning the website")
        site = plan_site(description)
        files = write_site(site, description, progress)
        folder = new_folder(site.name, str(args.get("output_dir") or "").strip().strip('"'))
        save_site(folder, files)
    except (ProjectError, ValueError, OSError) as error:
        return f"I couldn't build the website: {error}."

    pages = f"{len(site.pages)} pages" if len(site.pages) > 1 else "one page"
    answer = f"The website {site.name} is ready in {folder}, with {pages}."
    if args.get("open", True) is not False and show(folder / "index.html"):
        answer += " I opened it in your browser."
    broken = sorted({link for page in site.pages for link in missing_links(files[page], set(files))})
    if broken:
        answer += f" These links still lead nowhere: {', '.join(broken)}."
    return answer
