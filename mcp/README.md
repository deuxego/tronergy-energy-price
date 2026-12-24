# Tronergy price MCP server

Single-file Model Context Protocol server (stdio, zero dependencies, Node 18+) that exposes the
public Tronergy price API as four read-only tools for AI assistants.

- `get_energy_price` — live price for an energy amount (default 65,000), TRX and SUN, burn comparison
- `get_price_history` — min / max / average over up to 168 hourly points, with timestamps
- `get_cheapest_hours` — average price per UTC hour + cheapest contiguous 2-hour window
- `estimate_transfer_cost` — N USDT-TRC20 transfers: rental price now vs network burn

Data source: `https://apiv2.tronergy.io/api/relayer_tron/public/{rate,price-history}` (no key).

## Install in one click

Download `tronergy-energy-price-mcp.mcpb` from the [releases page](https://github.com/deuxego/tronergy-energy-price/releases) and open it with Claude Desktop. No account, key or wallet is needed.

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

- Read-only. Ordering endpoints (`delegate_energy`, `sponsored_broadcast`) require an `x-api-key`
  and are intentionally not exposed here.
- The public `/rate` endpoint quotes up to 6,500,000 energy per request and its per-energy price
  differs by size band (e.g. 23.99 SUN below 1,000,000 energy vs 26.99 SUN at/above it on
  2026-12-19); `estimate_transfer_cost` quotes totals above 6,500,000 energy in chunks.
- Docs page: https://deuxego.github.io/tronergy-energy-price/mcp-server.html
- Code licence: MIT.
