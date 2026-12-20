# Trip evals

Tests check the code. These check whether a trip is a good answer to what was asked.

```
uv run python -m evals fast                        # saved trips, no AI or keys; also in pytest and GitHub
uv run python -m evals quick                       # real AI, recorded maps/weather/search: reading and route
uv run python -m evals quick --plan ne-hinglish    # the whole trip for one case (about 7 AI calls)
uv run python -m evals quick --held-back --against before   # before a deploy
```

- `cases/` what people ask, and the limits a good answer keeps. There is never one right trip.
- `checks.py` what code can settle. A broken *hard* limit fails the trip, whatever else is good. The earliest stage that was wrong gets the blame.
- `golden/` finished trips with known faults. The checks must keep finding exactly those.
- `runs/` and the recorded world (`data/eval_world.db`) stay on your machine: some map providers don't allow republishing.
- Compare with an older version: `git worktree add ../old <commit>`, then `quick --label before --app ../old`.

Held-back cases are for judging, not for tuning: don't adjust a prompt to fix one.
