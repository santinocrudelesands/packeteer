# Pi agent-browser extension

A Placer-restricted Pi wrapper around [Vercel Labs agent-browser](https://github.com/vercel-labs/agent-browser).

This copy runs the browser on the host and enforces agent-browser's native domain allowlist (`placer.ai,*.placer.ai`) for navigation, subresources, WebSockets, and WebRTC.

## Install agent-browser

The host browser runtime is installed with `npm install -g agent-browser` and `agent-browser install`. Browser traffic is restricted to Placer domains by `AGENT_BROWSER_ALLOWED_DOMAINS`.

## Use in Pi

Load this extension for a session:

```bash
pi -e ./agent-browser/index.ts
```

Or add `agent-browser` to a Pi package/extensions configuration. The extension registers one tool, `agent_browser`, which safely invokes the CLI without a shell.

Examples the model can call:

```json
{"args":["open","https://example.com"]}
{"args":["snapshot","-i"]}
{"args":["click","@e2"]}
{"args":["screenshot"]}
```

The CLI daemon persists between calls. Pass `session` to isolate browser state. Screenshot files found in command output are attached to the tool result when possible.

## Signup secrets

Add credentials to the gitignored `agent-browser/.env` file:

```text
AGENT_BROWSER_SIGNUP_EMAIL=you@example.com
AGENT_BROWSER_SIGNUP_PASSWORD=a-unique-password
```

Use placeholders in tool arguments; the extension substitutes them before invoking the CLI and redacts the values from progress/details:

```json
{"args":["fill","@e3","{{SIGNUP_EMAIL}}"]}
{"args":["fill","@e4","{{SIGNUP_PASSWORD}}"]}
```

Use a unique password per service. The extension does not reveal or return the secret values.
