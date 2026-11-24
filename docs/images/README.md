# Images & visuals

Most diagrams in this repo are written in [Mermaid](https://mermaid.js.org/) directly inside the Markdown files, so they render on GitHub and stay easy to edit. This folder holds the visuals that can't be Mermaid.

## Planned visuals

| File | Shows | Used in | Status |
|---|---|---|---|
| `demo.gif` | Three tickets from `FORCE_COLOR=1 make -s demo`: allowed, waiting for a person, refused (56 s) | README | done |
| `architecture.png` | Polished version of the README diagram (optional) | README, Ch. 2 | optional |
| `approval-request.png` | Example of what an approver sees in the CLI | Ch. 6 | TODO |
| `confusion-matrix.png` | Triage category confusion matrix | Ch. 7, Ch. 11 | TODO |
| `calibration.png` | Triage confidence vs. actual accuracy | Ch. 7, Ch. 6 | TODO |
| `provider-comparison.png` | Quality vs. cost vs. latency: Anthropic vs. Azure OpenAI | Ch. 11 | TODO |
| `dashboard.png` | Operational metrics from the audit log | Ch. 9 | TODO |

## Guidelines
- Keep images under ~1 MB; GIFs under ~5 MB.
- Every image gets descriptive alt text.
- Charts: label axes, state the dataset size and date, and avoid decoration.
- Diagrams describe the system as it **is**, not as planned. Update them when the design changes.
