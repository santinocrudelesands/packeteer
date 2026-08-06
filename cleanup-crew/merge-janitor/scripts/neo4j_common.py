#!/usr/bin/env python3
"""Shared Neo4j connection and procedure helpers for the Merge Janitor."""

import os
import re
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # Optional when environment variables are already exported.
    load_dotenv = None

if load_dotenv:
    for candidate in (Path.cwd() / ".env", Path(__file__).resolve().parents[5] / "Memory_Foundry" / ".env"):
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


def procedure_key(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
