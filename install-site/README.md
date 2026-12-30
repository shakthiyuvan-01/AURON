# AURON install guide website

A friendly, step-by-step website that shows anyone (even total beginners) how to install
[AURON](https://github.com/shakthiyuvan01-create/AURON) on a Windows PC.

> **This is the installation guide, not AURON itself.** AURON is a desktop app that runs on your Windows PC.
> The website this folder becomes is only HTML, CSS and JavaScript. No part of the AI runs on Render or on any
> other host, so a working website says nothing about whether the AI works.

The public guide at https://auron-07vg.onrender.com is published from a separate repository,
[auron-install-site](https://github.com/shakthiyuvan01-create/auron-install-site). Changes here don't reach it.

Plain static site: `index.html`, `styles.css`, `app.js` and an `assets/` folder. No framework, no build step.

## Deploy to Render (one click)

1. Push this repo to GitHub (branch `main`).
2. Open https://dashboard.render.com and sign in with GitHub.
3. Click **New → Blueprint**, pick this repository, click **Apply**.
4. Done. The guide goes live at the `*.onrender.com` address shown in the dashboard.

Render reads `render.yaml` and redeploys every time you push to `main`.

**Without the Blueprint:** New → **Static Site** → pick this repo → Build Command `echo ok`, Publish Directory `./` → Create.

## Preview on your PC

```
python -m http.server 8080
```

Then open http://localhost:8080. You can also just double-click `index.html`.

## Edit the content

| What you want to change | Where |
| --- | --- |
| Any step's text, links or commands | `index.html`. Each step is a `<section class="step" id="step-N">` |
| Colours, fonts, spacing | `styles.css` (colours are at the top, in `:root`) |
| Copy buttons, progress bar, dark/light toggle | `app.js` |
| Logo and icon | `assets/auron.png`, `assets/favicon.png` |
| Step pictures | `assets/steps/*.svg` |

Every grey command box (`<pre><code>…</code></pre>`) gets a **Copy** button automatically.
If you add or remove a step, keep the `<input type="checkbox" data-done="N">` at the end of the step so the progress bar counts it.

### Swap a picture for a real screenshot

The step pictures are clean drawings (SVG mockups), so the site looks complete out of the box.
To use a real screenshot instead, save it as a PNG in `assets/steps/` and change the `src` in `index.html`,
e.g. `assets/steps/gemini-key.svg` → `assets/steps/gemini-key.png`.
The first-run setup pictures (`onboarding-step1..5.png`) are already real screenshots of AURON.
Screenshots worth capturing for the rest (blur any API keys first):

| File | Screenshot |
| --- | --- |
| `python-installer` | Python 3.11 installer first screen, "Add python.exe to PATH" ticked |
| `github-download` | AURON GitHub page with the Code menu open |
| `extract-zip` | Right-click menu on the ZIP showing "Extract All" |
| `pip-install` | The `Setup AURON.bat` window showing "Setup finished!" |
| `gemini-key` | aistudio.google.com/apikey with "Create API key" |
| `xkiro-key` | xKiro dashboard API Keys page |
| `ollama-pull` | PowerShell after `ollama pull qwen3:4b-instruct` |
| `launch-auron` | AURON folder with "Launch AURON" selected |

