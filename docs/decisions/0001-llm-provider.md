# 0001. LLM provider: Google Gemini

Date: 2026-12-07
Status: accepted

## Context
Step 15 needs an LLM that proposes rubric scores as JSON. The team has no budget, so the
service must have a free tier, and everyone already has a Google account.

## Decision
Use Google Gemini (`gemini-3.5-flash-lite` by default) through the `google-genai` package.
The key goes in `.env` as `LLM_API_KEY`; the model can be changed with `LLM_MODEL`.
Code talks only to the `LLMClient` interface (`grademate/services/llm.py`), so another
provider can be added as a new class without changing the pipeline.

Update 2026-12-07: `gemini-2.5-flash` returned 404 ("no longer available to new users");
Google recommends `gemini-3.5-flash-lite`, which works with the free tier.

## Alternatives
- OpenAI / Anthropic: good JSON output, but paid only and need a credit card.
- Local model with Ollama: free, but needs a strong computer and gives weaker scores.

## AI assistance
Code for steps 13-16 was drafted with an AI assistant and reviewed and tested by the author.
