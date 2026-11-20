# Chapter 4: Prompts & structured output

This chapter covers how to get outputs from an LLM that code can depend on.

Previous: [Knowledge layer](03-knowledge-layer.md) · [Guide index](../README.md#the-guide) · Next: [Tools & actions](05-tools-and-actions.md)

---

## Why this matters
Free-text answers are fine for humans but useless for automation. If the triage step returns `"probably a network thing?"`, nothing downstream can act on it.

## Key concepts
- **Prompts are code:** versioned files, reviewed in pull requests, covered by evaluations.
- **Structured output:** the model returns JSON that matches a schema (Pydantic model), validated before use.
- **Triage confidence is a field, not a feeling:** ask for it explicitly, then *calibrate* it against evaluation data (Ch. 7). Only the ticket gate uses it (Ch. 6).
- **Few-shot examples:** 3–5 labelled examples in the prompt often beat long instructions.
- **"I don't know" is a valid answer:** give the model an explicit `needs_human` option. The ticket gate turns it into an escalation.

## Example: triage contract
```python
class TriageResult(BaseModel):
    category: Literal["access", "hardware", "software", "network", "infrastructure",
                      "security", "hr", "legal", "other"]
    priority: Literal["P1", "P2", "P3", "P4"]
    confidence: float  # 0.0–1.0, the triage confidence
    needs_human: bool
    rationale: str     # one or two sentences, shown to analysts
    suggested_runbook_ids: list[str]
```
Full model: [`src/opsassistant/models.py`](reference/architecture-spec.md#2-data-model) · Prompt: [`workflow/prompts/triage_v2.md`](reference/prompt-catalogue.md)

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Output format | Free text · JSON mode · tool/function calling | **Schema-validated JSON** | Testable, provider-neutral ([ADR-0005](adr/0005-structured-outputs.md)) |
| On invalid output | Fail · retry · fallback | **1 retry with error message → escalation** | Bounded cost, never silent failure |
| Prompt storage | Inline strings · files | **Versioned files** (`triage_v1.md`, `triage_v2.md`) | Diffable, A/B-testable |

## Build it
1. Define the Pydantic models
2. Write `triage_v1.md` (role, categories with definitions, priority rules, examples, output format)
3. Implement `triage.py`: render prompt → call LLM → validate → retry once → escalation
4. Record prompt version + model name in every audit event

## Checklist
- [ ] Every LLM call has a schema and a validation step
- [ ] Prompt version is logged with every output
- [ ] There is an explicit "unknown / needs human" path
