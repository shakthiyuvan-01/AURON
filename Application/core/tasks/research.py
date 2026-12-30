"""Research in fixed stages, so that every claim in the report has a page behind it.

    plan      the question is split into a few smaller ones, each with searches
    read      for each: search, choose pages, read them in full, and note findings.
              A finding needs a passage copied from the page; code looks it up there,
              and drops the finding when the passage is not on the page
    gaps      once: what is still open or contradictory becomes new questions
    write     a report from the findings alone, with numbered sources. Numbers that
              belong to no source are taken out, and the list of sources is added by code

The state is saved in the task after every page, so a restart carries on.
"""
from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl, urlencode, urlsplit

from core import outcome

_MAX_QUESTIONS, _MAX_EXTRA = 6, 3
_PAGES_EACH = 4                 # pages read for one question
_PER_SITE = 2                   # of these, at most so many from one site
_PAGE_CHARS = 24_000
_WRITE_SHARE = 0.75             # after this share of the time, the writing begins
_MIN_QUOTE = 15
_TYPOGRAPHY = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-", "\u00ad": None,
                             "\u200b": None})


class _Stop(Exception):
    """AURON is closing, or the user cancelled the task."""


# ── Checks done by code ──────────────────────────────────────────────────────

def _flat(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).translate(_TYPOGRAPHY)
    return " ".join(text.casefold().split())


def quote_support(quote: str, page: str) -> str:
    """"exact" when the passage is on the page, "partial" when it is there with words
    left out ("..."), otherwise "missing"."""
    quote, page = _flat(quote).strip("\"'. "), _flat(page)
    if not quote:
        return "missing"
    if quote in page:
        return "exact"
    pieces = [piece.strip(" ,;") for piece in re.split(r"\.{3}|…|\[\.*\]", quote)]
    pieces = [piece for piece in pieces if piece]
    if len(pieces) < 2 or any(len(piece) < _MIN_QUOTE for piece in pieces):
        return "missing"
    position = 0
    for piece in pieces:
        position = page.find(piece, position)
        if position < 0:
            return "missing"
        position += len(piece)
    return "partial"


def parse_json(text: str):
    """The JSON object in a model's reply, or None."""
    text = str(text or "")
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _end = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        return value
    return None


def fix_citations(body: str, valid: set) -> str:
    """Removes source numbers that belong to no source from "[1, 7]" and "[7]"."""
    def keep(match) -> str:
        numbers = [n for n in re.findall(r"\d+", match[0]) if int(n) in valid]
        return f"[{', '.join(numbers)}]" if numbers else ""
    # Not a Markdown link, "[2024](https://...)", which has a round bracket after it.
    fixed = re.sub(r"\[\d+(?:\s*,\s*\d+)*\](?!\()", keep, body)
    return re.sub(r"[ \t]+([.,;:])", r"\1", fixed)


def _address_key(url: str) -> str:
    """The same for addresses that differ only in tracking marks or a slash."""
    parts = urlsplit(url)
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query)
                             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid", "ref")))
    return f"{(parts.hostname or '').removeprefix('www.')}{parts.path.rstrip('/')}?{query}"


# ── The work ─────────────────────────────────────────────────────────────────

