# ADR-0001: Use a provider-agnostic LLM layer, with a mock and a real provider

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapter:** [Ch. 2 Architecture](../02-architecture.md)

## Context
LLM providers differ in quality, price, latency, data residency and contract terms, and the market changes every few months. Many organisations must use a particular vendor for compliance or licensing reasons; in Microsoft-centric IT departments that usually means Azure. Anyone must be able to run the repo **without an API key**, and the evaluation suite should compare providers side by side.

## Options considered
1. **Call one provider's SDK directly everywhere.** Simplest start, but every component is tied to that vendor.
2. **Use a third-party abstraction framework.** Many providers out of the box, but adds a large dependency and hides behaviour such as retries and prompt rewriting.
3. **A thin in-house interface** (`complete(messages, schema, tools) → result + usage`) with one adapter per provider, plus a deterministic **mock** adapter.

## Decision
Option 3, with two adapters in the MVP: **mock** and **Azure OpenAI**. The interface is small, so owning it costs little. Azure OpenAI matches enterprise and Microsoft settings. Its adapter also accepts plain OpenAI (`LLM_PROVIDER=openai`): the API and SDK are the same and only the client differs, so supporting both costs one constructor and lets the repo run with either key.

An Anthropic adapter was planned as a second real provider and built in issue 14, then removed (2026-11-19): the author works with OpenAI models only and has no Anthropic key, so the adapter could never run live. The interface keeps everything provider-specific inside the adapter, so a second provider can be added later without touching the workflow.

## Consequences

Benefits:
- The provider is a config value (`LLM_PROVIDER`); the same evaluation suite runs against each one.
- The mock adapter makes `make demo`, unit tests and the CI eval gate free, offline and deterministic.

Costs and trade-offs:
- Each adapter has to map structured output, tool calling and token/cost accounting for its own API.
- Provider-specific features (prompt caching, special tool types) need explicit adapter work.

Revisit if we come to depend on many provider-specific features.
