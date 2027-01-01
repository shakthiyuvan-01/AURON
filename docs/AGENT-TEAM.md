# The agent team

AURON (Autonomous Unified Reasoning Operating Network) can hand a task to a small team instead of a
single agent. A **lead** plans it, **specialists** do the steps, and a **checker** that did none of
the work confirms each result. Code, not a prompt, decides what counts as done.

![Replay of a real run: the analyst says it is done without saving the report, code sends it back, the second attempt saves it, and the checker confirms the figures](images/agent-team/real-run.gif)

*A replay of a real run, 15 times faster. The model is Qwen3 4B on a 4-core computer with no cloud AI.
At 02:31 the analyst reported back without saving the file. Code noticed and sent it back, and the
second attempt was checked and passed.*

```mermaid
flowchart TD
    U([Your task]) --> P[Lead<br/>plans the steps]
    P --> V{Plan valid?<br/>checked by code}
    V -- "no, with reasons" --> P
    V -- yes --> S[Specialists<br/>up to 2 steps at once]
    S --> C{Step's checks<br/>run by code}
    C -- fail --> R{Tries left?}
    C -- pass --> K{Checker<br/>opens files, redoes the sums}
    K -- fail --> R
    R -- yes, with reasons --> S
    R -- no --> L{Replans left?}
    L -- yes --> P
    L -- no --> F([Ends as not finished<br/>checked parts are kept])
    K -- "pass, with evidence" --> N{More steps?}
    N -- yes --> S
    N -- no --> W{Whole task<br/>checked again}
    W -- gaps --> L
    W -- pass --> D([Report, with how<br/>each part was checked])
```

With a model on your own computer two things differ. Steps run one at a time, because the model
answers one question at a time. And a job on your files that asks for one file at most is first given to
one specialist whole, because small models split such work into steps that cannot pass on their own. It is
checked in the same way, and the lead plans it after all when it keeps failing.

## Try it

```
python Application/tools/try_agent_team.py
python Application/tools/try_agent_team.py "Compare the two price lists" --file a.csv --file b.csv
python Application/tools/try_agent_team.py --inject-error
```

The last one spoils the first file an agent saves, so you can see whether the checker notices. The
script uses the AI providers AURON is set up with and works in a new folder of its own.

![Replay of a real run in which a wrong total was planted in the saved report: the checker works the total out again, sends the report back, and the corrected one passes](images/agent-team/planted-error.gif)

*A replay of a real run with `--inject-error`, 13 times faster. The script changed the total from 21780
to 22780 as the report was saved. The checker was not told. It worked the total out from the original
data, sent the report back, and passed the corrected one.*

In the app, complex requests with several parts go to the team, or ask for it: *"Give this to the
team: ..."*. You can ask how it is going, add an instruction, or stop it and keep what is finished.

## How often it is right

[evals/](../evals/README.md) runs the team on 18 tasks and checks the results with code, not with AI. You
can run it yourself with a local model and no API key.

## What code decides

| Rule | Why |
|---|---|
| A plan must name real agents and have no circular steps. Checks code cannot run are left out. | A model's plan is a proposal. |
| A plan's check may not ask for a figure, phrase or length that is not in the task, or for your own file to be saved again. | A lead tends to guess the answer, and correct work would fail. |
| A step that ends with a file missing, or a figure from nowhere, is told so at once. | The agent still has everything in front of it, so this costs far less than a new attempt. |
| Every amount, percentage, decimal and number from 100 must be in your files or follow from a calculation. | A model that adds up in its head can be wrong, and so can the checker reading it. |
| A pass needs a quote, and the quote must be found in what the checker itself opened. | A checker can also be careless. |
| A pass that quotes a figure the work does not have is looked at again. | A checker sees what it expects: "Total: 21780" in a report that says 22780. |
| A fail must name the wrong passage and what belongs there. If the passage is not in the work, or both are the same, the checker looks once more. | In a recorded benchmark, half of the checker's fails were given to work that was right. |
| A passage the checker calls wrong is compared with its correction in two fresh readings of the data, which are not told whose text is whose. It is cleared only if it holds up in both, with the two texts in either order. Work with nothing else against it then passes. For a program its runs decide instead. | In recorded runs the checker rejected right work for its wording, or because it misread a figure. |
| The checker is shown every file a step saved, and must open the ones too long to show. | A sum can be right and the file wrong. |
| A saved `.py` or `.json` file that does not parse is sent back. | A checker reads past a missing quote. |
| A Python program must have been run by the agent that wrote it since it was last saved, and by the checker before it can pass. One that stops with an error as soon as it is loaded is sent back. When the agent saves it again, code repeats the last run. | In a recorded benchmark every one of nine programs was wrong. Agents and checkers had only read them. |
| Each call is written with what the task says it should give: `total(2, 50) == 80`. | Shown only `90.0`, a small model called it right. |
| A result that was not expected comes with the lines of the program that the call went through. | An agent saw the wrong result five times and not that its second condition was never reached. |
| A checker that tried at least four calls, and got what it expected from each, can only reject the program with a call that gives something else. This does not hold when the program does the same as the user's original on all of them. | In 13 of 38 recorded checks the checker rejected a program that had just given everything it expected. Ten were right, and the other three did the same as the original. |
| A value the checker did not expect is worked out once more by a reader who sees neither the program's value nor the checker's. | Small checkers get one of ten sums wrong, and rejected right programs for it. |
| A run also shows what the user's original program gives for the same calls. | Checkers read the original and took its mistake for one in the corrected program. |
| Docstring quotes and line breaks that went wrong in a tool call are mended, if the program then parses. A program the agent wrote in its answer and not in the file is saved. | Small models lose count of the quotes they have to escape. |
| A file that never passed a check is moved to `rejected/` before a new plan is made. | The wrong report of a dropped step once stood in for the work of the next one. |
| No step can change a file that belongs to a finished or running step. | Checked work stays as it was checked. |
| A summary with a figure that is in none of the checked results is rejected. | Models slip when they rewrite. |
| Sums come from `table_query` and `calculate`, never from the model. So do the rows that meet a condition, and which group is highest. | Models are poor at arithmetic, and miss rows when they compare them by eye. |
| An agent works a correction out again before it follows it. Mistakes that code found are not open to question. | The checker can be wrong: one had a right report changed to name the wrong region. |
| Running out of time, tries or plans ends the task as **failed**. | Unfinished work is never called done. |

