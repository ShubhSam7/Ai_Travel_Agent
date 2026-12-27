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
- A case can also name what is closed then (`shut`), a name to search for (`look_up`) and a chat message on the finished trip (`then`). See `spiti-january`, with `--plan`: it checks that nothing closed is offered, that the summary and the chat agree with the total, that web pages are about the trip, and that the 3D view draws the plan's own stops.
- A `refuse` case has no good trip. It always runs to the end, because the app refuses there: the plan must be marked as not possible, say why, and suggest something else. `goa-drive-fits` and `leh-fly-then-car` check the other side: a trip that can be done is not refused.
- `golden/` finished trips with known faults. The checks must keep finding exactly those.
- `runs/` and the recorded world (`data/eval_world.db`) stay on your machine: some map providers don't allow republishing.
- Compare with an older version: `git worktree add ../old <commit>`, then `quick --label before --app ../old`.

Held-back cases are for judging, not for tuning: don't adjust a prompt to fix one.
