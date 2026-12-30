# Credits and third-party notices

**AURON (Autonomous Unified Reasoning Operating Network) was created by Yuvan** ([shakthiyuvan01-create](https://github.com/shakthiyuvan01-create)).
Copyright (c) 2026 Yuvan for Yuvan's own work. See [LICENSE](LICENSE).

AURON also contains code by other people. That code belongs to its authors, and this
page credits them. Please keep this file with any copy of AURON.

## Projects AURON grew from

| Project | Author | Terms | What AURON has from it |
|---|---|---|---|
| Mark series (Mark-LIII, LVI "ULTRON" and LVII) | FatihMakes ([GitHub](https://github.com/FatihMakes), [YouTube](https://www.youtube.com/@FatihMakes)) | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) | Many first ideas. Its code was replaced |
| Brahma Echo, Brahma Sol, Brahma AI Lite | titechprabhasolutions | Brahma Source-Available License; Brahma Sol: GPL-3.0 | First ideas for the document tools and the smart home. Its code was replaced |
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) | Nous Research | MIT, copy below | The design of the notes AURON keeps: `core/memory/memory_engine.py`, `memory_tool.py`, `session_search.py`, `threat_patterns.py` and `core/services/curator.py` |

[Application/THIRD-PARTY-CODE.md](Application/THIRD-PARTY-CODE.md) says how this was checked. Older releases and this
repository's history still contain the original code, under its authors' terms. AURON is not endorsed by any of these authors.

<details>
<summary>Licence of Hermes Agent</summary>

MIT License

Copyright (c) 2025 Nous Research

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

</details>

## Bundled libraries

| Component | Where | Licence |
|---|---|---|
| three.js, with its controls, loaders and exporters | `assets/globe`, `assets/studio` | MIT |
| Leaflet 1.9.4 | `assets/globe/leaflet.js` | BSD-2-Clause |
| fflate 0.6.9 | `assets/studio/fflate.min.js` | MIT |
| CryptoJS | `dashboard/static/crypto-js.min.js` | MIT |
| Knowledge Galaxy vendor bundle (includes three.js) | `assets/galaxy/galaxy-vendor.js` | MIT |
| Earth textures `earth-night.jpg`, `earth-topology.png` | `assets/globe` | MIT, from the examples of [three-globe](https://github.com/vasturiano/three-globe) by Vasco Asturiano (identical files) |

## Voices, models and services

| Component | Notes |
|---|---|
| Kokoro-82M (offline voice) | Apache-2.0 |
| Map data | (c) [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) |
| Google Gemini, Xkiro, Ollama, Qwen, Microsoft Edge voices | Services and models of their owners, used under their own terms |

Python packages are listed in `Application/requirements.txt`, each under its own licence.

AURON was developed with AI coding tools (Claude Code), as the commit history shows.
