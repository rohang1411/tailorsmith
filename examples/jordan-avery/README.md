# Example workspace: Jordan Avery

A made-up person, so that you can see what filled-in files look like and try the kit before you write your own. The people, companies, schools and numbers here are invented.

```bash
cd examples/jordan-avery
tailorsmith doctor
tailorsmith add --jd jobs/tidepool_backend.txt --company "Tidepool Freight" --title "Backend Engineer" --location "Chicago, IL" --pick
tailorsmith start
tailorsmith resume lines
```

`run/` holds the files a tailoring run writes for that job: the keyword list, the edits and the review draft. To replay it, copy them into the run folder that `tailorsmith start` prints, then run `tailorsmith resume build`, `tailorsmith resume check`, `tailorsmith resume review` and `tailorsmith finish`. The tests do exactly this.
