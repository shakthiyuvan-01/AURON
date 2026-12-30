# Code from other projects

AURON began with code from other people's assistants: the Mark series by FatihMakes, and Brahma Echo, Brahma Sol and
Brahma AI Lite by titechprabhasolutions. In December 2026 that code was rewritten or removed, file by file. The list on
this page held 63 files once, and is now empty.

## How this was checked

Every AURON file was compared, line by line, with all published versions of Mark-LVIII (the repository that also held
Mark-LIII, LVI and LVII), Mark-XXXIX-OR, Brahma Echo, Brahma Sol and Brahma AI Lite. Files with five or more matching
lines in a row were looked at. The matches that remain are common phrases of Python, Qt and Windows, such as
`except Exception as e:`, and names that other parts of AURON rely on.

## What this does not say

- The new code was written from what each file has to do: its callers, tests and data formats. This was not a legal
  "clean room", where the writer has never seen the original.
- Earlier versions, in this repository's history and in older releases, still contain the original code. It stays under
  its authors' terms there, and the licence of AURON does not cover it.
- Some ideas and features were first seen in those projects. [NOTICE.md](../NOTICE.md) credits them.

If you find code here that is yours and not credited, please open an issue and it will be credited or removed.
