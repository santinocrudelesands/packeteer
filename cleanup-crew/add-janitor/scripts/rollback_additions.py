#!/usr/bin/env python3
"""Remove only explicitly selected synthetic Add Janitor episodes."""

import argparse
import json
import sys

from neo4j_common import database, driver


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode_ids", nargs="+", help="Synthetic episode IDs to remove")
    parser.add_argument("--apply", action="store_true", help="Commit removal; otherwise only preview")
    args = parser.parse_args()
    try:
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                rows = [dict(row) for row in session.run(
                    """
                    MATCH (e:OperationalEpisode)
                    WHERE e.episode_id IN $episode_ids
                    RETURN e.episode_id AS episode_id, e.origin AS origin,
                           e.agent_slug AS agent_slug, e.source_procedure_key AS procedure_key
                    ORDER BY e.episode_id
                    """, episode_ids=args.episode_ids
                )]
                found = {row["episode_id"]: row for row in rows}
                missing = [episode_id for episode_id in args.episode_ids if episode_id not in found]
                if missing:
                    raise ValueError("episode ID(s) not found: " + ", ".join(missing))
                natural = [row["episode_id"] for row in rows if row["origin"] != "add-janitor"]
                if natural:
                    raise ValueError("refusing to remove natural episode(s): " + ", ".join(natural))
                if not args.apply:
                    json.dump({"mode": "dry-run", "would_remove": rows}, sys.stdout, indent=2)
                    sys.stdout.write("\n")
                    return 0
                session.run(
                    """
                    MATCH (e:OperationalEpisode)
                    WHERE e.episode_id IN $episode_ids AND e.origin = 'add-janitor'
                    DETACH DELETE e
                    """, episode_ids=args.episode_ids
                ).consume()
        json.dump({"mode": "apply", "status": "removed", "episode_ids": args.episode_ids}, sys.stdout, indent=2)
        sys.stdout.write("\n")
    except Exception as error:
        print(f"rollback failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
