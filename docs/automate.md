# Run it every day

`tailorsmith daily` does the whole round: search, score with your agent, tailor every job you picked, update the tracker. It needs `agent.command` in `config.yaml`.

```yaml
agent:
  # Claude Code
  command: claude -p "{prompt}" --permission-mode acceptEdits --allowedTools "Bash(tailorsmith:*),Read,Edit,Write"
  # Codex. Its sandbox may block the network; everything after the search works without it
  # command: codex exec --sandbox workspace-write --skip-git-repo-check "{prompt}"
  # Gemini CLI. This mode approves every action by itself, so use it only on a machine where that is fine
  # command: gemini -p "{prompt}" --approval-mode yolo
```

`{prompt}` is replaced by one sentence that names the step. Any other command-line agent works the same way, as long as it can run shell commands and edit files. The agent starts in your workspace folder. If your context or output folders are elsewhere, it may need permission for them (Claude Code and Codex: `--add-dir <folder>`).

By default only jobs you picked are tailored. With `tailoring.auto.enabled: true`, the best new jobs (score at least `min_score`, at most `per_day` in 24 hours) are picked by themselves.

**macOS and Linux**, every weekday at 7:30 (`crontab -e`; use the full path that `which tailorsmith` prints):

```
30 7 * * 1-5 TAILORSMITH_CONFIG=$HOME/tailorsmith/workspace /full/path/to/tailorsmith daily >> $HOME/tailorsmith/workspace/data/daily.log 2>&1
```

**Windows**: Task Scheduler, "Create Basic Task", daily, "Start a program": the full path of `tailorsmith.exe` (`where tailorsmith`), arguments `--config C:\path\to\workspace daily`.

Logs of agent runs are in `data/logs/`. Close the Excel file before a run: while it is open on Windows it cannot be written. Nothing is lost, `tailorsmith sync` writes it later.

## What it costs

Search, filters, estimates and the tracker cost nothing. Agent time is the only cost: scoring twenty jobs is one short run; a tailored resume is a long one (25 to 30 commands), so tailor what you would really apply to. Measure a few of your own runs before you turn on automatic picks.
