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
| [hooks/context_guard.py](hooks/context_guard.py) | Claude Code hook: reminds the agent to save its state when the context gets large |
| [examples/task.md](examples/task.md) | A task file |
| [examples/review.md](examples/review.md) | What a useful review looks like |
| [tests/](tests/) | Tests for the runner and the hook, with a fake agent, no API calls |

## Use it

You need macOS or Linux, git, bash and Python 3.9 or newer. Real runs also need the Codex CLI, already signed in. The tests do not.

Copy `bin/run-agent.sh` and `RULES.md` to your own repo, keep the same layout, and add `logs/` to `.gitignore`. Commit that, then write a task file. The task in `examples/` is for a made-up app, so it shows the format but will not run here.

```bash
git worktree add ../my-task -b my-task
bin/run-agent.sh my-task ../my-task my-task.md write
bin/run-agent.sh my-task-review ../my-task my-task.md review
```

Run the tests:

```bash
python3 -m unittest discover -s tests
```

The hook warns from 320,000 tokens, because my sessions compact at 350,000. If yours compact earlier, set `CONTEXT_GUARD_WARN` lower, for example 170000 for a 200,000 window. It reads the end of the transcript, so it is a reminder, not a guarantee.

Add this to `~/.claude/settings.json` and change the path:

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
- **Long chats lose details.** So I ask the agent to write the current step and open questions to project files before compaction. After it the agent reads them again, and the files win over the summary.
- **Heavy checks need a limit too.** Twelve agents running a type check at the same time will stop a laptop. In my private setup they wait in one queue.

## Limits

The sandbox and the rules lower the risk, they do not remove it. Git hooks in your repo still run on the runner's commit. An agent can still misread the task, and a reviewer can miss a bug. That is why a person approves every release.
