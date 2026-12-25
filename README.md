# How I build with agents

This is a small, cleaned-up version of the setup I use every day for client work. Claude Code plans and splits the work. Codex agents write the code and review it. I set the rules and decide what ships.

From Dec 4 to Dec 25, 2026 my private runner logged 1,273 write runs and 1,211 review runs. Client code, names, accounts and project rules are not in this repo. The runner here is simpler than the private one, and the review example is rewritten without client details.

## The loop

1. I agree on the goal with the person who needs it.
2. Claude Code writes a task file: goal, files in scope, checks to run, what done looks like.
3. Each task gets its own git worktree and branch, so parallel agents do not touch the same files.
4. A write agent does the task in a workspace-only sandbox. The runner makes the commit, not the agent.
5. A review agent reads the commit in a read-only sandbox. It gets the task and the code, not the writer's opinion of its own work.
6. MUST findings go back to a write agent. Then another review.
7. I read the result and release it. No agent can release to production.

## What is here

| Path | What it does |
|---|---|
| [RULES.md](RULES.md) | Rules every agent gets with every task |
| [bin/run-agent.sh](bin/run-agent.sh) | Runs one write or review agent in a worktree, with a limit on parallel runs |
| [hooks/context_guard.py](hooks/context_guard.py) | Claude Code hook: tells the agent to save its state before the context is compacted |
| [examples/task.md](examples/task.md) | A task file |
| [examples/review.md](examples/review.md) | What a useful review looks like |
| [tests/](tests/) | Tests for the runner and the hook, with a fake agent, no API calls |

## Try it

You need git, bash, Python 3 and the Codex CLI, already signed in.

```bash
git worktree add ../my-task -b my-task
bin/run-agent.sh my-task ../my-task examples/task.md write
bin/run-agent.sh my-task-review ../my-task examples/task.md review
```

The task file in `examples/` is for a made-up app. Write your own for a real repo.

Run the tests:

```bash
python3 -m unittest discover -s tests
```

To use the hook, add this to `~/.claude/settings.json` and change the path:

```json
{
  "hooks": {
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "python3 /path/to/hooks/context_guard.py"}]}],
    "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 /path/to/hooks/context_guard.py"}]}],
    "SessionStart": [{"matcher": "compact", "hooks": [{"type": "command", "command": "python3 /path/to/hooks/context_guard.py"}]}]
  }
}
```

## What I learned

- **A green check is not proof.** An agent can make types pass with a cast, or write a test that never fails. So a behavior change needs a test that fails on the old code, and the report has to say why it fails there.
- **Reviewers need a format.** "Looks good" is useless. Each finding has a place in the code, a way to reproduce it and a way to fix it.
- **Long chats lose details.** Before compaction the agent writes the current step and open questions to project files. After compaction it reads them again, and the files win over the summary.
- **Heavy checks need a limit too.** Twelve agents running a type check at the same time will stop a laptop. In my private setup they wait in one queue.

## Limits

The sandbox and the rules lower the risk, they do not remove it. An agent can still misread the task, and a reviewer can miss a bug. That is why a person approves every release.
