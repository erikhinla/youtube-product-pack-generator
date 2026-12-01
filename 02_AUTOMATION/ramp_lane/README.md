# RAMP demo redaction (2026-12-01)

redact_slides.py: OCR-token ink-bar redactor for demo copies of real client deliverables.
- Token mode for stylized slides (+OVERRIDES boxes for display text OCR misses); fullline mode for text docs.
- Verified: 15 Conversion Blueprint slides + 3 Complete Package pages + 4 Reddit Blueprint pages + AIR html -> zero re-OCR identity leaks; vision QA on sheets a/b clean.
- Rule: redact identity + absolute client metrics; KEEP platform names, method cadences, industry benchmarks, tier prices (they sell the work).
- Plates live: /root/.hermes/cache/scratch/ramp{,-demo} (rebuild if pruned).
