#!/usr/bin/env python3
"""Apply a reviewed rich-procedure merge plan; dry-run is the default."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from neo4j_common import database, driver, procedure_key, validate_procedure

FIELDS = ("name", "definition", "applies_when", "avoid_when", "steps")


def load_plan(path):
    plan = json.loads(Path(path).read_text(encoding="utf-8"))
    if set(plan) != {"survivor_key", "replacement_procedure", "retired_keys"}:
        raise ValueError("plan must contain exactly survivor_key, replacement_procedure, and retired_keys")
    if not isinstance(plan["survivor_key"], str) or not plan["survivor_key"]:
        raise ValueError("survivor_key must be non-empty")
    validate_procedure(plan["replacement_procedure"])
    retired = plan["retired_keys"]
    if (not isinstance(retired, list) or not retired
            or any(not isinstance(key, str) or not key for key in retired)
            or plan["survivor_key"] in retired or len(set(retired)) != len(retired)):
        raise ValueError("retired_keys must be unique, non-empty, and distinct from survivor_key")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        plan = load_plan(args.plan)
        replacement = plan["replacement_procedure"]
        canonical_key = procedure_key(replacement)
        if canonical_key in plan["retired_keys"]:
            raise ValueError("replacement identity must not belong to a retired procedure")
        keys = [plan["survivor_key"], *plan["retired_keys"]]
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                rows = [dict(row) for row in session.run("""
                    MATCH (p:Procedure) WHERE p.procedure_key IN $keys
                    OPTIONAL MATCH (e:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(p)
                    WITH p, collect(DISTINCT e.episode_id) AS episode_ids, size((p)--()) AS relationship_count
                    RETURN p.procedure_key AS procedure_key, p.name AS name, p.definition AS definition,
                           p.applies_when AS applies_when, p.avoid_when AS avoid_when, p.steps AS steps,
                           p.allowed AS allowed, relationship_count, episode_ids
                """, keys=keys)]
                found = {row["procedure_key"]: row for row in rows}
                missing = [key for key in keys if key not in found]
                if missing:
                    raise ValueError(f"procedure key(s) not found: {', '.join(missing)}")
                if any(found[key]["allowed"] is not True for key in keys):
                    raise ValueError("all procedures must have allowed=true")
                if any(procedure_key({field: found[key][field] for field in FIELDS}) != key for key in keys):
                    raise ValueError("source procedure has non-canonical identity")
                unexpected = [key for key in plan["retired_keys"]
                              if found[key]["relationship_count"] != len(found[key]["episode_ids"])]
                if unexpected:
                    raise ValueError("retired procedure has unexpected relationships: " + ", ".join(unexpected))
                collision = session.run("""
                    MATCH (p:Procedure {procedure_key: $key})
                    WHERE NOT p.procedure_key IN $merge_keys RETURN count(p) AS count
                """, key=canonical_key, merge_keys=keys).single()["count"]
                if collision:
                    raise ValueError(f"replacement key already belongs to another procedure: {canonical_key}")
                preview = {"mode": "apply" if args.apply else "dry-run", "survivor_key": plan["survivor_key"],
                           "replacement_key": canonical_key, "replacement_procedure": replacement,
                           "retired_keys": plan["retired_keys"],
                           "episode_ids": sorted({episode for key in keys for episode in found[key]["episode_ids"] if episode})}
                if not args.apply:
                    json.dump(preview, sys.stdout, indent=2); sys.stdout.write("\n")
                    return 0
                provenance = json.dumps({
                    "merged_at": datetime.now(timezone.utc).isoformat(),
                    "sources": [{"key": key, "procedure": {field: found[key][field] for field in FIELDS},
                                 "episode_ids": found[key]["episode_ids"]} for key in keys],
                }, sort_keys=True)
                tx = session.begin_transaction()
                try:
                    result = tx.run("""
                        MATCH (survivor:Procedure {procedure_key: $survivor_key})
                        WHERE survivor.allowed = true AND survivor.name=$old_name
                          AND survivor.definition=$old_definition AND survivor.applies_when=$old_applies_when
                          AND survivor.avoid_when=$old_avoid_when AND survivor.steps=$old_steps
                        SET survivor.procedure_key=$replacement_key, survivor.name=$name,
                            survivor.definition=$definition, survivor.applies_when=$applies_when,
                            survivor.avoid_when=$avoid_when, survivor.steps=$steps,
                            survivor.allowed=true, survivor.merged_from_json=$provenance
                        RETURN survivor.procedure_key AS key
                    """, survivor_key=plan["survivor_key"], replacement_key=canonical_key,
                       provenance=provenance, **replacement,
                       **{f"old_{field}": found[plan["survivor_key"]][field] for field in FIELDS}).single()
                    if result is None:
                        raise ValueError("survivor changed before apply")
                    for retired_key in plan["retired_keys"]:
                        result = tx.run("""
                            MATCH (survivor:Procedure {procedure_key: $survivor_key})
                            MATCH (retired:Procedure {procedure_key: $retired_key})
                            WHERE retired.allowed = true AND retired.name=$old_name
                              AND retired.definition=$old_definition AND retired.applies_when=$old_applies_when
                              AND retired.avoid_when=$old_avoid_when AND retired.steps=$old_steps
                            OPTIONAL MATCH (episode:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(retired)
                            WITH survivor, retired, collect(DISTINCT episode) AS episodes
                            FOREACH (episode IN episodes | MERGE (episode)-[:OBSERVED_PROCEDURE]->(survivor))
                            WITH retired, size(episodes) AS moved
                            OPTIONAL MATCH (:OperationalEpisode)-[link:OBSERVED_PROCEDURE]->(retired)
                            DELETE link
                            WITH retired, moved WHERE NOT (retired)--()
                            DELETE retired RETURN moved
                        """, survivor_key=canonical_key, retired_key=retired_key,
                           **{f"old_{field}": found[retired_key][field] for field in FIELDS}).single()
                        if result is None:
                            raise ValueError(f"retired procedure changed before apply: {retired_key}")
                    tx.commit()
                except Exception:
                    tx.rollback()
                    raise
                preview["status"] = "applied"
                json.dump(preview, sys.stdout, indent=2); sys.stdout.write("\n")
    except Exception as error:
        print(f"merge failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
