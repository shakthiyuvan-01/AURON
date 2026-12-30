"""The create_office_presentation and create_spreadsheet tools."""
from __future__ import annotations

MAX_SLIDES = 25


def _count(value, default: int = 6) -> int:
    try:
        return min(max(int(value), 2), MAX_SLIDES)
    except (TypeError, ValueError):
        return default


def _plan_deck(title: str, outline: str, count: int) -> tuple[str, list[dict]]:
    """Subtitle and slides. Empty when the AI gave nothing usable."""
    from core.documents import drafting, slides

    reply = drafting.ask_json(
        f"Plan a presentation titled: {title}\n"
        + (f"What the user wants in it:\n{outline}\n" if outline else "")
        + f"\nIt needs exactly {count - 1} slides after the cover. Reply as "
        '{"subtitle": "...", "slides": [{"title": "...", "layout": "points|columns|statement|section", '
        '"points": ["..."], "notes": "what the speaker says"}]}. '
        "Give 3 to 6 points of under 16 words for points and columns, and one sentence for statement. "
        "Use columns only to compare two things.",
        system="You plan clear presentations. Use plain words, and never invent statistics or quotations.",
        max_tokens=6000)
    return str(reply.get("subtitle") or "").strip(), slides.clean_plan(reply.get("slides"), count - 1)


def _plan_from_outline(outline: str, count: int) -> list[dict]:
    """The user's outline as slides, for when no AI can be reached."""
    from core.documents import markup, slides

    plan: list[dict] = []
    for block in markup.parse(outline):
        if block.kind == "heading" or not plan:
            plan.append({"title": block.text or "Overview", "points": []})
        if block.kind != "heading":
            plan[-1]["points"] += block.items or [block.text]
    return slides.clean_plan(plan, count - 1)


def create_presentation(parameters: dict, player=None) -> str:
    p = parameters or {}
    title = str(p.get("title") or p.get("topic") or "").strip()
    if not title:
        return "What should the presentation be about?"
    outline = str(p.get("outline") or "").strip()
    count = _count(p.get("slides"))
    try:
        from core.documents import files, slides

        files.log(player, f"[Slides] Planning {count} slides about {title}...")
        subtitle, plan = _plan_deck(title, outline, count)
        note = ""
        if not plan:
            plan = _plan_from_outline(outline, count)
            note = " No AI was reachable, so it only has your outline."
        if not plan:
            return "I couldn't plan the presentation because no AI provider answered. Please try again."
        path = files.destination(title, ".pptx", p.get("output_path"))
        slides.save(path, title, subtitle, plan, slides.pick_theme(p.get("theme"), f"{title} {outline}"))
    except ImportError:
        return "Presentations need the python-pptx package. Run Setup AURON again to install it."
    except OSError as error:
        return f"I couldn't save the presentation: {error.strerror or error}."
    files.show(path)
    files.log(player, f"[Slides] Saved {path}")
    return f"I saved a presentation with {len(plan) + 1} slides as {path}.{note}"


def create_spreadsheet(parameters: dict, player=None) -> str:
    p = parameters or {}
    title = str(p.get("title") or "").strip() or "Spreadsheet"
    headers = [str(h) for h in p.get("headers") or [] if str(h).strip()] if isinstance(p.get("headers"), list) else []
    data = p.get("data") or ""
    try:
        from core.documents import drafting, files, sheets

        headers, rows = sheets.rows_from(data, headers)
        drafted = False
        if not rows and str(data).strip() not in ("", "[]", "{}"):
            files.log(player, "[Excel] Working out the table...")
            reply = drafting.ask_json(
                f"Make the table for a spreadsheet titled: {title}\nWhat the user wants in it:\n{data}\n"
                + (f"Use these columns: {', '.join(headers)}\n" if headers else "")
                + 'Reply as {"headers": ["..."], "rows": [["...", 12.5]]}. Put numbers in as numbers, without '
                "currency signs. The headers are row 1, so formulas such as =SUM(C2:C9) count from there.",
                system="You make tidy spreadsheets. Mark figures you made up by adding the word example to the header.")
            headers, rows = sheets.rows_from(reply.get("rows") or [], headers or
                                             [str(h) for h in reply.get("headers") or []])
            drafted = bool(rows)
            if not rows:
                return "I couldn't turn that into a table. Give me the rows, or try again."
        if not headers and not rows:
            return "Tell me which columns or rows the spreadsheet should have."
        path = files.destination(title, ".xlsx", p.get("output_path"))
        sheets.save(path, title, headers, rows)
    except ImportError:
        return "Spreadsheets need the openpyxl package. Run Setup AURON again to install it."
    except OSError as error:
        return f"I couldn't save the spreadsheet: {error.strerror or error}."
    files.show(path)
    files.log(player, f"[Excel] Saved {path}")
    checked = " Check the figures, because AI filled them in." if drafted else ""
    return f"I saved the spreadsheet as {path}, with {len(rows)} row{'s' if len(rows) != 1 else ''}.{checked}"
