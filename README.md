# fukuoka-warning-guide

福岡県の60市町村について、気象庁の警報・注意報がいま何を意味するのか、避難指示とはどう違うのか、次に何をすればよいのかを、日本語・やさしい日本語・中国語・英語で説明するサービスです。2026年5月29日に始まったレベル付きの新しい警報に対応しています。気象庁の電文（XML）を1分ごとに読み、情報が古くなったときは、そのことをページの先頭に表示します。説明文はすべて定型文で、独自の警報や予報は出しません。気象庁や自治体のサービスではありません。

On 29 May 2026 the Japan Meteorological Agency (JMA) renamed its warnings and put alert levels into the names. "Level 4 Urgent Warning (Landslide)" now sounds like the evacuation instruction that belongs to alert level 4, but it is not one. JMA issues warnings, the municipality issues evacuation instructions, and the warning often comes first. In [JMA's survey of December 2026](https://www.jma.go.jp/jma/press/2612/16a/20261216_press_result_detail.pdf) (page 3), 823 of 1,446 municipalities (57%) said they have trouble explaining the difference.

This service answers four questions for each of the 60 municipalities in Fukuoka Prefecture: what is in force now, what it means, whether it is an evacuation instruction, and what to do next. It does so in Japanese, easy Japanese, Chinese and English.

![Three phone screens: a Level 4 warning in English and in Chinese, and the same page with the notice that its information is out of date](docs/screenshot.png)

The screenshot is a replay of JMA's sample telegrams, which is why each page carries a grey notice.

## State of the project

It runs locally against JMA's live data, and the container image runs against Google's Firestore emulator. It has not been deployed to Google Cloud yet. The texts follow JMA's documents but have not been reviewed by an official. For decisions about your safety use [JMA](https://www.jma.go.jp/bosai/warning/) and your municipality.

## Run it

You need [uv](https://docs.astral.sh/uv/). No account is necessary.

    uv run --no-dev python -m warning_guide

Then open http://127.0.0.1:8000. The first poll reads a week of telegrams and takes a few seconds. The data is kept in `./data`.

To see a high level on a quiet day, replay JMA's samples:

    uv run --no-dev python -m warning_guide --replay tests/fixtures/yokohama
    uv run --no-dev python -m warning_guide --replay tests/fixtures/yokohama --at 2026-02-17T09:31+09:00
    uv run --no-dev python -m warning_guide --replay tests/fixtures/yokohama --now 2026-02-17T09:51+09:00

The first shows level 4, the second level 5, the third the page when updates have stopped. Fukuoka City is at `/en/4013000`.

Tests and checks:

    uv sync --extra gcp
    uv run pytest
    tools/firestore-emulator.sh uv run pytest     # also tests Firestore, needs Java 21

## How it works

```mermaid
flowchart LR
  S[Cloud Scheduler] -- every minute, OIDC --> P
  J[JMA feeds and telegrams] --> P
  subgraph R[Cloud Run]
    P[poll] --> F
    W[pages, feeds, API]
  end
  P --> B[(Cloud Storage: raw XML)]
  F[(Firestore: state)] --> W
  W --> V[Visitors]
  U[Uptime check] -- /health --> W
```

One poll reads the Atom feed, downloads the telegrams that concern Fukuoka, and then applies all of them in a single transaction. The state has one entry for each municipality and warning family (heavy rain, landslide, storm surge, wind, waves, snow, others), and one for each river with a flood forecast.

- Telegrams are ordered by report time and serial number. A late one cannot overwrite a newer one, and applying one twice changes nothing.
- Every ten minutes JMA also sends an aggregate telegram (VPWS50) with everything in force in the country. At the start it fills what the feed of the last days does not cover. Later it corrects the state if a telegram was missed, and the status page counts that. Because it comes in every weather, its absence shows that the feed has stopped, even if the feed can still be read.
- A withdrawn telegram does not say what was true before it. The entry becomes "unknown" until the next aggregate, and the page says so. The same happens with a telegram that cannot be read.
- There is no aggregate for rivers. The page says since when it has watched the feed, and only claims that no flood warning is in force after three days without a gap.
- Test and training telegrams are ignored.
- If the last good poll is more than 5 minutes old, or the last aggregate more than 35 minutes, every page starts with a red notice, never says "no warnings", and the API answers with status 503.
- After each aggregate the state is compared with the data behind JMA's warning page. That data is never used as a source, so the comparison is independent.

The pages are rendered on the server, work without JavaScript and weigh about 5 KB. The Python code uses Starlette. Locally SQLite takes the place of Firestore and a folder that of the bucket.

| Address | |
| --- | --- |
| `/ja/` `/easy/` `/zh/` `/en/` | choose a municipality |
| `/en/4013000` | one municipality, with the code JMA uses |
| `/en/levels` | the levels, and the old and new names |
| `/en/status` | delay, missed polls, comparison with JMA's page |
| `/en/4013000/feed.xml` | Atom feed |
| `/api/v1/municipalities`, `/api/v1/municipalities/4013000`, `/api/v1/status` | JSON |
| `/health`, `/healthz` | 200 if the data is current, otherwise 503 |

## A trap: the old JSON still answers

Many programs read `https://www.jma.go.jp/bosai/warning/data/warning/400000.json`. It is not an official interface, and since the change it is frozen. On 1 January 2027 it still answered with status 200, but its `reportDatetime` was 28 May 2026, 11:31. A program that does not look at that field shows warnings from May and no error. The page itself now reads `https://www.jma.go.jp/bosai/warning/data/r8/400000.json`. This is the reason for the two checks of freshness above and for the status 503.

## Results

Measured on 1 January 2027, details in [docs/measurements.md](docs/measurements.md).

- All 1,905 telegrams of the week before, for all of Japan, were replayed. The final state was the same as on JMA's page for all 60 municipalities in Fukuoka and all 1,805 in Japan.
- At 228 moments of that week the state was compared with the aggregate telegram. Of 1,365,308 comparisons, 484 differed, each because the warning was issued in the same minute as the snapshot or the next.
- A telegram was listed in JMA's feed 118 seconds after its time of issue in the median, 58 at least and 118 at most. That is from 48 telegrams at 12 different moments, with a feed that was asked for once a minute.

It was a quiet week in winter. Only 19 of these telegrams were about rain, landslides or storm surges, and none about a river. The high levels have only been tested with JMA's samples.

## Deploy it

You need a Google Cloud account with one billing account.

1. Open [Cloud Shell](https://shell.cloud.google.com), clone this repository and run `infra/bootstrap/setup.sh PROJECT_ID` with an id nobody has used yet. It creates the project, connects it to billing, enables the APIs, creates the service accounts, the sign-in for GitHub, the bucket for the Terraform state, the image repository and a budget.
2. Store the two values it prints as repository variables in GitHub: `GCP_PROJECT_ID` and `GCP_PROJECT_NUMBER`. They are not secret.
3. If you want mail when the data is old, add a repository secret `ALERT_EMAIL`.
4. Start the "Deploy" workflow, or push to `main`. It runs the checks, builds the image, applies `infra/` and waits until `/health` answers 200.

There is no service account key. GitHub Actions gets a short-lived token through workload identity federation, which accepts only the `main` branch of this repository. It then acts as a deploy account instead of using the federated identity directly, because not every Google Cloud service supports that.

To go back to an earlier version, run the "Deploy" workflow of that commit again. To remove everything, delete the project.

It should cost about 15 cents a month with 100,000 page views, because almost everything stays within the free tier. The calculation is in [docs/cost.md](docs/cost.md).

## Limits

- The finest unit is the municipality. Fukuoka City and Kitakyushu City are one area each, because JMA issues warnings that way.
- The service does not know whether an evacuation instruction has been issued or a shelter is open. There is no public feed for that. It links to the front page of the municipality's website.
- A warning is on the page about one to three minutes after JMA issues it. It sends no alerts, so it does not replace the ones on your phone.
- Cancelled and corrected telegrams are handled, but JMA has published no example of one in the new format, and none came in the week that was replayed.
- The list of municipalities is a file. After a merger, run `tools/build_areas.py` again.

## Sources

Warnings: Japan Meteorological Agency, [XML telegrams](https://xml.kishou.go.jp/xmlpull.html), edited and with explanations added. Explanations: see [docs/texts.md](docs/texts.md). Municipalities and their codes: JMA's [area.json](https://www.jma.go.jp/bosai/common/const/area.json). Websites of the municipalities: [Fukuoka Prefecture](https://www.pref.fukuoka.lg.jp/contents/shichoson01.html).

The code is under the MIT License. JMA's data is under its [terms of use](https://www.jma.go.jp/jma/kishou/info/coment.html).
