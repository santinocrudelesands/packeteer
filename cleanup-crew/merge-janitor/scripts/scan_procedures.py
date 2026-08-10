#!/usr/bin/env python3
"""Read the Procedure catalog and emit deterministic merge candidates."""

import argparse
import json
import re
import sys
from collections import defaultdict

from neo4j_common import database, driver

STOP_WORDS = {"a", "an", "and", "before", "for", "from", "in", "of", "or", "the", "to", "when"}


def tokens(text):
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP_WORDS and len(word) > 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")

    query = """
    MATCH (p:Procedure)
    OPTIONAL MATCH (e:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(p)
    WITH p, collect(DISTINCT e.episode_id) AS episode_ids
    WHERE p.allowed = true AND p.name IS NOT NULL AND trim(p.name) <> ''
      AND p.definition IS NOT NULL AND trim(p.definition) <> ''
      AND size(p.applies_when) > 0 AND size(p.avoid_when) > 0 AND size(p.steps) > 0
    RETURN p.procedure_key AS procedure_key, p.name AS name, p.definition AS definition,
           p.applies_when AS applies_when, p.avoid_when AS avoid_when, p.steps AS steps,
           p.allowed AS allowed, episode_ids
    ORDER BY p.procedure_key
    LIMIT $limit
    """
    try:
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                records = [dict(record) for record in session.run(query, limit=args.limit)]
    except Exception as error:
        print(f"scan failed: {error}", file=sys.stderr)
        return 1

    candidates = []
    for index, left in enumerate(records):
        left_tokens = tokens(" ".join([left["name"], left["definition"], *left["steps"]]))
        for right in records[index + 1 :]:
            right_tokens = tokens(" ".join([right["name"], right["definition"], *right["steps"]]))
            if not left_tokens or not right_tokens:
                continue
            overlap = len(left_tokens & right_tokens) / min(len(left_tokens), len(right_tokens))
            if overlap >= 0.5:
                candidates.append({
                    "left_key": left["procedure_key"],
                    "right_key": right["procedure_key"],
                    "token_overlap": round(overlap, 3),
                })

    json.dump({"procedures": records, "candidate_pairs": candidates}, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
