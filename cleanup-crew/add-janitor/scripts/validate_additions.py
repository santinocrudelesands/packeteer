#!/usr/bin/env python3
"""Validate provenance and relationships of synthetic Add Janitor episodes."""

import argparse
import json
import sys

from neo4j_common import database, driver

CHECKS = {
    "wrong_group": """
        MATCH (a:Agent)-[:RECORDED]->(e:OperationalEpisode)
        WHERE e.origin = 'add-janitor' AND e.group_id <> 'operational-memory-' + a.slug
        RETURN count(e) AS count
    """,
    "missing_procedure_link": """
        MATCH (e:OperationalEpisode)
        WHERE e.origin = 'add-janitor' AND NOT (e)-[:OBSERVED_PROCEDURE]->(:Procedure)
        RETURN count(e) AS count
    """,
    "wrong_source_key": """
        MATCH (e:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(p:Procedure)
        WHERE e.origin = 'add-janitor' AND e.source_procedure_key <> p.procedure_key
        RETURN count(e) AS count
    """,
    "missing_source_provenance": """
        MATCH (e:OperationalEpisode)
        WHERE e.origin = 'add-janitor' AND e.source_episode_ids IS NULL
        RETURN count(e) AS count
    """,
    "missing_connection_reason": """
        MATCH (e:OperationalEpisode)
        WHERE e.origin = 'add-janitor' AND (e.connection_reason IS NULL OR trim(e.connection_reason) = '')
        RETURN count(e) AS count
    """,
    "non_unknown_result": """
        MATCH (e:OperationalEpisode)
        WHERE e.origin = 'add-janitor' AND e.result <> 'unknown'
        RETURN count(e) AS count
    """,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                results = {name: session.run(query).single()["count"] for name, query in CHECKS.items()}
    except Exception as error:
        print(f"validation failed: {error}", file=sys.stderr)
        return 1
    failures = {name: count for name, count in results.items() if count}
    json.dump({"valid": not failures, "checks": results}, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
