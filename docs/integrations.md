# MCP integrations

GTD provides authenticated Streamable HTTP at `/mcp`. Each person connects using
their own GTD account. The server uses predefined OAuth clients with PKCE S256 and
exact resource/audience validation; it does not support arbitrary dynamic client
registration. Client IDs use `gtd-` in production and `gtd-staging-` in staging.

| Client | Endpoint | OAuth client | Requested scopes |
| --- | --- | --- | --- |
| ChatGPT | `https://<chatgpt_host>/mcp` | `gtd-chatgpt` | `gtd:access offline_access` |
| Claude | `https://<mcp_host>/mcp` | `gtd-claude` | `gtd:access offline_access` |
| Website | configured website | `gtd-website` | managed by the application |
| Hermes (optional, Tailscale) | `https://<website_host>/mcp` | `gtd-hermes` | `gtd:access offline_access` |

Browser authorization uses `https://<auth_host>/realms/gtd`. The callback URIs are
exactly `https://chatgpt.com/connector_platform_oauth_redirect` and
`https://claude.ai/api/mcp/auth_callback`. Public MCP clients have no client secret.
The ChatGPT client permits optional `email` because some connection dialogs add
it automatically; GTD neither requires email nor uses it for account identity.
`openid` is a protocol scope, not an extra GTD permission.

Create a private/custom MCP connection in the host's current connection UI. Enter
the endpoint and OAuth client ID, then sign in as the intended GTD user. Inspect
the connected identity before using it. Provider plan eligibility and UI controls
can change. Do not paste access tokens, client secrets, or passwords into a chat.

Display tools (`show_gtd`, `show_tasks`, `show_projects`) carry the interactive
resource metadata. Ordinary operations return data. App-only tools serve widget
interactions; they are not general model-facing administration tools. Host
rendering is separate from tool success. Refresh discovery after schema, guidance,
or immutable widget changes; preserve a working connection during any migration.

## Cloudflare Tunnel (optional)

Use one named tunnel with hostname routes for the configured auth and MCP names.
Route each to `http://127.0.0.1:20546` (staging: `19546`) and end the tunnel config
with a catch-all HTTP 404. Keep `httpHostHeader` as the original configured hostname.
Use TLS on the public side, disable caching and browser challenges for protocol
routes, and never expose the loopback gateway as an inbound public port.

`tunnel` ingress trusts the local connector's `CF-Connecting-IP`. If you want a
private website, omit its hostname from the tunnel and route it through your
private reverse proxy instead. Cloudflare Access and direct iframe requests are
not part of this integration.

Optional `chatgpt_ranges` and `claude_ranges` restrict only MCP traffic. Obtain
current ranges from the providers' published integration-egress documents, validate
CIDRs, and review configuration before replacement. Discovery and browser sign-in
must remain reachable. Preserve the last valid configuration if an update fails.
Never treat source IP as identity or weaken OAuth for a network restriction.

## Private MCP over Tailscale

The optional private endpoint reuses the website's HTTPS origin, existing GTD
accounts, and ordinary MCP tools. Its OAuth resource is the exact private
`https://<website_host>/mcp` URL. ChatGPT and Claude retain their own endpoints,
clients, audiences, and source restrictions. This ingress serves ordinary agent
tools without widget resources or app-only read/write facades.

For a new installation, set `ingress = "tunnel"` and enable `[private_mcp]` in the
installation configuration. This creates a separate loopback website gateway,
removes the website hostname from the public gateway, and registers the private
resource and Hermes client. Connect your Tailscale-only HTTPS proxy to that
website gateway. Bind the outer proxy only to the server's Tailscale and loopback
addresses, retain its source checks, and permit the intended devices in your
tailnet policy. Keep the website hostname out of Cloudflare Tunnel and Funnel.
An HTTPS hostname alone does not restrict network access.

An existing installation needs the same additive configuration after upgrading
the service and adapter. The maintained `private_mcp` helpers prepare the app and
adapter configuration, render the loopback gateway routes, and register only the
new clients. They validate environment, issuer, and immutable database identity;
conflicting client settings fail without overwriting the existing registration.
Apply changes under the existing deployment lock with affected services stopped
and verified backups retained. Include Hermes in the application's OAuth client
list and the recovery client's list so account revocation and restore cover its
offline grants. Preserve the existing public gateway routes.

### Connect Hermes

Use a browser on the computer running Hermes for the initial authorization.
Keycloak registers the exact callback `http://127.0.0.1:27890/callback` with
mandatory PKCE S256. The client is public and needs no client secret. The callback
listener is local to that computer; it does not need an inbound tailnet port.
The same client registration works across authorized tailnet devices. Each
Hermes installation signs in separately and keeps its own tokens.

Add this entry to the intended Hermes profile's MCP configuration:

```yaml
mcp_servers:
  gtd:
    url: "https://<website_host>/mcp"
    auth: oauth
    skip_preflight: true
    oauth:
      client_id: "gtd-hermes"
      token_endpoint_auth_method: "none"
      scope: "gtd:access offline_access"
      redirect_host: "127.0.0.1"
      redirect_port: 27890
```

Use `gtd-staging-hermes` and the staging website origin for disposable staging.
`skip_preflight` accommodates the MCP endpoint's POST-only transport; discovery,
TLS validation, and authentication remain enabled. If port 27890 is occupied,
free it before signing in so the callback continues to match exactly.

Run `hermes mcp login gtd` from a terminal using that profile, sign in as the
intended GTD user, and reload the MCP connection. Hermes retains tokens and
refreshes them automatically. Verify discovery and `get_profile` before ordinary
use. Token files stay in Hermes's private profile storage; keep them out of chat,
logs, and source control. See the [Hermes MCP configuration reference](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp).

To disable access, remove the private MCP routes and disable the Hermes OAuth
client. Application rollback restores the previous images and configuration
without restoring the task database. Retain the registration for recovery until
its outstanding grants have been revoked.

## Other clients and local development

A general remote client needs its own reviewed predefined client registration and
exact callback URI. The current automated installer prepares ChatGPT and Claude;
it does not enable wildcard redirect URIs or automatic registration.

Local development can launch `target/debug/todo-mcp --db /absolute/path/tasks.sqlite3`
over stdio. That local process has filesystem authority and no multi-user OAuth
boundary; do not expose it as an anonymous production HTTP service.
