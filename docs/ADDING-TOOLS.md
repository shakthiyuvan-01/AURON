# Adding a tool

A tool is something the AI in AURON (Autonomous Unified Reasoning Operating Network) can use, such as reading the weather. Each one is a Python file in `Application/actions/` that ends with a `TOOL` description.

```python
"""Tells you how long a word is."""


def word_length(parameters: dict, player=None, **_) -> str:
    word = (parameters.get("word") or "").strip()
    if not word:
        return "Which word should I measure?"
    return f"{word} has {len(word)} letters."


TOOL = {
    "name": "word_length",
    "description": "Counts the letters in a word.",
    "parameters": {
        "type": "OBJECT",
        "properties": {"word": {"type": "STRING", "description": "The word to measure"}},
        "required": ["word"],
    },
    "risk": "read",
    "handler": word_length,
}
```

## The rules

1. **Return a sentence.** The AI reads it out. Say what happened, or what went wrong and what to do about it.
2. **Never claim something you didn't check.** If a page didn't load, say so.
3. **Declare every value you use.** AURON converts what the AI sends to the declared type before your code runs (`core/tool_arguments.py`), and refuses what it can't convert.
4. **Don't write a bare `except:`.** Catch what you expect. Anything else is caught once, by AURON, which reports it and carries on.
5. **Ask before anything that can't be undone.** Use `core.confirm.request` for commands, deleting, sending and shutting down.
6. **Check `core.mouse_control.refusal()`** before typing or clicking.
7. **Say what it uses** in `core/permissions.py`: the screen, the camera, the microphone, files, messages or nothing. The user can switch each one off, and AURON then refuses the tool.
8. **Set `"risk": "read"` only if the tool changes nothing** and doesn't look at the screen, the camera or personal files. Leave it out when unsure.
9. **Don't pass keys to other programs.** Start them with `environment_without_secrets()`.

## How a call runs

The AI asks for a tool by name. `core/tool_registry.py` fits the arguments, refuses what the user switched off, runs the handler and keeps a history; failures also go to the event log. The live assistant and the background agents use the same registry. A live tool runs on a worker thread, and after 10 minutes the AI is told that the result is unknown.

## Make it available and test it

1. In `Application/core/assistant/tool_declarations.py`, import your `TOOL` and add it to `_HANDLER_TOOLS`. That is all: AURON then describes it to the AI and runs its handler.
2. Add a test in `Application/core/tests/`.
3. Run the shared checks from the `Application` folder: `python -m pytest core/tests/test_tool_contract.py core/tests/test_live_tools.py`. They fail if a declared tool has no handler, if the file is invalid, if the declaration and the file disagree, or if a wrong value could reach your code.
