# Packeteer subagent

This is a separate agent from `Example_Subagent`. Its Gondolin workspace is deliberately the packet directory only:

```text
/workspace/packet.json
```

It receives read-only Neo4j change reports from `Memory_Foundry/packeteer_monitor.py` and may update only that packet. It does not load the Example_Subagent's IRFS skill or testing instructions.

Install the Gondolin extension dependencies once:

```bash
cd Packeteer_Subagent/.pi/extensions/gondolin
npm install --ignore-scripts
```

The normal entry point, from the project root, is:

```bash
./scripts/packeteer-reconcile.sh
```

For a manual isolated session:

```bash
./Packeteer_Subagent/scripts/packeteer.sh "Reconcile the packet from the supplied report."
```
