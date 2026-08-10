#!/usr/bin/env python3
"""Apply a reviewed Add Janitor connection plan; dry-run is the default."""

import argparse
import json
import sys
import uuid
from pathlib import Path

from neo4j_common import database, driver, procedure_key, procedure_value

NAMESPACE = uuid.UUID("8d4c7f9c-30d9-4d6c-a0e2-5a7e6cf80d5a")


def load_plan(path):
    plan = json.loads(Path(path).read_text(encoding="utf-8"))
    if set(plan) != {"connections"} or not isinstance(plan["connections"], list):
        raise ValueError("plan must contain exactly a connections array")
    for connection in plan["connections"]:
        if set(connection) != {"agent", "procedure_key", "source_episode_ids", "reason"}:
            raise ValueError("each connection must contain agent, procedure_key, source_episode_ids, and reason")
        if not all(isinstance(connection[key], str) and connection[key] for key in ("agent", "procedure_key", "reason")):
            raise ValueError("agent, procedure_key, and reason must be non-empty strings")
        if not isinstance(connection["source_episode_ids"], list) or not all(isinstance(item, str) for item in connection["source_episode_ids"]):
            raise ValueError("source_episode_ids must be an array of strings")
    return plan


def episode_id(agent, procedure_key):
    return str(uuid.uuid5(NAMESPACE, f"{agent}\0{procedure_key}"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="Reviewed JSON connection plan")
    parser.add_argument("--apply", action="store_true", help="Commit additions; otherwise only preview")
    args = parser.parse_args()
    try:
        plan = load_plan(args.plan)
        additions = []
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                for connection in plan["connections"]:
                    synthetic_id = episode_id(connection["agent"], connection["procedure_key"])
                    row = session.run(
                        """
                        MATCH (a:Agent {slug: $agent})
                        MATCH (p:Procedure {procedure_key: $procedure_key})
                        OPTIONAL MATCH (e:OperationalEpisode {episode_id: $episode_id})
                        RETURN a.slug AS agent_slug, p.procedure_key AS procedure_key,
                               p.name AS name, p.definition AS definition,
                               p.applies_when AS applies_when, p.avoid_when AS avoid_when, p.steps AS steps,
                               p.allowed AS allowed, e.origin AS origin,
                               e.episode_id AS existing_episode_id
                        """, agent=connection["agent"], procedure_key=connection["procedure_key"], episode_id=synthetic_id
                    ).single()
                    if row is None:
                        raise ValueError(f"agent or procedure not found: {connection['agent']} / {connection['procedure_key']}")
                    if row["allowed"] is not True:
                        raise ValueError(f"procedure is not allowed: {connection['procedure_key']}")
                    if procedure_key(procedure_value(row)) != row["procedure_key"]:
                        raise ValueError(f"procedure has non-canonical identity: {connection['procedure_key']}")
                    if row["existing_episode_id"] and row["origin"] != "add-janitor":
                        raise ValueError(f"episode ID collision with a natural episode: {synthetic_id}")
                    additions.append({
                        "agent": connection["agent"],
                        "procedure_key": connection["procedure_key"],
                        "episode_id": synthetic_id,
                        "source_episode_ids": connection["source_episode_ids"],
                        "reason": connection["reason"],
                        "procedure": procedure_value(row),
                    })
                if not args.apply:
                    json.dump({"mode": "dry-run", "additions": additions}, sys.stdout, indent=2)
                    sys.stdout.write("\n")
                    return 0

                tx = session.begin_transaction()
                try:
                    for item in additions:
                        result = tx.run(
                            """
                            MATCH (a:Agent {slug: $agent})
                            MATCH (p:Procedure {procedure_key: $procedure_key})
                            WHERE p.allowed = true AND p.name=$procedure_name
                              AND p.definition=$procedure_definition AND p.applies_when=$procedure_applies_when
                              AND p.avoid_when=$procedure_avoid_when AND p.steps=$procedure_steps
                            MERGE (e:OperationalEpisode {episode_id: $episode_id})
                            ON CREATE SET e.agent_slug = $agent,
                                          e.group_id = $group_id,
                                          e.category = 'coordination',
                                          e.result = 'unknown',
                                          e.action_taken = 'Connected an existing operational procedure to a compatible agent.',
                                          e.error_encountered = '',
                                          e.lesson = p.definition,
                                          e.prevention = p.definition,
                                          e.recorded_at = datetime(),
                                          e.origin = 'add-janitor',
                                          e.source_procedure_key = p.procedure_key,
                                          e.source_episode_ids = $source_episode_ids,
                                          e.connection_reason = $reason
                            ON MATCH SET e.source_episode_ids = $source_episode_ids,
                                          e.connection_reason = $reason
                            WITH a, e, p
                            WHERE e.agent_slug = a.slug AND e.group_id = $group_id
                              AND e.origin = 'add-janitor' AND p.allowed = true
                            MERGE (a)-[:RECORDED]->(e)
                            MERGE (e)-[:OBSERVED_PROCEDURE]->(p)
                            RETURN e.episode_id AS episode_id
                            """, agent=item["agent"], group_id=f"operational-memory-{item['agent']}",
                            procedure_key=item["procedure_key"], episode_id=item["episode_id"],
                            source_episode_ids=item["source_episode_ids"], reason=item["reason"],
                            **{f"procedure_{key}": value for key, value in item["procedure"].items()},
                        ).single()
                        if result is None:
                            raise ValueError(f"apply precondition changed: {item['agent']} / {item['procedure_key']}")
                    tx.commit()
                except Exception:
                    tx.rollback()
                    raise
        json.dump({"mode": "apply", "status": "applied", "additions": additions}, sys.stdout, indent=2)
        sys.stdout.write("\n")
    except Exception as error:
        print(f"add failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
