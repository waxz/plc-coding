# Design documents

How the parts work, why they are made this way, and what was measured. To use them, start at the [README](https://github.com/waxz/plc-coding/blob/main/README.md).

| Document | About |
|---|---|
| [architecture](architecture.md) | the system: workflow, adapters, project folder, safety layers, status, known issues and plan |
| [siemens-adapter](siemens-adapter.md) | the Windows side: `tia.exe`, its remote mode, the HTTP bridge, the session clients |
| [deploy](deploy.md) | setting up the TIA PC, Cloudflare Tunnel and Access, clients, acceptance tests, operations |
| [lessons](lessons.md) | lessons learned with TIA Portal, PLCSIM, confirmations and testing, and what the tools do since |
| [tia-pc](tia-pc.md) | updating, building and starting the bridge; its options |
| [releases](releases.md) | building a release, by script and in CI |
| [project-as-code](project-as-code.md) | the PLC project as files under git |
| [tia-coverage](tia-coverage.md), [api-coverage](api-coverage.md) | what works through Openness, and how far it was tested |
| [scl-tooling](scl-tooling.md), [lsp-for-agents](lsp-for-agents.md) | the SCL language server, and what an AI agent needs from it |
| [netdiag](netdiag.md) | why the network is slow, or a device isn't reached |
| [tia-mcp-comparison](tia-mcp-comparison.md), [rung-evaluation](rung-evaluation.md), [rung-parity](rung-parity.md), [webui-evaluation](webui-evaluation.md) | comparisons, and what followed from them |
| [Who may change a PLC](../safety.md) | the safety boundary and its layers |
