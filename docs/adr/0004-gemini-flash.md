# 4. A Gemini Flash model, with recorded answers in CI

Status: accepted (my call, Dec 2026)

Cheap enough to run the eval three times per change. The model name lives in `.env`
(SORTDESK_MODEL) so it can be swapped. CI never calls a live model: it replays recorded
answers for a small regression set. Full evals run locally. Check the free quota on
Google AI Studio when signing up, it changes often.

Rejected: Claude Haiku (paid per call during development), a local model through Ollama
(heavy on a laptop and slower).
