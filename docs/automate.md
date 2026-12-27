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

**In the Claude desktop app** you can use a [scheduled task](https://code.claude.com/docs/en/desktop-scheduled-tasks) in place of the lines above: a local task in the tailorsmith folder, every weekday, with the instruction "Run `tailorsmith search`, then score the new jobs and tailor every picked one, as AGENTS.md says." It runs while the app is open.

Logs of agent runs are in `data/logs/`. Close the Excel file before a run: while it is open on Windows it cannot be written. Nothing is lost, `tailorsmith sync` writes it later.

## Search on GitHub's machines (optional)

Then new jobs come in while your computer is off. Your workspace becomes a **private** GitHub repository, and a scheduled workflow searches and saves the result there. Use the [Google Sheet](google-sheet.md) as the tracker for this (and `tracker.excel: ""`), so that there is only one copy.

1. In your workspace, replace the content of `.gitignore` with:

   ```
   keys.env
   google-service-account*.json
   data/logs/
   *.bak
   .lock
   ```
2. Create a new repository on GitHub, **Private**, with nothing in it. It will hold your resume and notes. Then, in your workspace, `git init -b main`, `git add .`, look at `git status` (no key may be listed), commit, and push to it.
3. In the repository, "Settings", "Secrets and variables", "Actions": add `GOOGLE_SERVICE_ACCOUNT` with the whole content of the key file, and any key from `keys.env` you use, under the same name.
4. Add this file as `.github/workflows/search.yml`, push, and start it once by hand on the Actions page:

   ```yaml
   name: search
   on:
     workflow_dispatch:
     schedule:
       - cron: "30 11 * * 1-5"      # UTC, Monday to Friday. Choose an hour at which you do not work with it yourself
   concurrency: search
   permissions:
     contents: write
   jobs:
     search:
       runs-on: ubuntu-latest
       timeout-minutes: 30
       env:
         FIRECRAWL_API_KEY: ${{ secrets.FIRECRAWL_API_KEY }}
         NTFY_TOPIC: ${{ secrets.NTFY_TOPIC }}
         TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
         TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
         EMAIL_ADDRESS: ${{ secrets.EMAIL_ADDRESS }}
         EMAIL_APP_PASSWORD: ${{ secrets.EMAIL_APP_PASSWORD }}
       steps:
         - uses: actions/checkout@v4
         - uses: actions/setup-python@v5
           with: {python-version: "3.12"}
         - run: pip install "tailorsmith[google] @ git+https://github.com/rohang1411/tailorsmith"
         - run: printf '%s' "$KEY" > data/google-service-account.json
           env:
             KEY: ${{ secrets.GOOGLE_SERVICE_ACCOUNT }}
         - run: tailorsmith --config . search
         - run: |
             git config user.name search
             git config user.email search@users.noreply.github.com
             git add -A data
             git commit -m "search" || exit 0
             git push
   ```
5. On your computer: `git pull` before you work, commit and `git push` after it.

Add `search` to `extras.alerts` in `config.yaml` to be told what each search found. A private repository on a free account has about 2,000 minutes a month; one search takes up to `search.max_minutes`. Workday, which about 60 of the built-in companies use, refuses most requests from GitHub's shared machines. The feeds still bring their early-career jobs, but run `tailorsmith search` on your own computer now and then to read those sites too. Scoring and tailoring stay with your agent. It can run on your computer, or as a [cloud scheduled task](https://code.claude.com/docs/en/routines) of Claude Code on the same private repository.

## What it costs

Search, filters, estimates and the tracker cost nothing. Agent time is the only cost: scoring twenty jobs is one short run; a tailored resume is a long one (25 to 30 commands), so tailor what you would really apply to. Measure a few of your own runs before you turn on automatic picks.
