import path from "node:path";
import { randomUUID } from "node:crypto";
import { mkdir, open, rename } from "node:fs/promises";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const OUTBOX_RELATIVE = path.join("expertise", "irfs", "outbox");
const CATEGORIES = ["workflow", "tooling", "source-selection", "verification", "error-recovery", "coordination"] as const;
const RESULTS = ["worked", "failed", "mixed", "unknown"] as const;

type EpisodeParams = {
  category: string;
  procedure: { name: string; definition: string; applies_when: string[]; avoid_when: string[]; steps: string[] };
  result: string;
  action_taken: string;
  error_encountered: string;
  lesson: string;
  prevention: string;
};

const parameters = {
  type: "object",
  additionalProperties: false,
  required: ["category", "procedure", "result", "action_taken", "error_encountered", "lesson", "prevention"],
  properties: {
    category: { type: "string", enum: [...CATEGORIES] },
    procedure: {
      type: "object", additionalProperties: false,
      required: ["name", "definition", "applies_when", "avoid_when", "steps"],
      properties: {
        name: { type: "string" }, definition: { type: "string" },
        applies_when: { type: "array", items: { type: "string" } },
        avoid_when: { type: "array", items: { type: "string" } },
        steps: { type: "array", items: { type: "string" } },
      },
    },
    result: { type: "string", enum: [...RESULTS] },
    action_taken: { type: "string" }, error_encountered: { type: "string" },
    lesson: { type: "string" }, prevention: { type: "string" },
  },
};

function agentName(cwd: string): string {
  const workspace = path.basename(cwd);
  return workspace === "Workspace" ? path.basename(path.dirname(cwd)) : workspace;
}

function nonEmpty(value: unknown, field: string): asserts value is string {
  if (typeof value !== "string" || value.trim() === "") throw new Error(`${field} must be a non-empty string`);
}

export default function (pi: ExtensionAPI) {
  pi.registerTool({
    name: "record_irfs_episode",
    label: "Record IRFS Episode",
    description: "Record one operational IRFS lesson. Do not include research facts or findings.",
    promptGuidelines: [
      "Use record_irfs_episode once for each meaningful operational error or recovery.",
      "Do not use record_irfs_episode for routine successes or research content.",
    ],
    parameters,
    async execute(_toolCallId, rawParams, _signal, _onUpdate, ctx) {
      const params = rawParams as EpisodeParams;
      if (!CATEGORIES.includes(params.category as typeof CATEGORIES[number])) throw new Error(`Invalid category: ${params.category}`);
      if (!RESULTS.includes(params.result as typeof RESULTS[number])) throw new Error(`Invalid result: ${params.result}`);
      for (const [field, value] of Object.entries(params)) {
        if (field !== "procedure") nonEmpty(value, field);
      }
      if (!params.procedure || typeof params.procedure !== "object") throw new Error("procedure is required");
      for (const field of ["name", "definition"] as const) nonEmpty(params.procedure[field], `procedure.${field}`);
      for (const field of ["applies_when", "avoid_when", "steps"] as const) {
        if (!Array.isArray(params.procedure[field]) || params.procedure[field].length === 0 || params.procedure[field].some((item) => typeof item !== "string" || item.trim() === "")) {
          throw new Error(`procedure.${field} must be a non-empty-string array`);
        }
      }
      const episodeId = randomUUID();
      const event = {
        schema_version: 2,
        subagent_name: agentName(ctx.cwd),
        episode: { episode_id: episodeId, recorded_at: new Date().toISOString(), ...params },
      };
      const outbox = path.resolve(ctx.cwd, OUTBOX_RELATIVE);
      await mkdir(outbox, { recursive: true });
      const temporaryPath = path.join(outbox, `.${episodeId}.json.tmp`);
      const finalPath = path.join(outbox, `${episodeId}.json`);
      const file = await open(temporaryPath, "wx", 0o600);
      try {
        await file.writeFile(`${JSON.stringify(event, null, 2)}\n`, "utf8");
        await file.sync();
      } finally {
        await file.close();
      }
      await rename(temporaryPath, finalPath);
      const directory = await open(outbox, "r");
      try { await directory.sync(); } finally { await directory.close(); }
      return { content: [{ type: "text", text: `Recorded IRFS episode ${episodeId}.` }], details: { episodeId } };
    },
  });
}
