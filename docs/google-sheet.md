# Use a Google Sheet as the tracker

About five minutes, free. tailorsmith writes to the Sheet through a service account, a robot user of your own that can open only what you share with it.

1. Open <https://console.cloud.google.com/>, create a project (any name), and enable the **Google Sheets API** under "APIs & Services", "Library".
2. Under "APIs & Services", "Credentials", choose "Create credentials", "Service account". Any name, no roles.
3. Open the new service account, tab "Keys", "Add key", "Create new key", JSON. Save the file as `data/google-service-account.json` in your workspace. Treat it like a password.
4. Create an empty Google Sheet. Share it, as Editor, with the `client_email` that stands in the key file.
5. In `config.yaml`:

   ```yaml
   tracker:
     google_sheet:
       enabled: true
       sheet_id: https://docs.google.com/spreadsheets/d/.../edit
   ```
6. `pip install "google-auth[requests]"`, then `tailorsmith doctor` and `tailorsmith sync`.

tailorsmith creates the tabs Today, Jobs, Applied and Dropped. Your columns are **Tailor**, **Status**, **Notes** and **Restore**; everything else is written again at every sync, so keep your own remarks in Notes. Colors, widths and filters are yours after the first write. Excel and the Sheet can both be on: a change in either is taken over by the other.
