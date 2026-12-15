# Running your workflows on the burstable pool

You change one line. The pool decides which cluster each job runs on, and the job doesn't need to care.

```yaml
jobs:
  build:
    runs-on: burstable
    timeout-minutes: 30
```

Set `timeout-minutes` yourself. GitHub's default is 6 hours, and the pool stops any runner after 2 unless the platform team changed it.

## What to expect

Every job gets a new pod that's thrown away afterwards, so nothing is left over from the last job and nothing carries over to the next.

- **A job starts in about 20 to 40 seconds.** The runner doesn't exist until you queue the job.
- **If everything is busy, the job waits** in the normal GitHub queue and starts when a slot frees up. GitHub fails a job that has waited 24 hours.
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

[runner-example.yaml](../.github/workflows/runner-example.yaml) is a working build that also lists what it finds.

**If you need to build images**, keep that job on a GitHub-hosted runner, or hand it to OpenShift Builds or Pipelines. Only the jobs you move to `burstable` change, so one workflow can use both.

## Writing jobs that burst well

More parallel jobs is what makes bursting worth having.

- **Split long jobs with a matrix.** Ten 3-minute jobs can burst. One 30-minute job can't.
- **Don't rely on a network that only one cluster has.** The same job can land on either.
- **Pass files with artifacts**, not a shared disk. The next job may be on the other cluster.
- **Cache dependencies** with `actions/cache`, since every job starts empty.
- **Make deploy steps safe to rerun.** If a cluster is lost mid-job, rerunning it is the only recovery.

## If your job doesn't start

Check these before you ask the platform team:

1. `runs-on` is spelled exactly like the pool's label, with no extra labels next to it. KEDA ignores a job that asks for a label the pool doesn't have.
2. The workflow is in a repo the pool serves. One pool serves one repo.
3. The pool isn't simply full. Look for other running jobs in the Actions tab.
4. If the run says it's waiting for approval, a maintainer has to approve it.
