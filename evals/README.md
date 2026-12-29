# Trip evals

Tests check the code. These check whether a trip is a good answer to what was asked.

```
uv run python -m evals fast                        # saved trips, no AI or keys; also in pytest and GitHub
uv run python -m evals quick                       # real AI, recorded maps/weather/search: reading and route
uv run python -m evals quick --plan ne-hinglish    # the whole trip for one case (about 7 AI calls)
uv run python -m evals quick --plan --held-back --repeat 3 --label new --against before   # before a deploy
uv run python -m evals report new --against before          # the same report again, no AI
```

## Same request, several times

AI answers differ, so one good trip proves little. `--repeat 3` makes each trip three times: **pass** is 3 of 3, **unsteady** is 1 or 2, **fail** is 0. A release needs every hard limit kept every time.

- The live site uses the same free daily AI limits. When they are used up, its visitors get no AI either. So a run stops when the evals made `--max-calls` (150) AI calls in the last 24 hours, over all commands. Raise it only when the site can do without.
- A trip cut short by a limit is not counted. Give the same command again to go on where it stopped.
- A run holds one version of the app. After a change, use a new `--label`, or `--fresh` to start over.

## Is it a good trip? People first, then an AI judge

```
uv run python -m evals pick new --set first        # 40 mixed finished trips, fixed from then on
uv run python -m evals score --set first           # the scoring page: http://127.0.0.1:8765
uv run python -m evals score --set first --who second   # another person scores 10 of the same trips
uv run python -m evals judge --set first           # the AI judge on the 20 tuning trips
uv run python -m evals judge --set first --check   # once, on the other 20: can it be trusted?
uv run python -m evals judge new                   # judge scores for a run, shown in its report
```

- Four questions, 1 to 5, each with a one-line reason (`shown.py`). The page doesn't show the case, the checks or any judge score.
- Tune `judge.md` on the 20 tuning trips only. Held-back cases are always in the other 20.
- The judge counts as trusted when it is within 1 point on 80% of scores and catches most trips a person gave 1 or 2. A change to the judge's model, instructions or questions needs a new check.
- The judge is a model that didn't write the trips. Its score only warns. It never stops a release, and never makes up for a broken hard limit.
- Scores are in `scored/`, on this machine only. Nothing backs them up.

## What is where

- `cases/` what people ask, and the limits a good answer keeps. There is never one right trip.
- `checks.py` what code can settle. A broken *hard* limit fails the trip, whatever else is good. The earliest stage that was wrong gets the blame.
- A case can also name what is closed then (`shut`), a name to search for (`look_up`) and a chat message on the finished trip (`then`). See `spiti-january`, with `--plan`: it checks that nothing closed is offered, that the summary and the chat agree with the total, that web pages are about the trip, and that the 3D view draws the plan's own stops.
- A `refuse` case has no good trip. It always runs to the end, because the app refuses there: the plan must be marked as not possible, say why, and suggest something else. `goa-drive-fits` and `leh-fly-then-car` check the other side: a trip that can be done is not refused.
- `golden/` finished trips with known faults. The checks must keep finding exactly those.
- `runs/` and the recorded world (`data/eval_world.db`) stay on your machine: some map providers don't allow republishing.
- Compare with an older version: `git worktree add ../old <commit>`, then `quick --label before --app ../old`.

Held-back cases are for judging, not for tuning: don't adjust a prompt to fix one.
