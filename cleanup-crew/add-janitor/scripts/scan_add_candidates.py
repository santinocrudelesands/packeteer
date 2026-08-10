#!/usr/bin/env python3
"""Read procedures and capabilities, producing review candidates without writing."""

import argparse
import json
import re
import sys
from pathlib import Path

from neo4j_common import database, driver


GENERIC_CAPABILITIES = {
    "read", "write", "edit", "bash", "grep", "find", "ls",
    "irfs", "python", "shell", "json", "csv",
}


def words(value):
    return {word for word in re.findall(r"[a-z0-9]+", value.lower()) if len(word) > 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capabilities", help="Capabilities JSON file")
    args = parser.parse_args()
    try:
        catalog = json.loads(Path(args.capabilities).read_text(encoding="utf-8"))
        agents = catalog["agents"]
        if not isinstance(agents, list):
            raise ValueError("catalog agents must be an array")
        with driver() as neo4j:
            with neo4j.session(database=database()) as session:
                rows = [dict(row) for row in session.run(
                    """
                    MATCH (p:Procedure)
                    WHERE p.allowed = true AND p.name IS NOT NULL AND trim(p.name) <> ''
                      AND p.definition IS NOT NULL AND trim(p.definition) <> ''
                      AND size(p.applies_when) > 0 AND size(p.avoid_when) > 0 AND size(p.steps) > 0
                    OPTIONAL MATCH (e:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(p)
                    RETURN p.procedure_key AS procedure_key, p.name AS name,
                           p.definition AS definition, p.applies_when AS applies_when,
                           p.avoid_when AS avoid_when, p.steps AS steps,
                           collect(DISTINCT e.episode_id) AS source_episode_ids
                    ORDER BY p.procedure_key
                    """
                )]
                existing = {(row["agent_slug"], row["procedure_key"]) for row in session.run(
                    """
                    MATCH (a:Agent)-[:RECORDED]->(:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(p:Procedure)
                    RETURN a.slug AS agent_slug, p.procedure_key AS procedure_key
                    """
                )}
    except Exception as error:
        print(f"scan failed: {error}", file=sys.stderr)
        return 1

    candidates = []
    for procedure in rows:
        procedure_words = words(" ".join([procedure["name"], procedure["definition"], *procedure["steps"]]))
        for agent in agents:
            name = agent.get("name")
            capabilities = set(agent.get("tools", [])) | set(agent.get("skills", []))
            meaningful_capabilities = capabilities - GENERIC_CAPABILITIES
            capability_words = words(" ".join(meaningful_capabilities))
            overlap = sorted(procedure_words & capability_words)
            # This is deliberately conservative. Generic tool overlap is not
            # evidence that a procedure is relevant, and the janitor should
            # not flood semantic review with every agent/procedure pair.
            if overlap and (name, procedure["procedure_key"]) not in existing:
                candidates.append({
                    "agent": name,
                    "procedure_key": procedure["procedure_key"],
                    "source_episode_ids": [item for item in procedure["source_episode_ids"] if item],
                    "shared_capabilities": sorted(meaningful_capabilities),
                    "lexical_signals": overlap,
                    "review_required": True,
                })

    json.dump({"candidates": candidates}, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
