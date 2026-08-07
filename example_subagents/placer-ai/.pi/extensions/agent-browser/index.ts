import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type, type Static } from "typebox";
import { spawn } from "node:child_process";
import { access, readFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const DEFAULT_TIMEOUT = 120_000;
const MAX_OUTPUT = 50_000;
const READ_ONLY_COMMANDS = new Set(["snapshot", "get", "is", "tab", "read"]);
const DEFAULT_SECRETS_FILE = resolve(dirname(fileURLToPath(import.meta.url)), ".env");
const WORKSPACE_SECRETS_FILE = resolve(process.cwd(), ".pi/extensions/agent-browser/.env");
const SECRETS_FILES = [...new Set([
  process.env.PI_AGENT_BROWSER_SECRETS,
  DEFAULT_SECRETS_FILE,
  WORKSPACE_SECRETS_FILE,
].filter((value): value is string => Boolean(value)))];

 type SignupSecrets = { email?: string; password?: string };

async function loadSignupSecrets(): Promise<SignupSecrets> {
  const secrets: SignupSecrets = {};
  for (const secretsFile of SECRETS_FILES) {
    try {
      const contents = await readFile(secretsFile, "utf8");
      const values: Record<string, string> = {};
      for (const line of contents.split(/\r?\n/)) {
        const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
        if (match) values[match[1]] = match[2].replace(/^['\"]|['\"]$/g, "");
      }
      secrets.email ??= values.AGENT_BROWSER_SIGNUP_EMAIL;
      secrets.password ??= values.AGENT_BROWSER_SIGNUP_PASSWORD;
      if (secrets.email && secrets.password) return secrets;
    } catch {
      // Try the next known host-side location.
    }
  }
  return secrets;
}

function expandSignupSecrets(args: string[], secrets: SignupSecrets): string[] {
  return args.map((arg) => {
    let expanded = arg;
    if (expanded.includes("{{SIGNUP_EMAIL}}")) {
      if (!secrets.email) throw new Error(`Missing AGENT_BROWSER_SIGNUP_EMAIL in the configured agent-browser secrets files`);
      expanded = expanded.replaceAll("{{SIGNUP_EMAIL}}", secrets.email);
    }
    if (expanded.includes("{{SIGNUP_PASSWORD}}")) {
      if (!secrets.password) throw new Error(`Missing AGENT_BROWSER_SIGNUP_PASSWORD in the configured agent-browser secrets files`);
      expanded = expanded.replaceAll("{{SIGNUP_PASSWORD}}", secrets.password);
    }
    return expanded;
  });
}

function redactArgs(args: string[], secrets: SignupSecrets): string[] {
  return args.map((arg) => arg
    .replaceAll(secrets.email ?? "\\0", "{{SIGNUP_EMAIL}}")
    .replaceAll(secrets.password ?? "\\0", "{{SIGNUP_PASSWORD}}"));
}

const browserSchema = Type.Object({
  args: Type.Array(Type.String(), {
    description:
      "Arguments passed to agent-browser, without the executable name. Examples: [\"open\", \"example.com\"], [\"snapshot\", \"-i\"], [\"click\", \"@e2\"]. Use {{SIGNUP_EMAIL}} or {{SIGNUP_PASSWORD}} to privately substitute values from the local secrets file.",
  }),
  session: Type.Optional(
    Type.String({ description: "Optional isolated agent-browser session name." }),
  ),
  timeout: Type.Optional(
    Type.Integer({ minimum: 1, description: "Maximum execution time in milliseconds." }),
  ),
  json: Type.Optional(
    Type.Boolean({
      description:
        "Request machine-readable JSON output. Defaults to true; set false when human-readable output is needed.",
    }),
  ),
  fresh: Type.Optional(
    Type.Boolean({
      description:
        "Close this session's browser before running the command, forcing a fresh browser context.",
    }),
  ),
});

type BrowserInput = Static<typeof browserSchema>;

type ProcessResult = {
  stdout: string;
  stderr: string;
  code: number | null;
  signal: NodeJS.Signals | null;
  timedOut: boolean;
};

function clip(value: string, limit = MAX_OUTPUT): string {
  if (value.length <= limit) return value;
  return `${value.slice(0, limit)}\n… [output truncated at ${limit} characters]`;
}

function runAgentBrowser(
  args: string[],
  timeout: number,
  signal: AbortSignal,
): Promise<ProcessResult> {
  return new Promise((resolveResult, reject) => {
    // Temporarily disable agent-browser's domain allowlist. v0.33.2 has an
    // upstream CDP race when installing network controls during deep links.
    const browserEnv = { ...process.env };
    delete browserEnv.AGENT_BROWSER_ALLOWED_DOMAINS;
    const child = spawn("agent-browser", args, {
      stdio: ["ignore", "pipe", "pipe"],
      env: browserEnv,
    });

    let stdout = "";
    let stderr = "";
    let timedOut = false;
    let settled = false;
    let timer: ReturnType<typeof setTimeout>;

    const finish = (result: ProcessResult) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      resolveResult(result);
    };

    const abort = () => {
      child.kill("SIGTERM");
    };

    timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGTERM");
      setTimeout(() => child.kill("SIGKILL"), 2_000).unref();
    }, timeout);

    signal.addEventListener("abort", abort, { once: true });
    child.stdout.on("data", (chunk: Buffer | string) => {
      stdout += chunk.toString();
    });
    child.stderr.on("data", (chunk: Buffer | string) => {
      stderr += chunk.toString();
    });
    child.on("error", (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      reject(error);
    });
    child.on("close", (code, childSignal) =>
      finish({ stdout, stderr, code, signal: childSignal, timedOut }),
    );
  });
}

