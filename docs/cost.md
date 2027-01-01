# Cost

Prices are in US dollars, as published at the end of December 2026 for Cloud Run ([pricing](https://cloud.google.com/run/pricing)), Firestore ([pricing](https://cloud.google.com/firestore/pricing)), Cloud Storage ([pricing](https://cloud.google.com/storage/pricing)), Cloud Scheduler ([pricing](https://cloud.google.com/scheduler/pricing)) and Monitoring ([pricing](https://cloud.google.com/stackdriver/pricing)). This is a calculation. The service has not run on Google Cloud yet.

## What one poll takes

Measured with the container image limited to one CPU and 512 MB, the Firestore emulator, and JMA's real servers, 45 polls: 0.31 s on average, 0.16 s in the median, 2.4 s at most. The slow ones are those that read the aggregate telegram. That telegram is 4 MB of XML, 121 KB compressed. Memory stayed below 135 MB, also during the first poll, which reads a week of feeds.

Network times in Google's Tokyo region will differ, so the calculation uses 1 s for every poll.

## A month of 31 days

| | Requests | vCPU seconds | GiB seconds |
| --- | ---: | ---: | ---: |
| Polls, one a minute, 1 s each | 44,640 | 44,640 | 22,320 |
| Uptime check, 6 places every 5 minutes, 0.1 s each | 53,568 | 5,357 | 2,678 |
| 100,000 page views, 0.1 s each | 100,000 | 10,000 | 5,000 |
| Sum | 198,208 | 59,997 | 29,998 |
| Free each month | 2,000,000 | 180,000 | 360,000 |

Cloud Run only charges while a request is running, so the instance that stays warm between two polls costs nothing. It also means that visitors rarely meet a cold start. A start takes about 0.9 s here.

A poll could take 3 s and everything would still be free. Without the free tier this table would cost about $1.60.

| | Use | Cost |
| --- | --- | ---: |
| Firestore reads | 4 a poll, and at most 2 every 10 s for each of two instances: below 41,000 a day, 50,000 are free | 0 |
| Firestore writes | 1 a poll, and 1 more when the state changes: below 2,000 a day, 20,000 are free | 0 |
| Cloud Scheduler | 1 job, 3 are free for a billing account | 0 |
| Artifact Registry | 3 images of 65 MB, 0.5 GB is free | 0 |
| Cloud Storage, space | 4 days of aggregates (54 MB), 90 days of telegrams (a few MB) | 0.01 |
| Cloud Storage, writes | about 5,000 to 10,000 | 0.05 |
| Traffic to visitors | 100,000 pages of 6 KB, $0.12 a GiB | 0.07 |
| Logs, uptime checks | far below the free amounts | 0 |
| Alert policies | free until at least September 2027, then $0.35 for a metric | 0 |

That makes about 15 cents a month with 100,000 page views, and about 6 cents with few visitors.

The budget that `infra/bootstrap/setup.sh` creates sends mail at 50% and 100% of 300 yen or 2 dollars. It does not stop the service. The number of instances is limited to two, which limits what a flood of requests can cost: two instances that are busy for a whole day take 172,800 vCPU seconds, about $4.

## Load on JMA's servers

The feed is asked for once a minute with `If-None-Match`, so most answers are empty. If every answer were complete, it would be 1,440 × 18 KB = 26 MB a day. The aggregates add 144 × (14 + 121) KB = 19 MB. Together that is less than 1% of the 10 GB a day that JMA allows.
