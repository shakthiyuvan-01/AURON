# Code from other projects that is still in AURON

AURON began with code from other people's assistants. That code has been replaced step by step.
A file leaves this list when it has been rewritten or removed.

## What is left

- `core/ui.py`

About 430 of its 7,100 lines are copied or closely adapted: the file drop area, the first set-up and phone pairing
panels, the clipboard panel, the meters and parts of the main window. They come from Mark-LVII by FatihMakes
([CC BY-NC 4.0](MARK-LVII-LICENSE.txt), no commercial use) and, for a few lines, from Brahma AI Lite by
titechprabhasolutions (Brahma Source-Available License). Those terms apply to these parts.

## How this was checked

In December 2026 every AURON file was compared, line by line, with all published versions of Mark-LVIII (the
repository that also held Mark-LIII, LVI and LVII), Mark-XXXIX-OR, Brahma Echo, Brahma Sol and Brahma AI Lite. Files with five
or more matching lines in a row were looked at. Short matches outside `core/ui.py` are common phrases of Python, Qt
and Windows, such as `except Exception as e:`, and names that other parts of AURON rely on.

The replacements were written from what each file has to do: its callers, tests and data formats. This was not a legal
"clean room", where the writer has never seen the original. Earlier versions, in this repository's history and in older
releases, still contain the original code under its authors' terms.