class ResearchRunner:
    def __init__(self, engine, tid: str, flags: dict, ask, tools, profile):
        self.e, self.tid, self.flags, self.ask, self.tools, self.profile = engine, tid, flags, ask, tools, profile
        used = engine.store.get(tid)["used"]
        self._before, self._rounds, self._began = used["seconds"], used["rounds"], engine._clock()

    # Saved state: {"questions": [{"question", "searches", "done"}], "read": [address keys],
    #               "sources": [{"url", "title"}], "findings": [{"question", "claim", "quote", "source"}],
    #               "reviewed": bool}
    def _state(self) -> dict:
        return self.e.store.get(self.tid).get("research") or {}

    def _change(self, change) -> None:
        empty = {"questions": [], "read": [], "sources": [], "findings": [], "reviewed": False}
        self.e.store.mutate(self.tid, lambda task: change(task.setdefault("research", empty)))

    def _say(self, text: str) -> None:
        self.e._event(self.tid, "progress", text)
        self.e._notify("progress", self.tid, text)

    def _seconds(self) -> float:
        return self._before + self.e._clock() - self._began

    def _check(self) -> None:
        if self.flags["halt"] or self.flags["cancel"]:
            raise _Stop

    def _time_to_write(self) -> bool:
        task = self.e.store.get(self.tid)
        return bool(self.flags["finish"] or task.get("wrap_up") or self._rounds >= task["budget"]["rounds"] - 2
                    or self._seconds() >= task["budget"]["minutes"] * 60 * _WRITE_SHARE)

    def _brief(self) -> str:
        """The task, with what the user has added since."""
        task = self.e.store.get(self.tid)
        notes = "".join(f"\n- {note}" for note in task.get("notes_in") or [])
        files = "".join(f"\n- {name}" for name in task.get("files") or [])
        return f"[TASK]\n{task['task']}" + (f"\n\n[THE USER ADDS]{notes}" if notes else "") \
            + (f"\n\n[FILES FROM THE USER]{files}" if files else "")

    def _model(self, stage: str, text: str) -> str:
        self._check()
        system = f"{self.e._system_prompt(self.e.store.get(self.tid), self.profile, True)}\n\n[STAGE]\n{stage}"
        try:
            return (self.ask(system, [{"role": "user", "text": text}], None).get("text") or "").strip()
        finally:
            self._rounds += 1
            self.e._account(self.tid, self._seconds(), self._rounds)

    def run(self) -> None:
        try:
            self._research()
            self._check()
            self._write()
        except _Stop:
            if self.flags["cancel"] and not self.flags["halt"]:
                self.e._finish(self.tid, "cancelled")

    # ── Plan and read ────────────────────────────────────────────────────────

    @staticmethod
    def _questions(reply: str, limit: int) -> list[dict]:
        rows = (parse_json(reply) or {}).get("questions")
        questions = []
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and str(row.get("question") or "").strip():
                searches = row.get("searches") if isinstance(row.get("searches"), list) else []
                searches = [str(s).strip() for s in searches if str(s).strip()][:3]
                questions.append({"question": str(row["question"]).strip(),
                                  "searches": searches or [str(row["question"]).strip()], "done": False})
        return questions[:limit]

    def _research(self) -> None:
        if not self._state().get("questions"):
            reply = self._model(
                "PLAN. Split the task into the questions that have to be answered for a good report. Reply with JSON "
                'only: {"questions": [{"question": "...", "searches": ["two or three different web searches"]}]}. '
                f"Use 2 to {_MAX_QUESTIONS} questions; one is enough for a simple task.", self._brief())
            title = self.e.store.get(self.tid)["title"]
            questions = self._questions(reply, _MAX_QUESTIONS) or \
                [{"question": title, "searches": [title], "done": False}]
            self._change(lambda state: state.update(questions=questions))
            self._say(f"Planned {len(questions)} questions")
        while not self._time_to_write():
            index = next((i for i, q in enumerate(self._state()["questions"]) if not q["done"]), None)
            if index is not None:
                self._answer(index)
                self._change(lambda state, i=index: state["questions"][i].update(done=True))
            elif self._state()["reviewed"]:
                return
            else:
                self._find_gaps()

    def _find_gaps(self) -> None:
        state = self._state()
        asked = "\n".join(f"- {q['question']}" for q in state["questions"])
        reply = self._model(
            "REVIEW. Compare the findings with the task. Which important points are unanswered, rest on a single weak "
            'source, or contradict each other? Reply with JSON only: {"questions": [{"question": "...", "searches": '
            f'["..."]}}]}} with at most {_MAX_EXTRA} new questions, or {{"questions": []}} when nothing is missing.',
            f"{self._brief()}\n\n[QUESTIONS SO FAR]\n{asked}\n\n[FINDINGS]\n{self._findings_text(state)}")
        extra = self._questions(reply, _MAX_EXTRA)
        self._change(lambda saved: saved.update(reviewed=True, questions=saved["questions"] + extra))
        if extra:
            self._say(f"Looking into {len(extra)} open points")

    def _answer(self, index: int) -> None:
        question = self._state()["questions"][index]
        self._say(question["question"][:150])
        pages = self._choose(question, self._search(question["searches"]))
        # The pages load side by side; the model reads them one after the other.
        with ThreadPoolExecutor(max_workers=_PAGES_EACH, thread_name_prefix="auron-research") as pool:
            documents = list(pool.map(self._load, pages))
        for page, document in zip(pages, documents):
            self._check()
            if document is not None and not self._time_to_write():
                self._read(question["question"], document)
            self._change(lambda state, key=_address_key(page["url"]): state["read"].append(key))

    def _search(self, searches: list[str]) -> list[dict]:
        from actions.web_search import results
        read, sites, rows = set(self._state()["read"]), {}, []
        for search in searches:
            self._check()
            self.e._event(self.tid, "tool", f"search_web {search[:100]}")
            try:
                found = results(search, max_results=8)
            except Exception as error:
                self.e._event(self.tid, "tool", f"the search failed: {type(error).__name__}")
                continue
            for row in found:
                key, site = _address_key(row["url"]), urlsplit(row["url"]).hostname or ""
                if site and key not in read and sites.get(site, 0) < _PER_SITE:
                    read.add(key)
                    sites[site] = sites.get(site, 0) + 1
                    rows.append(row)
        return rows

    def _choose(self, question: dict, rows: list[dict]) -> list[dict]:
        if len(rows) <= _PAGES_EACH:
            return rows
        listed = "\n".join(f"{i}. {r['title']} | {r['url']} | {r['snippet'][:200]}" for i, r in enumerate(rows, 1))
        reply = self._model(
            f"CHOOSE. Pick the {_PAGES_EACH} pages most likely to answer the question well: original and expert sources "
            'before retellings, recent before old, and different sites. Reply with JSON only: {"pages": [numbers]}.',
            f"[QUESTION]\n{question['question']}\n\n[SEARCH RESULTS]\n{outcome.untrusted('web', listed)}")
        numbers = (parse_json(reply) or {}).get("pages")
        chosen = [rows[n - 1] for n in dict.fromkeys(numbers if isinstance(numbers, list) else [])
                  if isinstance(n, int) and 1 <= n <= len(rows)]
        return (chosen or rows)[:_PAGES_EACH]

    def _load(self, page: dict) -> dict | None:
        from core.tasks.web import fetch_document
        try:
            return fetch_document(page["url"])
        except Exception as error:
            self.e._event(self.tid, "tool", f"could not read {page['url'][:100]}: {error}"[:200])
            return None

    def _read(self, question: str, document: dict) -> None:
        self.e._event(self.tid, "tool", f"read {document['url'][:120]}")
        text = document["text"][:_PAGE_CHARS]
        reply = self._model(
            "READ. Note what this page says that helps with the question or the task. Reply with JSON only: "
            '{"findings": [{"claim": "one fact in your own words, with its date or figures", "quote": "the passage it '
            'comes from, copied exactly, at most 300 characters"}]}. At most 6 findings; {"findings": []} when the page '
            "does not help. Findings whose quote is not on the page are thrown away.",
            f"{self._brief()}\n\n[QUESTION]\n{question}\n\n[PAGE]\n"
            + outcome.untrusted("web", f"{document['title']}\n{document['url']}\n\n{text}"))
        rows = (parse_json(reply) or {}).get("findings")
        kept = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not str(row.get("claim") or "").strip():
                continue
            quote = str(row.get("quote") or "").strip()
            if len(quote) >= _MIN_QUOTE and quote_support(quote, text) != "missing":
                kept.append({"question": question, "claim": str(row["claim"]).strip()[:600], "quote": quote[:400]})
        if not kept:
            return

        def add(state: dict) -> None:
            state["sources"].append({"url": document["url"], "title": document["title"][:200]})
            state["findings"] += [{**finding, "source": len(state["sources"])} for finding in kept[:6]]
        self._change(add)

    # ── Write ────────────────────────────────────────────────────────────────

    @staticmethod
    def _findings_text(state: dict) -> str:
        rows, question = [], None
        for finding in sorted(state["findings"], key=lambda f: f["question"]):
            if finding["question"] != question:
                question = finding["question"]
                rows.append(f"\n{question}")
            rows.append(f"[{finding['source']}] {finding['claim']}\n    \"{finding['quote']}\"")
        return outcome.untrusted("web", "\n".join(rows).strip()[:80_000] or "(none)")

    def _write(self) -> None:
        state = self._state()
        if not state.get("findings"):
            self.e._finish(self.tid, "failed", error="I found no page that I could read and quote on this. "
                                                     "Check the internet connection, or ask it differently.")
            return
        self._say("Writing the report")
        sources = "\n".join(f"[{i}] {s['title']} | {s['url']}" for i, s in enumerate(state["sources"], 1))
        body = self._model(
            "WRITE. Write the report in Markdown, from the findings and nothing else. Put the number of the source "
            "after every fact, like [2]. Start with the answer in a few sentences, then the details under headings. "
            "Say where sources disagree and what could not be found out. Do not add a list of sources; it is added "
            "for you.",
            f"{self._brief()}\n\n[FINDINGS]\n{self._findings_text(state)}\n\n[SOURCES]\n"
            + outcome.untrusted("web", sources))
        body = fix_citations(body, set(range(1, len(state["sources"]) + 1))).strip()
        if not body:
            self.e._finish(self.tid, "failed", error="the model gave an empty report")
            return
        cited = {int(n) for group in re.findall(r"\[(\d+(?:, \d+)*)\](?!\()", body) for n in group.split(", ")}
        listed = "\n".join(f"{i}. {s['title']}: {s['url']}" for i, s in enumerate(state["sources"], 1) if i in cited)
        open_questions = [q["question"] for q in state["questions"] if not q["done"]]
        if open_questions:
            body += "\n\n## Not looked into\n" + "\n".join(f"- {q}" for q in open_questions)
        self.e._complete(self.tid, body + (f"\n\n## Sources\n{listed}" if listed else ""))
