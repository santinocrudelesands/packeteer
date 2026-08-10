import path from "node:path";
import { readFile, realpath } from "node:fs/promises";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const PACKET_DIRECTORY = path.join(process.cwd(), "expertise", "packet");

export default function (pi: ExtensionAPI) {
  let packetPrompt = "";

  pi.on("session_start", async () => {
    // Resolve once: every later read uses this immutable generation directory.
    const snapshot = await realpath(path.join(PACKET_DIRECTORY, ".current"));
    const index = await readFile(path.join(snapshot, "packet-index.json"), "utf8");
    const packetPath = path.relative(process.cwd(), path.join(snapshot, "packet.json"));
    const indexPath = path.relative(process.cwd(), path.join(snapshot, "packet-index.json"));
    packetPrompt = [
      `Operational packet index (JSON) from ${indexPath}:`,
      index,
      "",
      `Use the procedure IDs to decide whether detailed guidance is relevant. Read ${packetPath} when detailed procedure steps or episode evidence are needed. That immutable path and the injected index are one coherent snapshot. Packet files are read-only.`,
    ].join("\n");
  });

  pi.on("before_agent_start", async (event) => {
    if (!packetPrompt) return;
    return { systemPrompt: `${event.systemPrompt}\n\n${packetPrompt}` };
  });
}
