import { RealFSProvider, VM } from "@earendil-works/gondolin";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { readFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Type, type Static } from "typebox";

type Account = { name: string; inboxId: string; apiKeyEnv?: string };
type Settings = { "2fa"?: { provider?: string; inboxId?: string; apiKeyEnv?: string; accounts?: Account[] } };
type Params = Static<typeof params>;

const params = Type.Object({
  service: Type.Optional(Type.String({ description: "Site or service requesting the code." })),
  sender: Type.Optional(Type.String({ description: "Sender address or domain filter." })),
  subject: Type.Optional(Type.String({ description: "Subject substring filter." })),
  sinceMinutes: Type.Optional(Type.Integer({ minimum: 1, maximum: 1440, default: 10, description: "Only inspect messages received within this many minutes." })),
  codeLength: Type.Optional(Type.Integer({ minimum: 4, maximum: 10, description: "Expected code length." })),
});

function result(text: string, isError = false) {
  return { content: [{ type: "text" as const, text }], details: {}, ...(isError ? { isError: true } : {}) };
}

const ENV_FILE = process.env.PI_2FA_ENV ?? resolve(dirname(fileURLToPath(import.meta.url)), ".env");
const API_HOST = "api.deadsimple.email";

async function fetchInVm(localCwd: string, url: string, apiKey: string): Promise<{ status: number; body: unknown }> {
  const vm = await VM.create({
    sessionLabel: "placer-ai-2fa",
    vfs: { mounts: { "/workspace": new RealFSProvider(localCwd) } },
    httpHooks: {
      isRequestAllowed: (request) => new URL(request.url).hostname === API_HOST,
      isIpAllowed: (info) => info.hostname === API_HOST,
    },
  });
  try {
    const script = "fetch(process.env.TARGET_URL,{headers:{Authorization:`Bearer ${process.env.API_KEY}`,Accept:'application/json'}}).then(async r=>console.log(JSON.stringify({status:r.status,body:await r.json()}))).catch(e=>{console.error(e);process.exit(1)})";
    const result = await vm.exec(["node", "-e", script], {
      cwd: "/workspace",
      env: { TARGET_URL: url, API_KEY: apiKey },
      stdout: "pipe",
      stderr: "pipe",
    });
    if (result.exitCode !== 0) throw new Error(result.stderr || "2FA request failed inside Gondolin");
    return JSON.parse(result.stdout);
  } finally {
    await vm.close();
  }
}

