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
- The tasks were written before the first full run, and none was dropped. One check was widened after it
  rejected a right answer ("unit_cost is not in shop.csv" in `missing-data`).
- These runs were used to find and fix faults in the team, so it has not met these tasks for the first time.
  Expect a somewhat lower score on tasks of your own.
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

Each full run is 18 tasks, three tries each, with Qwen3 4B on 4 CPUs and 60 minutes for a try.

| Run | What changed in the team | Passed | "Done", but wrong |
|---|---|---|---|
| [1](https://github.com/shakthiyuvan-01/AURON/actions/runs/52686418384) | First fixes from the smoke runs | 6 of 54 (11%) | 0 of 6 |
| [2](https://github.com/shakthiyuvan-01/AURON/actions/runs/52692755621) | Broken files sent back, impossible plan checks dropped | 8 of 54 (15%) | 1 of 9 |
| [3](https://github.com/shakthiyuvan-01/AURON/actions/runs/52721970451) | PDFs readable, one step at a time with a local model | 9 of 54 (17%) | 1 of 10 |
| [4](https://github.com/shakthiyuvan-01/AURON/actions/runs/52753341025) | A local model gets a small job whole before it is split up | 14 of 54 (26%) | 6 of 20 |
| [5](https://github.com/shakthiyuvan-01/AURON/actions/runs/52895334371) | Figures need a source, a fail needs a correction that can be true | 19 of 54 (35%) | 10 of 29 |
| [6](https://github.com/shakthiyuvan-01/AURON/actions/runs/52940975894) | Model stalls in the checker fixed in part | 21 of 54 (39%) | 9 of 30 |
| [7](https://github.com/shakthiyuvan-01/AURON/actions/runs/52995288315) | Stalls fixed | 17 of 54 (31%) | 11 of 28 |
| [8](https://github.com/shakthiyuvan-01/AURON/actions/runs/53089001297) | Table tools that compare and rank rows, disputes settled by two fresh readings | 31 of 54 (57%) | 9 of 40 |
| [9](https://github.com/shakthiyuvan-01/AURON/actions/runs/53129295458) | Programs are run before they pass, a coding agent, rejected files set aside | 36 of 54 (67%) | 5 of 41 |
| [10](https://github.com/shakthiyuvan-01/AURON/actions/runs/53138802602) | Same, and the agent sees which lines a wrong result went through | 37 of 54 (69%) | 5 of 42 |
| [11](https://github.com/shakthiyuvan-01/AURON/actions/runs/53171861214) | A program that gave everything its checker expected cannot be rejected without a call that fails | 40 of 54 (74%) | 2 of 42 |

Run 4 finished more tasks than run 3, but its "done" is wrong more often: it was right 14 times out of 20.
Run 3 is scored with the widened check, which changed one result; its log shows 8. The others are the same
either way. In 13 of the 34 unfinished tries the saved files were right, but the team's checker did not
accept them before it had to stop. Runs 1 to 4 are from before the background tasks were rewritten in
[#83](https://github.com/shakthiyuvan-01/AURON/pull/83); the rules the team works by are the same.

Runs 5 to 7 differ by no more than chance can explain. In run 8 the `planted-error` task got worse: a rejected
file stayed in the folder and was taken for the work of the next plan. That is fixed since.

Runs 9 and 10 differ by no more than chance can explain. Coding is still the weak spot: 1 of 9 tries passed in
run 9 and 2 of 9 in run 10. `expense-audit` and `action-items` passed in neither.

In run 11 `action-items` passed all three tries, and `find-the-mismatch` none. Coding passed 3 of 9. One of those
done was a wrong program: its value and the checker's were both wrong, and its own looked more likely. That is
fixed since.

The published results, with every run, are in [results/](results). `python evals/report.py` turns
`results.jsonl` files into the tables, and with `--publish` it writes them here and in the main README.
