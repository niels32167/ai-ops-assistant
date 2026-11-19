# ADR-0009: Tools live in our own registry; MCP is a later adapter

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapter:** [Ch. 5 Tools & actions](../05-tools-and-actions.md)

## Context
The model needs a way to request tool calls, and the action gate ([ADR-0004](0004-policy-gate-for-actions.md)) has to sit in front of *every* one of them, with no path around it. By 2026 the Model Context Protocol (MCP) is the common standard for exposing tools to models, and readers building on this design will expect it. Each LLM provider also has its own native function-calling format.

## Options considered
1. **Provider function calling only.** Define each tool directly in each provider's format.
2. **Our own in-process tool registry** (schemas, risk levels, allow-lists, dry-run), exposed to each model through that provider's function calling. MCP is added later as an adapter.
3. **The simulated estate as an MCP server** now, with the assistant as an MCP client and the action gate between them.

## Decision
Option 2. One registry in our own code is the single place where a tool's schema, risk level, allow-lists and dry-run are defined, and the action gate sits in the same process. That makes "nothing reaches a tool without passing the gate" easy to check by reading the code. Each provider adapter translates registry entries into that provider's function-calling format. Exposing the registry through an MCP server is planned as an adapter.

## Consequences

Benefits:
- The fewest moving parts in the MVP, and the gate is impossible to bypass in-process.
- Risk levels and allow-lists stay in our config, not in a tool server's own description.

Costs and trade-offs:
- No MCP in the MVP, so readers looking for an MCP example won't find one yet. Ch. 5 explains why and shows where the adapter goes.
- Each provider adapter must map tool schemas itself.

Revisit when the assistant has to use tools owned by another team, or when MCP becomes the only interface a target platform offers.
