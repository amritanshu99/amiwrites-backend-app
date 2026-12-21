"""Fit the public starting head offline. No production account data is read."""
import argparse
import json
import re
import time
from pathlib import Path
from urllib.request import urlopen

from encoder import Encoder, MODEL, np

CUTOFF = 1797379200  # fixed upper bound, at least a week before first release
WINDOW = 8 * 86400


def archive(root):
    root.mkdir(exist_ok=True, parents=True)
    for i in range(1, 12):
        file = root / f"set{i}.json"
        end = CUTOFF - (i - 1) * WINDOW
        if not file.exists():
            url = ("https://hn.algolia.com/api/v1/search_by_date?tags=show_hn&hitsPerPage=850"
                   f"&numericFilters=created_at_i%3C{end},created_at_i%3E{end-WINDOW}")
            with urlopen(url, timeout=45) as res:
                hits = json.load(res)["hits"]
            file.write_text(json.dumps([[h["title"], h.get("points"), h.get("num_comments"),
                                         h["objectID"], h["created_at_i"]] for h in hits]))
            time.sleep(2)
        yield from json.loads(file.read_text())


def clean(rows):
    titles, ys, seen = [], [], set()
    for raw, _, comments, _, _ in sorted(rows, key=lambda row: row[4]):
        title = re.sub(r"^Show HN:\s*", "", raw or "", flags=re.I).strip()
        if not title or title.lower() in seen or comments is None:
            continue
        seen.add(title.lower())
        titles.append(title)
        ys.append(int(comments >= 3))
    return titles, np.asarray(ys)


def train(x, y):
    # L2-regularized logistic head over frozen semantic features.
    w = np.zeros(x.shape[1])
    bias = 0.
    for _ in range(240):
        error = (1 / (1 + np.exp(-(x @ w + bias))) - y) / len(y)
        w -= 4 * (x.T @ error + .0006 * w)
        bias -= 2 * np.sum(error)
    return w, bias


def run(args):
    titles, y = clean(archive(args.archive))
    x = Encoder(args.models).encode(titles)
    n = int(.8 * len(y))
    weights, bias = train(x[:n], y[:n])
    scores = x[n:] @ weights + bias
    positive = scores[y[n:] == 1]
    negative = scores[y[n:] == 0]
    auc = (positive[:, None] > negative).mean() + .5 * (positive[:, None] == negative).mean()
    report = {"encoder": MODEL, "target": "At least three HN comments", "train": n,
              "test": len(y) - n, "split": "chronological", "auc": round(float(auc), 4),
              "holdoutPositiveRate": round(float(y[n:].mean()), 4)}
    print(json.dumps(report))
    args.output.write_text(json.dumps({"version": 1, "metrics": report, "bias": round(bias, 6),
                                       "weights": weights.round(6).tolist()}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", type=Path, default=Path.home() / ".cache/amiradar/samples")
    parser.add_argument("--models", type=Path, default=Path.home() / ".cache/amiradar")
    run(parser.parse_args())
