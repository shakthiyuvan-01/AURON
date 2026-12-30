"""The create_presentation tool: a deck from a topic and a number of slides."""
from __future__ import annotations


def create_presentation(parameters=None, response=None, player=None, session_memory=None) -> str:
    from actions.office_builder import create_presentation as build

    p = parameters or {}
    try:
        slides = min(int(p.get("slides") or 6), 15)
    except (TypeError, ValueError):
        slides = 6
    return build({"title": p.get("topic"), "slides": slides}, player=player)
