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

const DEFAULT_ENV_FILE = resolve(dirname(fileURLToPath(import.meta.url)), ".env");
const WORKSPACE_ENV_FILE = resolve(process.cwd(), ".pi/extensions/2FA/.env");
const ENV_FILES = [...new Set([
  process.env.PI_2FA_ENV,
  DEFAULT_ENV_FILE,
  WORKSPACE_ENV_FILE,
].filter((value): value is string => Boolean(value)))];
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
      // Buffer the streams so ExecResult.stdout/stderr contain the command output.
      // "pipe" is for streaming consumption and leaves the result buffers empty.
      stdout: "buffer",
      stderr: "buffer",
    });
    if (result.exitCode !== 0) throw new Error(result.stderr || "2FA request failed inside Gondolin");
    return JSON.parse(result.stdout);
  } finally {
    await vm.close();
  }
}

async function loadLocalEnv(): Promise<void> {
  for (const envFile of ENV_FILES) {
    try {
      const contents = await readFile(envFile, "utf8");
      for (const line of contents.split(/\r?\n/)) {
        const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
        if (!match || match[1] in process.env) continue;
        process.env[match[1]] = match[2].replace(/^['"]|['"]$/g, "");
      }
      return;
    } catch {
      // Try the next known host-side location.
    }
  }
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

function activationLinks(text: string): string[] {
  const decoded = text
    .replace(/&amp;/gi, "&")
    .replace(/&quot;/gi, '"')
    .replace(/&#x27;|&#39;/gi, "'");
  const candidates = [
    ...[...decoded.matchAll(/href\s*=\s*["']([^"']+)["']/gi)].map((match) => match[1]),
    ...(decoded.match(/https?:\/\/[^\s<>"']+/gi) ?? []),
  ];
  return [...new Set(candidates)].filter((candidate) => {
    try {
      const url = new URL(candidate);
      return url.protocol === "https:" && (url.hostname === "placer.ai" || url.hostname.endsWith(".placer.ai"));
    } catch {
      return false;
    }
  });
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

      const envelope = payload as Record<string, unknown>;
      const data = envelope && typeof envelope.data === "object" && envelope.data !== null
        ? envelope.data as Record<string, unknown>
        : undefined;
      const messages = Array.isArray(payload)
        ? payload
        : (envelope?.messages ?? data?.messages ?? envelope?.data ?? []);
      if (!Array.isArray(messages)) return result("Unexpected message-list response from Dead Simple Email.", true);
      const matches: Array<{ code: string; date: Date; from: string; subject: string }> = [];
      for (const item of messages) {
        if (!item || typeof item !== "object") continue;
        const message = item as Record<string, unknown>;
        const from = field(message, "from", "sender", "from_email");
        const subject = field(message, "subject");
        const body = field(message, "text", "text_body", "body", "html", "html_body", "snippet");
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

  pi.registerTool({
    name: "2fa_get_activation_link",
    label: "2FA activation link",
    description: "Retrieve a recent Placer account-confirmation link from the configured inbox. Open the returned link with agent_browser to activate the authorized account.",
    parameters: Type.Object({
      sender: Type.Optional(Type.String({ description: "Sender address or domain filter." })),
      subject: Type.Optional(Type.String({ description: "Subject substring filter." })),
      sinceMinutes: Type.Optional(Type.Integer({ minimum: 1, maximum: 1440, default: 30, description: "Only inspect messages received within this many minutes." })),
    }),
    async execute(_id, input: { sender?: string; subject?: string; sinceMinutes?: number }) {
      const config = await settings();
      if (config.provider !== "dead-simple-email") return result("Configure DEAD_SIMPLE_EMAIL_INBOX_ID in 2FA/.env.", true);
      const key = process.env[config.apiKeyEnv ?? "DEAD_SIMPLE_EMAIL_API_KEY"];
      if (!key) return result(`Set ${config.apiKeyEnv ?? "DEAD_SIMPLE_EMAIL_API_KEY"} before starting Pi.`, true);
      if (!config.inboxId) return result("Missing DEAD_SIMPLE_EMAIL_INBOX_ID in 2FA/.env.", true);

      let payload: unknown;
      try {
        const url = `https://api.deadsimple.email/v1/inboxes/${encodeURIComponent(config.inboxId)}/messages`;
        const response = await fetchInVm(process.cwd(), url, key);
        if (response.status < 200 || response.status >= 300) throw new Error(`Dead Simple Email returned HTTP ${response.status}`);
        payload = response.body;
      } catch (error) {
        return result(`Unable to read Dead Simple Email inbox: ${error instanceof Error ? error.message : String(error)}`, true);
      }
      const envelope = payload as Record<string, unknown>;
      const data = envelope && typeof envelope.data === "object" && envelope.data !== null ? envelope.data as Record<string, unknown> : undefined;
      const messages = Array.isArray(payload) ? payload : (envelope?.messages ?? data?.messages ?? envelope?.data ?? []);
      if (!Array.isArray(messages)) return result("Unexpected message-list response from Dead Simple Email.", true);
      const since = Date.now() - (input.sinceMinutes ?? 30) * 60_000;
      const matches: Array<{ link: string; date: Date; from: string; subject: string }> = [];
      for (const item of messages) {
        if (!item || typeof item !== "object") continue;
        const message = item as Record<string, unknown>;
        const from = field(message, "from", "sender", "from_email");
        const subject = field(message, "subject");
        let body = field(message, "text", "text_body", "body", "html", "html_body", "snippet");
        const date = new Date(field(message, "received_at", "receivedAt", "created_at", "date", "timestamp"));
        if (!Number.isFinite(date.getTime()) || date.getTime() < since) continue;
        if (input.sender && !from.toLowerCase().includes(input.sender.toLowerCase())) continue;
        if (input.subject && !subject.toLowerCase().includes(input.subject.toLowerCase())) continue;
        // Dead Simple Email's list endpoint only includes a snippet. Fetch the
        // full message so confirmation URLs in text_body/html_body are available.
        const messageId = field(message, "message_id", "id");
        if (messageId && !activationLinks(`${subject}\n${body}`).length) {
          try {
            const detailUrl = `https://api.deadsimple.email/v1/messages/${encodeURIComponent(messageId)}`;
            const detailResponse = await fetchInVm(process.cwd(), detailUrl, key);
            const detailEnvelope = detailResponse.body as Record<string, unknown>;
            const detail = detailEnvelope && typeof detailEnvelope.data === "object" && detailEnvelope.data !== null
              ? detailEnvelope.data as Record<string, unknown>
              : detailEnvelope;
            body = field(detail, "text", "text_body", "body", "html", "html_body", "snippet");
          } catch {
            // Ignore messages whose detail cannot be retrieved.
          }
        }
        for (const link of activationLinks(`${subject}\n${body}`)) matches.push({ link, date, from, subject });
      }
      if (!matches.length) return result("No Placer account-confirmation link found in the configured time window.");
      matches.sort((a, b) => b.date.getTime() - a.date.getTime());
      const selected = matches[0];
      return result(JSON.stringify({ url: selected.link, receivedAt: selected.date.toISOString(), from: selected.from, subject: selected.subject }));
    },
  });

  pi.registerCommand("2fa", {
    description: "Show 2FA configuration help",
    handler: async (_args, ctx) => ctx.ui.notify("Configure 2FA/.env with DEAD_SIMPLE_EMAIL_INBOX_ID and DEAD_SIMPLE_EMAIL_API_KEY.", "info"),
  });
}
