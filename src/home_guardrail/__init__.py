"""AiSOC Home Guardrail: a lightweight guardrail proxy for a home-lab local LLM.

Fork of upstream AiSOC (``beenuar/AiSOC``), cut down to the parts that make a model
safer to run at home: prompt-injection fencing, secret redaction, a dangerous-tool
gate with dry-run previews, a replayable SQLite decision ledger and a read-only MCP
server. See README.md.
"""

__version__ = "0.1.0"
