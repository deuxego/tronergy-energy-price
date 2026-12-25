# Tronergy MCP servers

There are two. They are separate programs with different tools.

| | Hosted server | Local price server |
|---|---|---|
| Where | `https://docs.tronergy.io/mcp` and, with your account, `https://docs.tronergy.io/mcp/account` | the file in this folder |
| Version | 2.1.0 | 1.2.0 |
| Without an account | live prices, and energy orders that you pay from your own wallet | live prices |
| After a sign-in | also balance and orders, and energy rentals, USDT relays and token swaps if you allow spending | has no sign-in |
| With a Tronergy API key, for servers and scripts | the same, and changes of webhooks | takes no key |
| [MCP Registry](https://registry.modelcontextprotocol.io/v0/servers?search=io.tronergy) | `io.tronergy/energy-price` 2.1.0, from [server.json](server.json) | `io.tronergy/energy-price` 1.2.0 |

Setup and tools of the hosted server: [MCP guide](https://docs.tronergy.io/docs/guides/mcp).

## Local price server

Single-file Model Context Protocol server (stdio, zero dependencies, Node 18+) that exposes the
public Tronergy price API as four read-only tools for AI assistants.

- `get_energy_price` — live price for an energy amount (default 65,000), TRX and SUN, burn comparison
- `get_price_history` — min / max / average over up to 168 hourly points, with timestamps
- `get_cheapest_hours` — average price per UTC hour + cheapest contiguous 2-hour window
- `estimate_transfer_cost` — N USDT-TRC20 transfers: rental price now vs network burn

Data source: `https://apiv2.tronergy.io/api/relayer_tron/public/{rate,price-history}` (no key).

## Install in one click

Download `tronergy-energy-price-mcp.mcpb` from the [releases page](https://github.com/vladyslav-prytula/tronergy-energy-price/releases) and open it with Claude Desktop. No account, key or wallet is needed.

## Run

    node tronergy-mcp.mjs

The process speaks JSON-RPC 2.0 over stdin/stdout (newline-delimited), per the MCP stdio transport.
Add it to your client, e.g. Claude Desktop `claude_desktop_config.json`:

    {
      "mcpServers": {
        "tronergy": { "command": "node", "args": ["/absolute/path/to/tronergy-mcp.mjs"] }
      }
    }

## Test without a client

    printf '%s\n' \
      '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
      '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
      '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_energy_price","arguments":{}}}' \
      | node tronergy-mcp.mjs

## Notes

- Read-only. To order energy or relay a transfer from an assistant, use the hosted server and sign in.
- Wrong input is refused with a clear message, never replaced by a default. `energy` is a whole number from 32,000 to 6,500,000.
- The public `/rate` endpoint quotes up to 6,500,000 energy per request. `estimate_transfer_cost` asks for
  larger totals in parts.
- Docs page: https://vladyslav-prytula.github.io/tronergy-energy-price/mcp-server.html
- Code licence: MIT.
