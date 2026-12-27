# Your files

Everything about you lives in one folder, the workspace. `tailorsmith init` creates it, and `config.yaml` in it says where each part is, so any of these can live somewhere else.

```
workspace/
  config.yaml               settings
  context/                  raw material about your work (or list your own folders in config.yaml)
  keys.env                  keys of the optional extras (extras.md). Leave it empty if you use none
  profile/
    resume.tex              the master resume: one page, the start of every tailored one
    declarations.md         what is true, and what must never be claimed
    match_profile.md        one page, read when jobs are scored
    bullets/*.md            approved bullets, one file per job or project
    keyword_bank.md         written by tailorsmith, grows with every resume
  resumes/<company>/<title> (<id>)/
    <Your_Name>_Resume.pdf, .tex, review.md, jd.txt
  data/                     tailorsmith's own files, the Excel tracker, run folders, logs
```

`examples/jordan-avery` is a filled-in workspace of a made-up person.

## Which file wins

When two files disagree: what you say in the chat, then `declarations.md`, then the bullet files, then the master resume, then the context. Lower files can add facts but never overrule higher ones.

## What each step reads

| Step | Reads | Without it |
|---|---|---|
| Search | `config.yaml` only | |
| Free match estimate | the skills named in your resume, declarations, match profile and bullets | no estimate; jobs are ranked by date |
| Score | `match_profile.md` and the job | the agent has nothing to compare with |
| Tailor | the master resume, declarations, all bullet files, the keyword bank, and searches in the context folders | with only a resume it still works, but there is little to choose from, and more keywords end as questions |

The richer the context, the better the resumes. Useful material: your current resume, notes on each project, design documents, performance reviews, pull request summaries, course projects, old applications. Useful facts: what you did yourself, for whom, with what, and the number that changed.

## The master resume

tailorsmith finds the parts of the page by a few LaTeX macros. Keep these and change the look as you like:

| Part | Written as |
|---|---|
| Summary | the text between `\end{center}` and the first `\section`, or a section named Summary |
| Entry | `\resumeSubheading{name}{place}{role}{dates}` or `\resumeProjectHeading{\textbf{name} $\|$ tools}{dates}` |
| Bullet | `\resumeItem{...}` |
| Skills row | `\textbf{Label}{: item, item}` inside a section whose name holds "Skills" |

An entry or bullet that is commented out with `%` is a reserve that a tailoring run can bring back. `tailorsmith resume lines` shows every part with its printed length. Two entries with the same name are told apart by their role.

The limits (one page, three-line summary, two-line bullets, one-line skills rows) are settings under `tailoring`. Two pages work too: `pages: 2`.

## The keyword bank

Every finished resume writes what it learned: for each keyword, whether you have it, where it went, the wording that worked and its limits. The next job that uses the keyword starts from there. You can edit the table. A row whose Source starts with `me` is yours, and tailorsmith changes nothing in it but the list of companies.

## Your own prompts

To change how scoring or tailoring works for you, copy a file from `tailorsmith/prompts/` to `prompts/` in your workspace and edit it. That copy is used from then on. For small preferences a line in `declarations.md` is enough and keeps you on the latest prompt.