Limits: 6 steps in a plan, 3 tries for each step, 2 replans, 20 minutes and 90 AI calls for each task.

## The agents

Each agent is a Markdown file in `Application/agents/`: a short header, then instructions.

| Agent | Does | Tools |
|---|---|---|
| `team` | Plans, replans and writes the final answer | None while planning |
| `analyst` | Works from your files | Read, query tables, calculate, notes, save |
| `coder` | Writes and corrects Python programs, and runs them | Read, save, run Python, calculate, notes |
| `general` | Drafts, organises, prepares files | Web, read, calculate, notes, save |
| `researcher` | Reads sources on the web | Web, files |
| `verifier` | Checks the others | Read, query tables, calculate, run Python. It cannot write. |

To add a specialist, add a file like this. The lead sees its description and starts using it.

```
---
name: translator
title: Translator
description: Translates documents and keeps their layout.
tools: read_file, write_file
---
Translate the whole document. Keep names, numbers and headings as they are.
```

## The tool registry

Every tool call made by a background agent goes through `Application/core/tool_registry.py`. It checks
the arguments, applies a timeout, retries only tools that change nothing, and writes a line to the
task's `tool_log.jsonl`, with secrets hidden. The live voice tools use the same registry, but ask for
approval themselves, on screen (`core/assistant/live_tools.py`).

| Risk | Means | Runs |
|---|---|---|
| `read` | Changes nothing | Always |
| `workspace` | Writes inside the task's own folder | Always |
| `act` | Reaches the computer or the outside world | Only with approval |

A tool that does not state its risk counts as `act`. Background agents have no way to give approval, so
they cannot control the computer, send messages or run commands, whatever a web page or file tells them.

## Running the programs it writes

`run_python` is marked `read`, so it runs without asking, and the program gets nothing it could do harm with:

- a process and an empty folder of its own, without your environment or keys;
- only modules that compute, such as `re`, `math`, `json` and `datetime`. Files, the network, other programs
  and installed packages are refused. An audit hook in Python refuses them again at the moment of use;
- 10 seconds, 400 MB of memory and 20,000 characters of output.

The limits are set inside Python, not by the operating system. They stop what a program does through Python, not
one that exploits a flaw in Python itself. A program that needs files or packages cannot be tried this way. The
agent and the checker are told so, and that alone does not count against it: such a program is only read.

## After a restart

The plan, each step's state and every agent's conversation are saved as they change. If AURON closes
in the middle, the task carries on from the step it was in. If the AI's quota runs out, the task waits
and then continues.

## Where the code is

| File | Holds |
|---|---|
| `core/tasks/orchestrator.py` | The team: plan, do, check, repair, report |
| `core/tasks/plan.py` | Plan validation and the checks code runs |
| `core/tasks/program.py`, `program_child.py` | Running a program an agent wrote, in a locked-down process |
| `core/tasks/evidence.py` | Where a figure came from, and which objections can be true |
| `core/tasks/engine.py` | Scheduling, budgets, saving and resuming, for every background task |
| `core/tasks/tools.py`, `core/tasks/data.py` | The agents' tools, and exact arithmetic on tables |
| `core/tests/test_agent_team.py` | End-to-end tests; only the AI model is replaced |
| `core/tests/test_evidence.py` | Which figures have a source, and which corrections stand |
| `core/tests/test_tool_registry.py` | Arguments, permissions, timeouts, logging |

## Limits today

- The checker is an AI model too. It can miss mistakes that neither the code checks nor a sum reveals.
- A figure with a source can still be the wrong one, such as January's total on February's line. Small whole
  numbers are not traced, and neither are figures in program files or in a text drafted without any data.
- A team makes more AI calls than a single agent, so it uses more of your quota.
