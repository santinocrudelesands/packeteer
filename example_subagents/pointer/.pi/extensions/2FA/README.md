# 2FA email-code extension

A Gondolin-backed Pi extension that reads recent verification emails from a Dead Simple Email inbox and returns the likely numeric code. The email API request runs inside a VM whose network policy allows only `api.deadsimple.email`.

## Setup

Copy the example environment file and add the inbox credentials:

```sh
cp .env.example .env
```

Set these values in `.env`:

```text
DEAD_SIMPLE_EMAIL_API_KEY=dse_your_api_key
DEAD_SIMPLE_EMAIL_INBOX_ID=the inbox_id UUID (not the inbox email address)
```

The extension loads `.env` from its own folder, so it does not require a `.pi` directory or global settings.

## Use in Pi

Load the extension for a session:

```sh
pi -e ./2FA/index.ts
```

The extension registers the `2fa_get_code` tool. It accepts optional `service`, `sender`, `subject`, `sinceMinutes` (default 10), and `codeLength` parameters. It returns only the selected code and minimal metadata.

It also registers `2fa_get_activation_link`, which finds a recent Placer confirmation link and returns it with minimal metadata. Open that URL with the `agent_browser` tool to complete activation; links are restricted to HTTPS `placer.ai` subdomains.

It does not send, delete, or modify email. Only use it with an inbox and signup flow you are authorized to operate.
