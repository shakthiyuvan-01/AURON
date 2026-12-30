"""The parts AURON's assistant is built from.

``core/main.py`` starts the app and joins these into one ``JarvisLive`` object:

    context            paths, the Gemini key and how the user is addressed
    tool_declarations  what each tool is called and which arguments it takes
    speech             everything AURON says aloud
    listening          the microphone, transcription and barge-in
    chat               a message in, an answer out, through the AI providers
    background         work nobody asked for just now: greeting, alerts, check-ins

Each part is a class that ``JarvisLive`` inherits from. A part may use its own
methods, plus the ones listed under "Needs" in its docstring, which another
part provides. No part imports another part or ``core.main``
(core/tests/test_assistant_parts.py checks both).
"""
