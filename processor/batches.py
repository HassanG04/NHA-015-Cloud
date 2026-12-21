"""Durable raw file offsets. A processed object is an immutable load manifest."""
from itertools import zip_longest
import hashlib
import json
import logging
import time
from botocore.exceptions import ClientError


def keys(client, bucket, prefix):
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    for page in pages:
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith(".json") and not key.endswith("seen_links.json"):
                yield key


def process(client, bucket, language, normalize, enrich, limit, delay=0):
    state_key = f"processed/{language}/progress.json"
    try:
        obj = client.get_object(Bucket=bucket, Key=state_key)
        progress = json.loads(obj["Body"].read())
        guard = {"IfMatch": obj["ETag"]}
    except client.exceptions.NoSuchKey:
        progress = {"files": {}, "urls": []}
        guard = {"IfNoneMatch": "*"}
    seen = set(progress["urls"])
    count = 0
    failed = False
    # Rotate publishers across capped runs. An active feed must not starve the others.
    queues = {}
    for key in keys(client, bucket, f"raw/{language}/"):
        if progress["files"].get(key) != -1:
            queues.setdefault(key.split("/")[2], []).append(key)
    previous = progress.get("last_source", "")
    order = sorted(queues, key=lambda source: (source <= previous, source))
    pending = (item for group in zip_longest(*(queues[source] for source in order))
               for item in group if item)
    for key in pending:
        offset = progress["files"].get(key, 0)
        raw = json.loads(client.get_object(Bucket=bucket, Key=key)["Body"].read())
        rows = raw if isinstance(raw, list) else [raw]
        start = offset
        enriched = []
        for row in rows[start:]:
            url = row.get("url")
            if not url:
                raise ValueError(f"Missing URL in {key}")
            if url not in seen:
                if count >= limit:
                    break
                if delay and count and count % 10 == 0:
                    time.sleep(delay)
                normalize(row)
                summary, sentiment = enrich(row)
                count += 1
                if not summary and (row.get("full_text") or row.get("summary")):
                    logging.error("Enrichment failed for %s at offset %s", key, offset)
                    failed = True
                    break
                row.update(summary=summary or "", sentiment=sentiment, language=language)
                enriched.append(row)
                seen.add(url)
            offset += 1
        if enriched:
            digest = hashlib.sha256(key.encode()).hexdigest()
            manifest = {"raw": key, "start": start, "end": offset, "rows": enriched}
            try:
                client.put_object(Bucket=bucket, Key=f"processed/{language}/batches/{digest}-{start}-{offset}.json",
                                  Body=json.dumps(manifest).encode(), IfNoneMatch="*")
            except ClientError as exc:
                if exc.response["Error"]["Code"] != "PreconditionFailed":
                    raise
        progress["last_source"] = key.split("/")[2]
        progress["files"][key] = -1 if offset == len(rows) else offset
        progress["urls"] = sorted(seen)
        result = client.put_object(Bucket=bucket, Key=state_key, Body=json.dumps(progress).encode(), **guard)
        guard = {"IfMatch": result["ETag"]}
        if count >= limit:
            break
    if failed:
        raise RuntimeError("Unprocessed articles retained for retry")

