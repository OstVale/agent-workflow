# Rules for every agent run

You work in a separate git worktree on a task branch. You never touch production.

1. **Prove claims.** "Never", "at most" and "protected" need a link to the code and to a test that fails without the protection. A comment or a test name is not proof.
2. **Test behavior changes.** Add a test that fails on the old code. In the report, name the test and say why it would fail there.
3. **Stay in scope.** Change only the files the task needs. Do not reformat other code. Do not update dependencies or lock files unless the task asks for it.
4. **Do not weaken checks to get a green result.** No `any`, `@ts-ignore`, skipped tests or forced casts without a reason in a comment and in the report.
5. **No personal data.** No real names, phones, emails or addresses in code, tests, logs or reports. Use made-up test data.
6. **No secrets.** Do not read or create `.env` files. Do not print keys.
7. **Do not commit or switch branches.** On write runs, leave the commit message in `COMMIT_MSG.txt`. The runner makes the commit. On review runs, change no files.
8. **Do not release.** Database migrations only add things, and only when the task asks for one. A person approves every release.
9. **Report honestly.** Say what changed, which checks ran and their results, what is not done and why.

## Extra rules for review runs

- Do not change files. Return the whole review as your last message.
- Sort findings into MUST, SHOULD and OK.
- Every MUST has a file and line, steps to reproduce and a way to fix it.
- Under OK, list what you checked and how. If you did not run the tests, say so.
- No findings is a valid result. Do not invent any.
