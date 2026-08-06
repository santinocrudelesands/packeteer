# Packeteer reconciler

This generic Gondolin agent reconciles exactly one `example_subagents/<agent>/expertise/packet/packet.json`. The host `Memory_Foundry/packeteer_monitor.py` is the normal entry point: it routes only the agent's `operational-memory-<agent>` records, removes Neo4j credentials, and uses the packet directory as the complete VM workspace.

Packets contain reusable operational process memory only. Financial research content is prohibited, and the host rolls back packets that fail the closed-schema deterministic firewall.

For a manual isolated run (without Neo4j access):

```bash
./Packeteer_Subagent/scripts/packeteer.sh equity-fundamentals "<operational change report>"
```

See `Memory_Foundry/README.md` for the supported ten-agent pipeline.
