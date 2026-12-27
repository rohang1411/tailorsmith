# tailorsmith

Find jobs that fit you, keep them in a spreadsheet, and tailor your resume to the ones you pick, without making anything up.

tailorsmith runs on your computer, on your files. You can use it from the command line or let your coding agent (Claude Code, Codex, Gemini CLI or any other) do the work. The searching, filtering and checking is plain Python and costs nothing. The agent is used only for judgment: scoring a match and writing.

```
 search  ->  filter  ->  tracker  ->  score  ->  you pick  ->  tailor  ->  check  ->  saved PDF
 170 career    role, level,  Excel or    match     tick a box     your own    a script    resumes/<company>/
 sites and     years, place, Google      1 to 5                   facts, the  looks for   <title>/
 public feeds  visa, degree  Sheet                                job's words mistakes
```

It stops at the saved resume. It never applies and never writes to anyone but you. Your files stay on your computer, except for what the agent you choose reads and the optional services you turn on yourself.

## Quick start

You need Python 3.10 or newer, git, and for the resumes a LaTeX install (`tailorsmith doctor` prints the command for your system).

```bash
git clone https://github.com/rohang1411/tailorsmith.git
cd tailorsmith
python3 -m venv .venv && source .venv/bin/activate      # Windows: py -m venv .venv, then .venv\Scripts\activate
pip install -e .
tailorsmith init                                         # creates workspace/, your private folder
```

Then put what you have about your work into `workspace/context/` (at least your current resume), and choose a way:

**With an agent (easier).** Open your agent in this folder and say:

> Read AGENTS.md and set me up.

It reads your documents, asks what they do not answer, and writes your settings, master resume, declarations and bullets with you. Later you say things like "find new jobs", "score them", "tailor the ones I picked".

**By hand.** Follow [docs/setup-by-hand.md](docs/setup-by-hand.md).

Either way, `tailorsmith doctor` tells you what is still missing.

**Just want a look?** The example person needs no setup:

```bash
cd examples/jordan-avery
tailorsmith doctor
tailorsmith search --dry-run --max-minutes 3
```

## Every day

```bash
tailorsmith search            # new jobs, into the tracker
tailorsmith list              # today's short list
```

Ask your agent to score them (or run `tailorsmith run score`). Open the tracker, `workspace/data/jobs.xlsx` or your Google Sheet, and tick **Tailor** beside the jobs you want. Then ask your agent to tailor what you picked (or run `tailorsmith run tailor`). Each finished job gets a folder:

```
workspace/resumes/Tidepool Freight/Backend Engineer (gh-tidepool-4411)/
  Jordan_Avery_Resume.pdf     ready to send
  Jordan_Avery_Resume.tex
  review.md                   what changed and why, what you must be able to back up, open questions
  jd.txt                      the job description, for when the posting is gone
```

Read `review.md`, look at the PDF, apply yourself, and set **Status** to Applied.

`tailorsmith daily` does the whole round by itself. [docs/automate.md](docs/automate.md) shows how to schedule it.

## What it needs from you

The search needs only your settings. Tailoring depends on documents about you, and it is only as good as they are. `tailorsmith prompt setup` builds all of them from your raw material.

| File | What it is | Used for |
|---|---|---|
| `context/` | raw material: old resumes, project notes, reviews, READMEs (md, txt, tex, html, pdf, docx) | proof for claims, and work you forgot to mention |
| `profile/resume.tex` | your master resume, one page | the start of every tailored resume. It is never changed by a run |
| `profile/declarations.md` | what is true about you, where you used each skill, **what must never be claimed** | outranks everything else |
| `profile/bullets/*.md` | approved bullets, one file per job or project, more than fit on the page | the choice of what to show for a job |
| `profile/match_profile.md` | one page of facts | scoring |
| `profile/keyword_bank.md` | written by tailorsmith | remembers where each keyword went and which wording worked |

Every place is a setting, so your notes can stay where they are:

```yaml
paths:
  context: [~/Documents/work-notes, ~/projects/my-app/README.md]
  output: ~/Documents/Applications
```

[docs/files.md](docs/files.md) explains each file, which one wins when two disagree, and the few LaTeX macros the resume needs. `examples/jordan-avery` shows all of them filled in for a made-up person.

## The full suite (optional)

Everything above works with no account except your agent's. These extras make it better, each is off until you set it up, and each can be left out:

| Extra | What you get | You need | Without it |
|---|---|---|---|
| [Firecrawl](docs/extras.md#firecrawl) | the text of job pages that only open in a browser | a free account (1,000 pages a month) | those jobs are listed with a note, and you paste the text |
| [ntfy](docs/extras.md#ntfy), [Telegram](docs/extras.md#telegram) or [email](docs/extras.md#email) | a message for each good match and each finished resume | ntfy: only its app. Telegram: a bot. Email: an app password | look at the tracker |
| [Inbox check](docs/extras.md#applications-found-in-your-inbox) | jobs you applied to are marked Applied from the confirmation emails | the same app password | set Status yourself |
| [Google Sheet](docs/google-sheet.md) | the tracker online, also on your phone | a Google account | the Excel file |
| [Resumes in the cloud](docs/extras.md#resumes-in-google-drive-dropbox-or-onedrive) | finished PDFs on every device | the Drive, Dropbox or OneDrive app | a folder on your computer |
| [Schedule](docs/automate.md) | all of it every morning, on your computer or on GitHub's | an agent command, or a private GitHub repository | run the commands yourself |

`tailorsmith extras` shows which are on, `tailorsmith extras --test` tries them. Or tell your agent "set up the extras" and it takes you through the ones you want.

## Settings

Everything is in one commented file, `workspace/config.yaml`. The ones you will want first:

| Setting | Meaning |
|---|---|
| `search.roles` | software, data_ml, data_science, data_analyst, security, hardware, product, design, program, solutions, marketing, sales, finance, people, operations. The first two are the best tested |
| `search.include_titles`, `exclude_titles`, `exclude_companies` | your own words on top |
| `search.levels`, `years_experience` | intern to manager; a job that asks for about 2 years more than you have is marked, 3 more is dropped (both can be changed) |
| `search.work_authorization` | citizen, permanent_resident, no_sponsorship_needed or needs_sponsorship, also per country. With needs_sponsorship, postings that rule it out are dropped, with the sentence that says so |
| `search.countries`, `places`, `remote` | where. About 75 countries are known. The built-in companies and feeds lean to the United States |
| `search.companies` | more companies. `tailorsmith board <careers page link>` prints the entry |
| `tracker.excel`, `tracker.google_sheet` | one or both. [Google Sheet setup](docs/google-sheet.md) takes about 5 minutes |
| `tailoring` | pages, line limits, folder and file names, automatic picks |
| `extras` | what to be told about, and limits for the [optional extras](docs/extras.md) |

A changed filter is applied to the stored jobs at the next search. Every dropped job is listed on the **Dropped** tab with the rule and the sentence behind it. Tick **Restore** if the rule was wrong. A job that a rule cannot judge is kept, with a note in **Check first**.

## How the tailoring stays honest

- **Every keyword gets a claim.** *Proven*: your files show it. *Stretch*: the job's wider or newer name for work you did, with the reason written down. *Build*: something you will build or learn before an interview, allowed only in Skills and project bullets, at most four, and you can set that to zero. Anything else stays off the page.
- **A script checks the page, not only a prompt.** `tailorsmith resume check` finds lost or new numbers, keywords with no proof in your files, stuffed sentences and summaries, new skills the job never asked for, a claim that something "does not fit" when it does, lines that are too long, and a second page. A resume is saved only when no flag is left.
- **The layout is measured on the real PDF.** Every wording is compiled and its lines are counted.
- **The goal is a page an expert believes.** The keyword match is reported before and after (the example goes from 42% to 88%), but a keyword that reads badly is left out.

The review lists every stretch and build, so that you know what you may be asked about. **Read each resume before you send it. It is your name on it.**

![A tailored resume of the example person](docs/example-resume.png)

## Agents

Agents read [AGENTS.md](AGENTS.md); `CLAUDE.md` and `GEMINI.md` point to it. The instructions for each step come from `tailorsmith prompt setup`, `score` or `tailor`, with your own paths filled in, so any agent that can run commands and edit files can do the work.

To let tailorsmith start the agent, set one line in `config.yaml`:

```yaml
agent:
  command: claude -p "{prompt}" --permission-mode acceptEdits --allowedTools "Bash(tailorsmith:*),Read,Edit,Write"
```

Lines for Codex and Gemini are in the file and in [docs/automate.md](docs/automate.md). `tailorsmith run tailor` starts a fresh agent for every picked job, which keeps runs short and jobs apart.

## Commands

| Command | Does |
|---|---|
| `tailorsmith init [folder]`, `tailorsmith doctor` | create the workspace; check that everything is ready |
| `tailorsmith search [--full] [--only COMPANY] [--dry-run]` | find new jobs. A full search now and then also finds closed ones |
| `tailorsmith add <link> [--jd file --company X --title Y] [--pick]` | add a job you found yourself |
| `tailorsmith list [--all] [--dropped] [--status S]`, `tailorsmith show <job>` | look at jobs |
| `tailorsmith score [file]` | print jobs to score, or save scores |
| `tailorsmith pick`, `skip`, `restore`, `mark <status>` | your decisions, if you prefer typing to ticking |
| `tailorsmith sync` | take your changes from the tracker and write it again |
| `tailorsmith start`, `resume match`, `try`, `build`, `check`, `review`, `finish`, `release` | the steps of one tailored resume |
| `tailorsmith find <words>` | search your own files for proof |
| `tailorsmith board <link>` | the settings entry for a company's careers page |
| `tailorsmith extras [--test]` | the optional extras: which are on, and do they work |
| `tailorsmith applied [--save]` | find application confirmations in your inbox (optional) |
| `tailorsmith prompt <step>`, `tailorsmith run <step>`, `tailorsmith daily` | work with an agent |

A job is named by its id or by any words that fit only one job: `tailorsmith pick tidepool backend`. `tailorsmith <command> --help` shows the rest.

## Good to know

- **Privacy.** Your workspace is ignored by git. Nothing leaves your computer except requests to job sites, what your agent reads, which goes to its provider, and what the [extras](docs/extras.md) you turn on send. Each of them says there what it gets. Keep secrets and confidential material out of the context folders.
- **Job sites.** tailorsmith reads public pages and the public interfaces behind them, at a gentle pace, and leaves a site alone when it asks for that. Check that this suits the terms of the sites you use. Sites change: a board that can't be read is reported and never stops the others. For any job it can't read, use `tailorsmith add --jd`.
- **Excel must be closed** on Windows while tailorsmith writes. If it was open, close it and run `tailorsmith sync`.
- **The search takes a while.** It reads about 170 sites politely and stops after `max_minutes`. The next run goes on with the sites that waited longest. Sites that run on Workday sometimes answer "too many requests", above all on GitHub's shared machines, so it can take a few searches until all of them were read once.
- **Updating.** `git pull && pip install -e .` Your workspace is not touched. See [CHANGELOG.md](CHANGELOG.md).

## Contributing

Fixes, companies, job systems and better rules are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains the code, the rules, and how to bring over improvements from a private setup without sharing anything about yourself.

## Credits and license

MIT, see [LICENSE](LICENSE). The resume template is based on [Jake's Resume](https://www.overleaf.com/latex/templates/jakes-resume/syzfjbzwjncs), the match check on [career-ops](https://github.com/career-ops-hq/career-ops). The default feed is maintained by [SimplifyJobs](https://github.com/SimplifyJobs/New-Grad-Positions). tailorsmith is not affiliated with any of them or with the companies it reads.
