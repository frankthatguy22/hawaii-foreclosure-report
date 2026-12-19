# Hawaii Foreclosure Report

Scrapes foreclosure notices from hawaiisclassifieds.com every week and builds a report
grouped by city, with auction dates, commissioner phone and email, and Zillow links.
It can email the report to you.

## Run locally
```
pip install -r requirements.txt
python hi_foreclosure_scraper.py
```
Results go in `output/`.

## Settings (environment variables)
| Name | Purpose |
|---|---|
| `CITIES` | Optional comma list to keep, e.g. `Honolulu,Ewa Beach`. Blank = all cities |
| `SMTP_USER` | Gmail address that sends the email |
| `SMTP_PASSWORD` | Gmail **App Password** (Google Account > Security > App passwords; needs 2-Step Verification) |
| `REPORT_TO` | Recipient; defaults to `SMTP_USER` |

## GitHub
1. Create a repo and upload these files (keep the `.github/workflows` folder).
2. Settings > Secrets and variables > Actions: add the secrets `SMTP_USER`, `SMTP_PASSWORD`
   (and `REPORT_TO` if needed). Add `CITIES` under the Variables tab if you want a filter.
3. Actions tab > "Weekly foreclosure report" > Run workflow, to test it.
   After that it runs on its own every Monday at 9:12 AM Hawaii time.

## GitLab
1. Create a project and push these files.
2. Settings > CI/CD > Variables: add the same variables (mark `SMTP_PASSWORD` masked).
3. Build > Pipeline schedules > New schedule: cron `12 9 * * 1`, timezone Pacific/Honolulu.

## Notes
- Zillow links are address searches, not confirmed listings.
- Fields are parsed with regex; if a notice is formatted unusually a field may come back blank.
  Check the CSV and the notice link.
- The script waits 1.5 s between requests to stay polite to the site.
