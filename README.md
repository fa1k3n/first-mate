<p align="center"><img src="docs/first-mate.svg" width="128" alt="First Mate"></p>

# First Mate

First Mate keeps one person's watch while they are away. It is that person's agent, not the organisation's.

## What it is for

- It watches the person's own pull requests: their checks, their conflicts, whether they are ready.
- It asks the person by comment when a decision is theirs, and acts on their answer.
- It works within the limits the person sets: how much it may decide alone, how often it looks.
- It tells the person what is left for them, first.

## What it is not

- Not a scheduler. It runs as one of the person's jobs, on any machine of theirs or as a long-running job on Bosun (fa1k3n/bosun), which knows nothing of what it does.
- Not a reviewer of its own work, and it never merges.
- Not tied to one model: the agent it runs is a setting, so a team that allows only another assistant can use it too.

## The test

A feature belongs here only if it acts for one person, across that person's work, while they are away. What a machine or a queue needs is Bosun's; the rules of the work are Watchbill's (fa1k3n/watchbill).

## Licence

Apache 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
