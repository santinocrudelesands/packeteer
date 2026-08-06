#!/usr/bin/env python3
"""Apply a reviewed procedure merge plan; dry-run is the default."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from neo4j_common import database, driver, procedure_key


def load_plan(path):
    with Path(path).open(encoding="utf-8") as stream:
        plan = json.load(stream)
    required = {"survivor_key", "replacement_text", "retired_keys"}
    if set(plan) != required or not isinstance(plan["retired_keys"], list):
        raise ValueError("plan must contain exactly survivor_key, replacement_text, and retired_keys")
    if not isinstance(plan["survivor_key"], str) or not plan["survivor_key"]:
        raise ValueError("survivor_key must be non-empty")
    if not isinstance(plan["replacement_text"], str) or not plan["replacement_text"].strip():
        raise ValueError("replacement_text must be non-empty")
    if not plan["retired_keys"] or any(not isinstance(key, str) or not key for key in plan["retired_keys"]):
        raise ValueError("retired_keys must contain at least one non-empty key")
    if plan["survivor_key"] in plan["retired_keys"] or len(set(plan["retired_keys"])) != len(plan["retired_keys"]):
        raise ValueError("survivor_key must be distinct from unique retired_keys")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="Reviewed JSON merge plan")
    parser.add_argument("--apply", action="store_true", help="Commit the merge; otherwise only preview")
    args = parser.parse_args()
    try:
        plan = load_plan(args.plan)
        canonical_key = procedure_key(plan["replacement_text"])
        if not canonical_key:
            raise ValueError("replacement_text produces an empty procedure key")
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                keys = [plan["survivor_key"], *plan["retired_keys"]]
                rows = [dict(row) for row in session.run(
                    """
                    MATCH (p:Procedure)
                    WHERE p.procedure_key IN $keys
                    OPTIONAL MATCH (e:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(p)
                    WITH p, collect(DISTINCT e.episode_id) AS episode_ids,
                         size((p)--()) AS relationship_count
                    RETURN p.procedure_key AS procedure_key, p.text AS text,
                           p.allowed AS allowed, relationship_count, episode_ids
                    """, keys=keys)]
                found = {row["procedure_key"]: row for row in rows}
                missing = [key for key in keys if key not in found]
                if missing:
                    raise ValueError(f"procedure key(s) not found: {', '.join(missing)}")
                if any(found[key]["allowed"] is not True for key in keys):
                    raise ValueError("all procedures must have allowed=true")
                retired_with_unexpected_links = [
                    key for key in plan["retired_keys"] if found[key]["relationship_count"] != len(found[key]["episode_ids"])
                ]
                if retired_with_unexpected_links:
                    raise ValueError("retired procedure has unexpected relationships: " + ", ".join(retired_with_unexpected_links))
                collision = session.run(
                    """
                    MATCH (p:Procedure {procedure_key: $key})
                    WHERE p.procedure_key <> $survivor AND NOT p.procedure_key IN $retired
                    RETURN count(p) AS count
                    """, key=canonical_key, survivor=plan["survivor_key"], retired=plan["retired_keys"]
                ).single()["count"]
                if collision:
                    raise ValueError(f"replacement key already belongs to another procedure: {canonical_key}")

                preview = {
                    "mode": "apply" if args.apply else "dry-run",
                    "survivor_key": plan["survivor_key"],
                    "replacement_key": canonical_key,
                    "replacement_text": plan["replacement_text"].strip(),
                    "retired_keys": plan["retired_keys"],
                    "episode_ids": sorted({episode for key in keys for episode in found[key]["episode_ids"] if episode}),
                }
                if not args.apply:
                    json.dump(preview, sys.stdout, indent=2)
                    sys.stdout.write("\n")
                    return 0

                if canonical_key in plan["retired_keys"]:
                    raise ValueError("replacement key must not equal a retired key")
                provenance = [{"key": key, "text": found[key]["text"], "episode_ids": found[key]["episode_ids"]} for key in plan["retired_keys"]]
                provenance_json = json.dumps({
                    "merged_at": datetime.now(timezone.utc).isoformat(),
                    "survivor_before": {"key": plan["survivor_key"], "text": found[plan["survivor_key"]]["text"]},
                    "sources": provenance,
                }, sort_keys=True)
                tx = session.begin_transaction()
                try:
                    tx.run(
                        """
                        MATCH (survivor:Procedure {procedure_key: $survivor_key})
                        SET survivor.text = $text, survivor.procedure_key = $replacement_key,
                            survivor.category = 'catalog', survivor.allowed = true,
                            survivor.merged_from_json = $provenance
                        """, survivor_key=plan["survivor_key"], replacement_key=canonical_key,
                        text=plan["replacement_text"].strip(), provenance=provenance_json,
                    ).consume()
                    for retired_key in plan["retired_keys"]:
                        tx.run(
                            """
                            MATCH (survivor:Procedure {procedure_key: $survivor_key})
                            MATCH (retired:Procedure {procedure_key: $retired_key})
                            OPTIONAL MATCH (episode:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(retired)
                            WITH survivor, retired, collect(DISTINCT episode) AS episodes
                            FOREACH (episode IN episodes | MERGE (episode)-[:OBSERVED_PROCEDURE]->(survivor))
                            WITH retired
                            MATCH (episode:OperationalEpisode)-[link:OBSERVED_PROCEDURE]->(retired)
                            DELETE link
                            WITH retired
                            WHERE NOT (retired)--()
                            DELETE retired
                            """, survivor_key=canonical_key, retired_key=retired_key,
                        ).consume()
                    tx.commit()
                except Exception:
                    tx.rollback()
                    raise
                preview["status"] = "applied"
                json.dump(preview, sys.stdout, indent=2)
                sys.stdout.write("\n")
    except Exception as error:
        print(f"merge failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
