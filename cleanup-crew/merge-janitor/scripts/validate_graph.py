#!/usr/bin/env python3
"""Validate the Merge Janitor's Neo4j graph invariants."""

import argparse
import json
import sys

from neo4j_common import database, driver


CHECKS = {
    "orphan_procedures": """
        MATCH (p:Procedure)
        WHERE NOT (p)<-[:OBSERVED_PROCEDURE]-(:OperationalEpisode)
        RETURN count(p) AS count
    """,
    "episodes_without_procedure": """
        MATCH (e:OperationalEpisode)
        WHERE NOT (e)-[:OBSERVED_PROCEDURE]->(:Procedure)
        RETURN count(e) AS count
    """,
    "invalid_procedures": """
        MATCH (p:Procedure)
        WHERE p.allowed <> true OR p.name IS NULL OR trim(p.name) = ''
           OR p.definition IS NULL OR trim(p.definition) = ''
           OR p.applies_when IS NULL OR p.avoid_when IS NULL OR p.steps IS NULL
           OR p.procedure_key IS NULL OR trim(p.procedure_key) = ''
        RETURN count(p) AS count
    """,
    "duplicate_episode_links": """
        MATCH (e:OperationalEpisode)-[r:OBSERVED_PROCEDURE]->(p:Procedure)
        WITH e, p, count(r) AS links
        WHERE links > 1
        RETURN count(*) AS count
    """,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-orphans", action="store_true", help="Do not fail for unused catalog procedures")
    args = parser.parse_args()
    try:
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                results = {name: session.run(query).single()["count"] for name, query in CHECKS.items()}
    except Exception as error:
        print(f"validation failed: {error}", file=sys.stderr)
        return 1

    failures = {name: count for name, count in results.items() if count}
    if args.allow_orphans:
        failures.pop("orphan_procedures", None)
    output = {"valid": not failures, "checks": results}
    json.dump(output, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
