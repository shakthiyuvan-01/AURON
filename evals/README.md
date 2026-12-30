# Agent evals

Eighteen real tasks for [AURON's agent team](../docs/AGENT-TEAM.md), with a program that runs them and
fixed rules that decide which ones it got right. Use it to check what we claim about the team, or to see
what a change to it does.

## Run it

You need Python 3.11 or newer and [Ollama](https://ollama.com). No API key and no graphics card.

```
ollama pull qwen3:4b-instruct
pip install -r evals/requirements.txt
python evals/run.py --smoke
```

That is three tasks. Without `--smoke` it runs all of them, and `--trials 3` runs each one three times.
`--list` shows them. With another model: `--model qwen3:8b`, or `--provider gemini` with your key in
`Application/.env`. On a computer without a graphics card, allow several minutes for each task.

To run everything on GitHub's computers, fork the repository and use *Actions > Agent evals > Run workflow*.

> Tasks marked `code` run a program the model wrote, in a separate process but not in a sandbox. Use a
> container or a spare machine if that worries you.

## What counts as a pass

A run passes when **both** are true:

1. The team itself says the task is done.
2. Every check in the task's `task.json` holds for the files it saved.

The checks are code ([graders.py](graders.py)). No AI judges anything, and the team never sees them. A run
that ends in an error, or out of time, is a fail.

We also count **"done", but wrong**: runs where the team's own checker passed work that our checks reject.
That is the number to look at if you want to know how far its "done" can be trusted.

## What is measured, and what is not

- The team is the one that ships: same planner, agents, checker, tools and limits, except time. The
  app gives a task 20 minutes, and so does `run.py` by default. The published runs allow 60, because
  GitHub's computers have no graphics card and write only about 6 tokens a second. The
  results also say how many passed within 20 minutes.
- **The web is switched off**, so results do not change with what is online. The researcher agent, which
  only works on the web, is therefore not measured.
- `planted-error` changes a figure in the first file an agent saves. It passes only if the team notices
  and corrects it.
- The tasks were written before the first full run. None was dropped or made easier because it failed. The three smoke tasks have been used to find and fix faults in the team, so they
  are not new to it in the way the other fifteen are.
- Models are not deterministic, so expect a few points of difference between runs. Eighteen tasks are
  enough to notice a real change, not to rank models that are close.
- Tokens are counted for Ollama only.

## On pull requests

Every pull request runs the graders' tests and the three smoke tasks with the real model. A crash or a
hang fails the check. A wrong answer is reported but does not, because a model this small gets some
wrong whatever the change is.

## The tasks

Each folder in [tasks/](tasks) is one task:

| Part | Holds |
|---|---|
| `task.json` | What the team is asked, and the checks |
| `inputs/` | The files it gets |
| `reference/` | A correct solution. The tests make sure it passes |
| `wrong/` | Plausible mistakes. The tests make sure each one fails |
| `hidden/` | For code tasks, the test that is run on the result |

To add one, copy a folder, change it, and run `python -m pytest evals/test_evals.py`.

## Results

The published results, with every run, are in [results/](results). `python evals/report.py` turns
`results.jsonl` files into the tables, and with `--publish` it writes them here and in the main README.
