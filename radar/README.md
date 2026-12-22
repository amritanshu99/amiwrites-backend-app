# AmiRadar

Public project discovery for the AmiVerse portfolio at `/radar`. Each part can be tested independently. No model service, paid scheduler or additional database is required.

## Try it

1. Open [AmiRadar](https://www.amiverse.in/radar). **Daily five** shows a short selection. **Trending** combines activity with age, and **Latest** orders launches by publication time.
2. Try a search such as `AI agents` or select a topic. Searching from Daily five covers the full edition. Each word can match a different part of the title, description, topic or domain. Select **Past 7 days** to include earlier projects. Switch between Latest and Trending without losing the search, date range or topic. **Clear filters** restores the selected period. Daily five returns to the current edition.
3. Select a title to visit the project or the points and comments to read the Hacker News thread. **Similar** shows up to three related launches where there is a match. These features work as a guest.
4. Sign in with your existing AmiVerse account. On mobile, open **Personalise your feed** above the tabs. Pick topics under **Your interests**. Use thumbs up or down to train your private ranking layer. If you started with a guest bookmark or rating, confirm it after signing in.
5. Open **Saved** to revisit bookmarks, liked projects and disliked projects separately. Select an active thumb again to remove a rating. Use **Undo** immediately after a change. Resetting Radar also removes all your bookmarks, so the app asks for confirmation.
6. After rating a project, select **Hide rated** on Latest or Trending to focus on new finds. Bookmarks stay accessible. If a save or rating loses its connection, select **Retry sync**. The reader checks what reached the server and asks for confirmation before repeating a missing change.

## Two-day release plan

| Day | Work | Release check |
| --- | --- | --- |
| 1 | Collect and deduplicate public Show HN launches, build semantic features and an initial ranker, publish an edition, add authenticated profile storage. | Keep the last good edition on failure. Verify account isolation, undo, limits and concurrent changes. |
| 2 | Connect React views, search, feedback and bookmarks to the existing sign-in. Check mobile and desktop, deploy backend before UI and verify live responses. | Production builds, automated tests, a browser session with a test account, and a public feed smoke test. |

## Public feed

The scheduled job in `.github/workflows/amiradar.yml` targets 07:00 India time. Backup checks at 08:47, 12:47 and 18:47 India time skip collection if a successful edition already exists for the day. GitHub may delay scheduled runs. A push to the development branch tests the build without publishing it. Only main can publish. Manual runs and main pushes affecting the collector can refresh an existing edition. The Python build function coordinates two bounded agents. Both use explicit decision rules. Only the editor uses a language encoder. Neither has access to accounts or publishing credentials.

- The scout combines Show HN HTML with the HN search API, checks dates, removes duplicates and consults the newest listing if coverage is low. The newest 20 qualify before the remaining places are assigned by points. A build needs at least five projects and one launch within 36 hours. The scout never follows submitted project URLs.
- The editor assigns topics using specific terms and MiniLM similarity to topic descriptions. It checks candidate sentences against the title, retries missing or weak excerpts using up to twelve HN threads, and stops after three consecutive fetch failures. The only quotes come from the submission or a comment by its author. If no sentence passes the relevance threshold, the listing keeps just its title.

The job writes a single public JSON snapshot to the `radar-data` branch of this repository. A separate publishing job receives a write token, while the collector has read-only access. A failed build leaves the last published file intact. The update uses the previous snapshot’s blob SHA, so a stale run cannot overwrite a newer edition.

The original version 1 stories list still serves up to 60 current projects. The optional archive holds up to 360 additional projects from the seven days ending at the edition timestamp. Coverage grows with each successful edition. Projects are deduplicated by HN ID, normalised title and destination. Counts on archived projects are from their last appearance. Only public story fields are retained. The file must fit within 900,000 bytes. The UI keeps a public cache and a bundled, dated edition for outages. It checks again when the browser reconnects. An open, visible tab rechecks a missing edition every 15 minutes and flags delays 90 minutes after the scheduled time. Never put user profiles or secrets on the feed branch.

The **Similar** control runs on the device. It compares normalised MiniLM vectors by cosine similarity, boosts shared topics and distinctive title terms, and suppresses the same project and disliked results. Each recommendation gives a reason. This is approximate matching within the selected period. A saved project can still find related results after its own edition expires.

## Run locally

Use Python 3.12 on x86-64 Linux. The first invocation downloads two hash-verified public model files to the user's cache. The model is [MiniLM L3](https://huggingface.co/sentence-transformers/paraphrase-MiniLM-L3-v2), released under Apache 2.0. The public content and discussion links come from [Show HN](https://news.ycombinator.com/show).

```sh
python -m pip install -r radar/requirements.txt
python -m unittest discover -s radar
python radar/build.py radar/feed.json
python radar/build.py /tmp/next.json --previous radar/feed.json
python radar/train.py /tmp/head.json
npm test
```

The final Python command is an offline experiment. It samples eleven historical eight-day windows, deduplicates titles, trains on the earliest 80% and reports evaluation on the newest 20%. Live HN scores and API availability may change. Inspect the metrics before replacing the UI's head.json. The first model measures discussion propensity, with 7,412 training and 1,853 held-out titles, a 10.5% holdout positive rate and ROC AUC of 0.6144. This does not establish personalised performance. No current points, comment counts, or private labels enter the base model's text features.

## Account boundary

GET and PATCH `/api/radar/me` use the same AmiVerse authentication as tasks. The server derives the account ID from the verified session. A revision check and optimistic concurrency guard against overwriting edits made on another device. A profile retains up to 60 bookmarks and 80 ratings. Reset removes interests, ratings and bookmarks. A private ranking head is fit on the device from each account's own history and re-created after any change. Encoder weights are fixed.

For the optional local MongoDB integration test, set RADAR_TEST_MONGO to an isolated loopback database called ami_local_test with an explicit port. The test creates and removes only its own records. Use the normal application MONGO_URI only for running the server.

## Operation

Inspect the latest Publish AmiRadar run if the displayed edition date is old. To roll back, revert the UI commit and then the backend feature commit, preserving user data and the last good edition. No migration of existing accounts is involved.
