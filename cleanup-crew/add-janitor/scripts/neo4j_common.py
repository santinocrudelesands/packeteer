#!/usr/bin/env python3
"""Shared Neo4j helpers for the Add Janitor scripts."""

import hashlib
import json
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

if load_dotenv:
    for candidate in (Path.cwd() / ".env", Path(__file__).resolve().parents[3] / "Memory_Foundry" / ".env"):
        if candidate.is_file():
            load_dotenv(candidate)
            break


def driver():
    from neo4j import GraphDatabase

    missing = [name for name in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD") if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Missing Neo4j environment variable(s): {', '.join(missing)}")
    return GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    )


def database():
    return os.getenv("NEO4J_DATABASE", "neo4j")


def procedure_value(row):
    return {key: row[key] for key in ("name", "definition", "applies_when", "avoid_when", "steps")}


def procedure_key(procedure):
    return hashlib.sha256(json.dumps(procedure, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
