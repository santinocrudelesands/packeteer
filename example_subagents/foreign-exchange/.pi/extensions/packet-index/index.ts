import path from "node:path";
import { readFile } from "node:fs/promises";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const INDEX_PATH = path.join(process.cwd(), "expertise", "packet", "packet-index.json");

export default function (pi: ExtensionAPI) {
  let packetPrompt = "";

  pi.on("session_start", async () => {
    const index = await readFile(INDEX_PATH, "utf8");
    packetPrompt = [
      "Operational packet index (JSON) from expertise/packet/packet-index.json:",
      index,
      "",
      "Use the procedure IDs to decide whether detailed guidance is relevant. Read expertise/packet/packet.json when detailed procedure steps or episode evidence are needed. Both packet files are read-only.",
    ].join("\n");
  });

  pi.on("before_agent_start", async (event) => {
    if (!packetPrompt) return;
    return { systemPrompt: `${event.systemPrompt}\n\n${packetPrompt}` };
  });
}
