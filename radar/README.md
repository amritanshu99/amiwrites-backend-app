# AmiRadar

Public project discovery for the AmiVerse portfolio at `/radar`. Each part can be tested independently. No model service, paid scheduler or additional database is required.

## Two-day release plan

| Day | Work | Release check |
| --- | --- | --- |
| 1 | Collect and deduplicate public Show HN launches, build semantic features and an initial ranker, publish an edition, add authenticated profile storage. | Keep the last good edition on failure. Verify account isolation, undo, limits and concurrent changes. |
| 2 | Connect React views, search, feedback and bookmarks to the existing sign-in. Check mobile and desktop, deploy backend before UI and verify live responses. | Production builds, automated tests, a browser session with a test account, and a public feed smoke test. |

## Public feed

The scheduled job in `.github/workflows/amiradar.yml` targets 07:00 India time. GitHub may delay scheduled runs. The collection step reads one public Show HN listing and enriches the results using the HN search API. If one source fails, the other is used. Only fixed HN endpoints are contacted. The code never fetches a project link.

The editor groups launches by topic using high-specificity rules and MiniLM similarity to topic descriptions. It consults up to twelve public HN threads for missing maker notes. The short summary is a high-similarity excerpt from a submission or the submitter's own comment. Entries without evidence retain their title. No account data is passed into this job.

The job writes a single public JSON snapshot to the `radar-data` branch of this repository. A separate publishing job receives a write token, while the collector has read-only access. A failed build leaves the last published file intact. The UI includes an older, dated copy for outages. Never put user profiles or secrets on the feed branch.

## Run locally

Use Python 3.12 on x86-64 Linux. The first invocation downloads two hash-verified public model files to the user's cache. The model is [MiniLM L3](https://huggingface.co/sentence-transformers/paraphrase-MiniLM-L3-v2), released under Apache 2.0. The public content and discussion links come from [Show HN](https://news.ycombinator.com/show).

```sh
python -m pip install -r radar/requirements.txt
python -m unittest discover -s radar
python radar/build.py radar/feed.json
python radar/train.py /tmp/head.json
npm test
```

The final Python command is an offline experiment. It samples eleven historical eight-day windows, deduplicates titles, trains on the earliest 80% and reports evaluation on the newest 20%. Live HN scores and API availability may change. Inspect the metrics before replacing the UI's head.json. The first model measures discussion propensity, with 7,412 training and 1,853 held-out titles, a 10.5% holdout positive rate and ROC AUC of 0.6144. This does not establish personalised performance. No current points, comment counts, or private labels enter the base model's text features.

## Account boundary

GET and PATCH `/api/radar/me` use the same AmiVerse authentication as tasks. The server derives the account ID from the verified session. A revision check and optimistic concurrency guard against overwriting edits made on another device. A profile retains up to 60 bookmarks and 80 ratings. Reset removes interests, ratings and bookmarks. A private ranking head is fit on the device from each account's own history and re-created after any change. Encoder weights are fixed.

For the optional local MongoDB integration test, set RADAR_TEST_MONGO to an isolated loopback database called ami_local_test with an explicit port. The test creates and removes only its own records. Use the normal application MONGO_URI only for running the server.

## Operation

Inspect the latest Publish AmiRadar run if the displayed edition date is old. To roll back, revert the UI commit and then the backend feature commit, preserving user data and the last good edition. No migration of existing accounts is involved.