function screenshotCandidates(output: string): string[] {
  const candidates = new Set<string>();
  const pattern = /(?:^|[\\s"'])([^\\s"']+\\.(?:png|jpe?g|webp))(?:$|[\\s"'])/gi;
  for (const match of output.matchAll(pattern)) candidates.add(resolve(match[1]));
  return [...candidates];
}

async function imageBlocks(paths: string[]) {
  const blocks: Array<{ type: "image"; source: { type: "base64"; mediaType: string; data: string } }> = [];
  for (const path of paths.slice(0, 4)) {
    try {
      await access(path);
      const data = await readFile(path);
      if (data.byteLength > 12 * 1024 * 1024) continue;
      const lower = path.toLowerCase();
      const mediaType = lower.endsWith(".png")
        ? "image/png"
        : lower.endsWith(".webp")
          ? "image/webp"
          : "image/jpeg";
      blocks.push({
        type: "image",
        source: { type: "base64", mediaType, data: data.toString("base64") },
      });
    } catch {
      // A path in command output may be remote, temporary, or already deleted.
    }
  }
  return blocks;
}

export default function (pi: ExtensionAPI) {
  pi.registerTool({
    name: "agent_browser",
    label: "Agent Browser",
    description:
      "Control a browser through Vercel Labs' agent-browser CLI. Use snapshots to discover refs (@e1), dismiss visible dialogs before clicking, and take a fresh snapshot after navigation or tab switching. Never reuse refs from an old snapshot. If a page becomes about:blank or a CDP context disappears, inspect tabs before taking further action. The browser daemon persists between calls and sessions isolate browser state. Signup secrets can be used with {{SIGNUP_EMAIL}} and {{SIGNUP_PASSWORD}} placeholders; secret values are redacted from tool progress and details.",
    promptSnippet: "Control a browser with agent-browser CLI",
    promptGuidelines: [
      "Use agent_browser for web browsing, UI testing, screenshots, and browser automation.",
      "Prefer agent_browser snapshot -i (or snapshot -i --json) before clicking or filling so you can use current refs.",
      "Dismiss visible signup, authentication, cookie, or consent dialogs before clicking underlying content.",
      "Take a fresh snapshot after navigation or any action that changes the page; never reuse refs from an old snapshot.",
      "After clicking a link, use tab and get url before continuing, especially when a new tab or about:blank may be involved.",
      "Use the session parameter when browser state must be isolated from other work; the default session is placer-ai.",
      "Use fresh: true when the browser context is poisoned or about:blank; a new session name alone does not prove a fresh browser.",
      "Use `tab` to list or switch tabs; `tabs` is not a valid command.",
      "If a page is still transitioning, use wait --load networkidle or wait --url rather than repeating a mutating action.",
    ],
    parameters: browserSchema,
    async execute(_toolCallId, params: BrowserInput, signal, onUpdate) {
      const secrets = await loadSignupSecrets();
      const expandedArgs = expandSignupSecrets([...params.args], secrets);
      // agent-browser v0.33 uses `tab` to list/switch tabs; tolerate the
      // common legacy/plural `tabs` command generated by older prompts.
      if (expandedArgs[0] === "tabs") expandedArgs[0] = "tab";
      const command = expandedArgs[0] ?? "";
      const browserSession = params.session ?? "placer-ai";
      if (params.fresh && command !== "close") {
        onUpdate?.({ content: [{ type: "text", text: `Resetting fresh agent-browser session ${browserSession}` }] });
        // Close only this named session; do not disturb other agents' sessions.
        await runAgentBrowser(["--session", browserSession, "close"], 15_000, signal).catch(() => undefined);
      }
      expandedArgs.unshift("--session", browserSession);
      if (params.json !== false && !expandedArgs.includes("--json")) expandedArgs.push("--json");
      const safeArgs = redactArgs(expandedArgs, secrets);

      onUpdate?.({ content: [{ type: "text", text: `Running agent-browser ${safeArgs.join(" ")}` }] });

      try {
        let result = await runAgentBrowser(expandedArgs, params.timeout ?? DEFAULT_TIMEOUT, signal);
        let output = [result.stdout.trim(), result.stderr.trim() ? `stderr:\n${result.stderr.trim()}` : ""]
          .filter(Boolean)
          .join("\n\n");
        const isReadOnly = READ_ONLY_COMMANDS.has(command);
        if (result.code !== 0 && isReadOnly && /Cannot find default execution context|Failed to install browser network controls/i.test(output)) {
          await new Promise((resolve) => setTimeout(resolve, 1500));
          result = await runAgentBrowser(expandedArgs, params.timeout ?? DEFAULT_TIMEOUT, signal);
          output = [result.stdout.trim(), result.stderr.trim() ? `stderr:\n${result.stderr.trim()}` : ""]
            .filter(Boolean)
            .join("\n\n");
        }
        const status = result.timedOut
          ? "agent-browser timed out"
          : result.code === 0
            ? "agent-browser completed successfully"
            : `agent-browser exited with code ${result.code ?? "unknown"}`;
        const images = await imageBlocks(screenshotCandidates(output));
        const imageNames = images.length ? `\nAttached ${images.length} screenshot image(s).` : "";

        if (result.code !== 0 || result.timedOut) {
          throw new Error(`${status}${imageNames}\n\n${clip(output || "(no output)")}`);
        }

        return {
          content: [{ type: "text" as const, text: `${status}${imageNames}\n\n${clip(output || "(no output)")}` }, ...images],
          details: { args: safeArgs, code: result.code, signal: result.signal, timedOut: result.timedOut, output: clip(output) },
        };
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        const recoveryHint = /Cannot find default execution context|about:blank|execution context/i.test(message)
          ? " Inspect tabs with `tab` and the active URL with `get url` before taking another action."
          : "";
        throw new Error(`Unable to run agent-browser: ${message}.${recoveryHint}`);
      }
    },
  });

  pi.registerCommand("agent-browser", {
    description: "Show agent-browser setup and usage",
    handler: async (_args, ctx) => {
      ctx.ui.notify("Use the agent_browser tool with args such as [open, example.com] or [snapshot, -i].", "info");
    },
  });
}
