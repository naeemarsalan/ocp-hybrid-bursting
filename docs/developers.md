# Running your workflows on the burstable scale set

You change one line. Jobs run on the primary cluster until it's full, then on the burst cluster, and the job doesn't need to care which.

```yaml
jobs:
  build:
    runs-on: arc-burst
    timeout-minutes: 30
```

Set `timeout-minutes` yourself. GitHub's default is 6 hours, and a burst runner is stopped after 2 unless the platform team changed it.

## What to expect

Every job gets a new pod that's thrown away afterwards, so nothing is left over from the last job and nothing carries over to the next.

- **A job starts in under a minute while the primary has room.** The runner doesn't exist until you queue the job.
- **When the primary is full, the job waits a few minutes.** The burst cluster only starts once the primary has stayed full for a while, two minutes unless the platform team changed it.
- **If both clusters are busy, the job waits** in the normal GitHub queue and starts when a slot frees up. GitHub fails a job that has waited 24 hours.
- **To see where it ran**, print `$CLUSTER_NAME`.

## What a runner has

It's GitHub's own runner image with no root access, so it isn't the same as `ubuntu-latest`.

| | |
|---|---|
| Works | `actions/checkout`, the `actions/setup-*` family, and anything that installs into your home or work folder |
| Already there | `git`, `curl`, `jq`, `python3`, `unzip` |
| Not there | `gcc`, `make` and most build tools. Ask for [a custom image](operations.md#adding-tools-to-the-image) |
| Doesn't work | `sudo`, so no `apt-get install` |
| Doesn't work | Docker, so no `docker build`, `container:` or `services:` |

**If you need to build images**, keep that job on a GitHub-hosted runner, or hand it to OpenShift Builds or Pipelines. Only the jobs you move to `arc-burst` change, so one workflow can use both.

## Writing jobs that burst well

More parallel jobs is what makes bursting worth having.

- **Split long jobs with a matrix.** Ten 3-minute jobs can burst. One 30-minute job can't.
- **Don't rely on a network that only one cluster has.** The same job can land on either.
- **Pass files with artifacts**, not a shared disk. The next job may be on the other cluster.
- **Cache dependencies** with `actions/cache`, since every job starts empty.
- **Make deploy steps safe to rerun.** If a cluster is lost mid-job, rerunning it is the only recovery.

## If your job doesn't start

Check these before you ask the platform team:

1. `runs-on` is spelled exactly like the scale set's name, with no extra labels next to it.
2. The workflow is in a repo the scale set serves.
3. Both clusters aren't simply full. Look for other running jobs in the Actions tab.
4. If the run says it's waiting for approval, a maintainer has to approve it.