async function loadLocalEnv(): Promise<void> {
  try {
    const contents = await readFile(ENV_FILE, "utf8");
    for (const line of contents.split(/\\r?\\n/)) {
      const match = line.match(/^\\s*([A-Za-z_][A-Za-z0-9_]*)\\s*=\\s*(.*?)\\s*$/);
      if (!match || match[1] in process.env) continue;
      process.env[match[1]] = match[2].replace(/^['"]|['"]$/g, "");
    }
  } catch { /* .env is optional */ }
}

async function settings(): Promise<Settings["2fa"]> {
  await loadLocalEnv();
  return {
    provider: process.env.DEAD_SIMPLE_EMAIL_PROVIDER ?? "dead-simple-email",
    inboxId: process.env.DEAD_SIMPLE_EMAIL_INBOX_ID,
    apiKeyEnv: process.env.DEAD_SIMPLE_EMAIL_API_KEY_ENV ?? "DEAD_SIMPLE_EMAIL_API_KEY",
  };
}

function field(message: Record<string, unknown>, ...names: string[]): string {
  for (const name of names) {
    const value = message[name];
    if (typeof value === "string") return value;
    if (value && typeof value === "object") {
      const object = value as Record<string, unknown>;
      const nested = object.address ?? object.email ?? object.name;
      if (typeof nested === "string") return nested;
    }
  }
  return "";
}

function codes(text: string, length?: number): string[] {
  const pattern = length
    ? new RegExp(`(?<![\\dA-Za-z])\\d{${length}}(?![\\dA-Za-z])`, "g")
    : /(?<![\dA-Za-z])\d{4,8}(?![\dA-Za-z])/g;
  return [...new Set(text.match(pattern) ?? [])];
}

export default function (pi: ExtensionAPI) {
  pi.registerTool({
    name: "2fa_get_code",
    label: "2FA code",
    description: "Retrieve a recent verification code from the configured Dead Simple Email inbox. Use only with an inbox and signup flow the user is authorized to operate.",
    parameters: params,
    async execute(_id, input: Params) {
      const config = await settings();
      if (config.provider !== "dead-simple-email") {
        return result("Configure DEAD_SIMPLE_EMAIL_INBOX_ID in 2FA/.env.", true);
      }
      const key = process.env[config.apiKeyEnv ?? "DEAD_SIMPLE_EMAIL_API_KEY"];
      if (!key) return result(`Set ${config.apiKeyEnv ?? "DEAD_SIMPLE_EMAIL_API_KEY"} before starting Pi.`, true);
      if (!config.inboxId) return result("Missing DEAD_SIMPLE_EMAIL_INBOX_ID in 2FA/.env.", true);

      const since = Date.now() - (input.sinceMinutes ?? 10) * 60_000;
      const url = `https://api.deadsimple.email/v1/inboxes/${encodeURIComponent(config.inboxId)}/messages`;
      let payload: unknown;
      try {
        const response = await fetchInVm(process.cwd(), url, key);
        if (response.status < 200 || response.status >= 300) throw new Error(`Dead Simple Email returned HTTP ${response.status}`);
        payload = response.body;
      } catch (error) {
        return result(`Unable to read Dead Simple Email inbox: ${error instanceof Error ? error.message : String(error)}`, true);
      }

      const messages = Array.isArray(payload) ? payload : ((payload as Record<string, unknown>)?.messages ?? (payload as Record<string, unknown>)?.data ?? []);
      if (!Array.isArray(messages)) return result("Unexpected message-list response from Dead Simple Email.", true);
      const matches: Array<{ code: string; date: Date; from: string; subject: string }> = [];
      for (const item of messages) {
        if (!item || typeof item !== "object") continue;
        const message = item as Record<string, unknown>;
        const from = field(message, "from", "sender", "from_email");
        const subject = field(message, "subject");
        const body = field(message, "text", "text_body", "body", "html", "html_body");
        const dateText = field(message, "received_at", "receivedAt", "created_at", "date", "timestamp");
        const date = new Date(dateText);
        if (!Number.isFinite(date.getTime()) || date.getTime() < since) continue;
        if (input.sender && !from.toLowerCase().includes(input.sender.toLowerCase())) continue;
        if (input.subject && !subject.toLowerCase().includes(input.subject.toLowerCase())) continue;
        for (const code of codes(`${subject}\n${body}`, input.codeLength)) matches.push({ code, date, from, subject });
      }
      if (!matches.length) return result(`No ${input.codeLength ? `${input.codeLength}-digit ` : ""}verification code found in the last ${input.sinceMinutes ?? 10} minutes.`);
      matches.sort((a, b) => {
        const score = (item: typeof matches[number]) => item.date.getTime() + (/verification|verify|security|otp|code|login|sign[- ]?in/i.test(`${item.subject} ${item.from}`) ? 1e12 : 0) + (input.service && `${item.subject} ${item.from}`.toLowerCase().includes(input.service.toLowerCase()) ? 1e13 : 0);
        return score(b) - score(a);
      });
      const selected = matches[0];
      return result(JSON.stringify({ code: selected.code, receivedAt: selected.date.toISOString(), from: selected.from, subject: selected.subject }));
    },
  });

  pi.registerCommand("2fa", {
    description: "Show 2FA configuration help",
    handler: async (_args, ctx) => ctx.ui.notify("Configure 2FA/.env with DEAD_SIMPLE_EMAIL_INBOX_ID and DEAD_SIMPLE_EMAIL_API_KEY.", "info"),
  });
}
