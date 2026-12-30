"""The create_pdf tool."""
from __future__ import annotations


def create_pdf(parameters: dict, player=None) -> str:
    p = parameters or {}
    title = str(p.get("title") or "").strip() or "Untitled document"
    text = str(p.get("content") or "").strip()
    try:
        from core.documents import drafting, files, markup, pdf

        note = ""
        if not drafting.is_finished_text(text):
            files.log(player, "[PDF] Writing the text...")
            try:
                text = drafting.write("a clear, well organised document", title, text)
            except drafting.DraftFailed as error:
                if not text:
                    return f"I couldn't write the PDF: {error}"
                note = " No AI was reachable, so it only has the text you gave me."
        path = files.destination(title, ".pdf", p.get("output_path"))
        pdf.save(path, title, markup.parse(text), str(p.get("author") or ""))
    except ImportError:
        return "PDF files need the reportlab package. Run Setup AURON again to install it."
    except OSError as error:
        return f"I couldn't save the PDF: {error.strerror or error}."
    files.show(path)
    files.log(player, f"[PDF] Saved {path}")
    return f"I saved the PDF as {path}.{note}"
