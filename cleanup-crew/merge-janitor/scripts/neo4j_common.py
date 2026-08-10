#!/usr/bin/env python3
"""Shared Neo4j connection and canonical procedure helpers."""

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
    return GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]))


def database():
    return os.getenv("NEO4J_DATABASE", "neo4j")


def validate_procedure(value):
    keys = {"name", "definition", "applies_when", "avoid_when", "steps"}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("procedure must contain exactly the rich procedure fields")
    if not all(isinstance(value[key], str) and value[key].strip() for key in ("name", "definition")):
        raise ValueError("procedure name and definition must be non-empty")
    if not all(isinstance(value[key], list) and value[key] and all(isinstance(item, str) and item.strip() for item in value[key])
               for key in ("applies_when", "avoid_when", "steps")):
        raise ValueError("procedure conditions and steps must be non-empty string arrays")
    return value


def procedure_key(procedure):
    validate_procedure(procedure)
    encoded = json.dumps(procedure, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()
