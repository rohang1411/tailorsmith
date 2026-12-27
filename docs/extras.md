# Optional extras: the full suite

tailorsmith works without anything on this page. Each extra adds one thing, is off until its key is there, and can be turned off again by deleting the key. If one of them fails, the rest goes on.

`tailorsmith extras` lists them with what is on. `tailorsmith extras --test` tries the ones that are on and sends you a test alert.

**Where the keys go.** Open `keys.env` in your workspace in a text editor and put each key after its `=`. Environment variables with the same names work too. The file is ignored by git. Treat it like a password file: do not paste keys into a chat, also not to your agent.

**For agents.** Offer these, never insist. The person creates the accounts and types the keys. Do not open `keys.env`; `tailorsmith extras` tells you what is missing without showing any key. Change `config.yaml` for them, then run `tailorsmith extras --test`.

## Firecrawl

*Reads job pages that are empty without a browser.* The search reads most career sites directly. Some pages are built in the browser and give no text to a plain request. Those jobs are kept with a note, but they can't be scored or tailored until someone pastes the description. With Firecrawl the search reads them itself.

1. Create an account at <https://www.firecrawl.dev>. The free plan has 1,000 pages a month and needs no card ([prices](https://www.firecrawl.dev/pricing)).
2. Copy the API key from the dashboard into `FIRECRAWL_API_KEY`.

It is used only for new jobs that passed your title and place filters and gave no text, once per job, and for a link you add yourself. `extras.firecrawl_per_day` (30) keeps a free account from running out. A page that is gone or that refuses readers is left alone. *It gets:* the public address of the job page.

## ntfy

*Alerts on your phone, without an account.*

1. Install the ntfy app ([ntfy.sh](https://ntfy.sh)), or open the site.
2. Make up a long topic name that nobody can guess, for example `jobs-` and twenty random letters. Subscribe to it in the app, and put it into `NTFY_TOPIC`.

Anyone who knows the topic name can read it, so it gets only public facts: company, title, link, score, match. Never a file. For your own server add `NTFY_SERVER=https://...`.

## Telegram

*Alerts in Telegram, with the finished PDF if you want.*

1. In Telegram, open **@BotFather**, send `/newbot`, and follow it. Put the token into `TELEGRAM_BOT_TOKEN`.
2. Open your new bot and send it any message.
3. Run `tailorsmith extras --test`. It shows your chat id. Put it into `TELEGRAM_CHAT_ID`.

*It gets:* the text of the alerts, and your resume only with `extras.send_resume: true`.

## Email

*Alerts to your own address, and the key for the inbox check below.*

For Gmail:

1. Turn on 2-Step Verification at <https://myaccount.google.com/security>.
2. Create an app password at <https://myaccount.google.com/apppasswords>. Accounts of a school or company may not allow this.
3. Put your address into `EMAIL_ADDRESS` and the 16 letters into `EMAIL_APP_PASSWORD`.

Other providers work if they allow app passwords: add `EMAIL_SMTP_HOST=smtp...` and `EMAIL_IMAP_HOST=imap...`. An app password opens the whole mailbox, so keep it only on a computer you trust, and delete it in your account when you stop using it.

### What you are told

In `config.yaml`:

```yaml
extras:
  alerts: [scores, resumes, problems]   # add "search" for a message after every search that found something
  alert_min_score: 4.0
  send_resume: false
```

`scores` tells you once about each new job at or above the score, `resumes` when a resume is finished, `problems` when the tracker could not be written, most boards failed, or an agent stopped half way. With several channels on, each gets the alert.

## Applications found in your inbox

*Marks a job Applied when its "thank you for applying" email arrives.* It uses the email keys above.

```bash
tailorsmith applied            # shows what it would do, changes nothing
tailorsmith applied --save     # sets the clear matches to Applied, with the date of the email
```

The mailbox is opened read-only, on your computer, with plain rules and no AI. Only one exact match (the job's number, or company and title) is marked. When the company is clear but the role is not, it shows the candidates and you decide. With `extras.mark_applied: true`, `tailorsmith daily` does it by itself. Look at the output without `--save` a few times before you turn that on. If your confirmations skip the inbox, name another folder with `EMAIL_FOLDER=` (in Gmail for example `[Gmail]/All Mail`).

## Resumes in Google Drive, Dropbox or OneDrive

Nothing to connect. Install the provider's desktop app and point the output there:

```yaml
paths:
  output: ~/Google Drive/My Drive/Applications
```

## Google Sheet

The tracker online and on your phone: [google-sheet.md](google-sheet.md).

## A schedule

Every morning by itself, on your computer or for the search on GitHub's machines: [automate.md](automate.md).
