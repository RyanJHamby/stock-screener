# Run your own nightly scan from a fork

Your fork can scan the market every weekday on GitHub's servers and save each report to
`data/daily_scans/`. It needs no API key and no server. Standard GitHub runners are free for
public repositories.

## Set it up

1. **Fork** the [repository](https://github.com/RyanJHamby/stock-screener).
2. **Turn on Actions.** Open the **Actions** tab of your fork and enable workflows. Then select
   **Daily Stock Screening (Git-Based Storage)** and click **Enable workflow**. GitHub turns
   scheduled workflows off in new forks.
3. **Let the scan open pull requests.** Go to **Settings > Actions > General > Workflow
   permissions**, tick **Allow GitHub Actions to create and approve pull requests**, and save.
   This is off by default.
4. **Run it once.** In the **Actions** tab, select the workflow and click **Run workflow**. A full
   scan takes about an hour. Your first one takes longer, because it has no saved fundamentals.

When it finishes, the report is in a pull request named `chore: daily scan`, and in the run's `screening-results` download.

## Merge the results

By default, merge each scan pull request yourself. The run's `merge-results` job may show as
failed until you do the setup below; the scan itself is not affected.

To have scans merge by themselves once the tests pass:

1. In **Settings > General**, tick **Allow auto-merge** and **Allow merge commits**.
2. In **Settings > Rules > Rulesets**, add a branch ruleset for `main` that requires a pull
   request with 0 approvals and requires the status check `test`.

## Change the time

Edit the `cron` line in `.github/workflows/daily_screening_git_storage.yml`. Times are in UTC, and
GitHub can start scheduled runs hours late. A scan that runs while the market is open leaves out
that day, because its prices and volume are not final.

```yaml
- cron: '17 22 * * 1-5'   # 22:17 UTC, Monday to Friday, after the US close
```

## Get updates from this repository

Your fork and this repository both save scans under `data/`, so **Sync fork** can report
conflicts. This merge keeps your side wherever the two conflict, including in any code you
changed:

```bash
git remote add upstream https://github.com/RyanJHamby/stock-screener.git   # first time only
git fetch upstream
git switch -c sync-upstream
git merge -X ours upstream/main
git push -u origin sync-upstream
```

Then open a pull request from `sync-upstream` to `main` in your fork.

## If something goes wrong

| Problem | Fix |
|---|---|
| No scheduled runs | Repeat step 2. GitHub also pauses schedules in public repositories after 60 days without activity. |
| "GitHub Actions is not permitted to create or approve pull requests" | Repeat step 3. |
| Many errors or few stocks analyzed | Yahoo Finance is limiting requests. See [detecting rate limits](DETECTING_RATE_LIMITS.md). |

The nightly workflow does not send email or Slack messages. To scan from your own computer
instead, see [cron job setup](SETUP_CRON_JOB.md).
