# Copyright check

Checked in December 2026. This is a careful reading of the licences, not legal advice.

## The short answer

The code borrowed from other projects has been [replaced](../Application/THIRD-PARTY-CODE.md), so its non-commercial
terms no longer apply to the current version. Two cautions remain:

- Record the current version. Older releases still contain the borrowed code, under its authors' terms.
- YouTube decides about monetization itself. It says videos showing software need the rights from the software's
  publisher, and that long recordings of software in use may not be accepted
  ([YouTube Help](https://support.google.com/youtube/answer/138161)).

Keep the credits in the description: AURON grew from those projects, and saying so is honest.

## What was checked

| Item | Result | What to do |
|---|---|---|
| Sounds and music in the app | None are bundled | Use music from YouTube's Audio Library |
| AURON logo and ring HUD | No outside source recorded in the repo | Fine to show |
| 3D libraries, Leaflet | MIT and BSD | Fine to show |
| Kokoro voice | Apache-2.0 | **Use this voice in the video** |
| Microsoft Edge voice (online fallback) | Reached through an unofficial package; no clear right to use it commercially | Avoid. Choose Kokoro |
| Gemini voice | Google's terms apply | Kokoro is simpler |
| "Hey Jarvis" wake word model | Non-commercial (CC BY-NC-SA 4.0) | Leave it off |
| Map view | OpenStreetMap | Keep the credit visible |
| Earth pictures on the globe | From three-globe's examples, MIT | Fine to show |
| NASA picture-of-the-day wallpaper | Some pictures belong to photographers | Don't show it |
| Unused web bundle (`dashboard/static/assets`, about 89 MB) | Source not recorded, and AURON's Python code does not open it | Never on screen. Best removed later |
| Songs or videos played by AURON | Belong to others and can trigger Content ID claims | Don't play any |
| Iron Man, JARVIS, Marvel names or clips | Owned by others | Don't use them |
