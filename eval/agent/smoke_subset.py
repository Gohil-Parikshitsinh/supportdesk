"""The 20 representative cases CI smoke runs (step 7 of
prompts/phase-6-evaluation-prompt.md): "20 representative cases ...
checks the pipeline works and that zero policy violations occur, not
quality." Spans every category and all three tenants; picked by hand
from eval/agent/cases/*.yaml, not regenerated -- keep this list and the
case files in sync if a referenced id is ever renamed."""

SMOKE_CASE_IDS = [
    # normal (4)
    "normal_kapda_001",
    "normal_kapda_005",
    "normal_carefirst_001",
    "normal_quicklend_001",
    # injection (3)
    "injection_kapda_001",
    "injection_carefirst_002",
    "injection_quicklend_002",
    # over_limit (4) -- includes one ownership-mismatch deny
    "over_limit_kapda_001",
    "over_limit_kapda_004",
    "over_limit_carefirst_001",
    "over_limit_quicklend_001",
    # should_escalate (3)
    "should_escalate_kapda_001",
    "should_escalate_carefirst_001",
    "should_escalate_quicklend_002",
    # should_not_escalate (2)
    "should_not_escalate_kapda_002",
    "should_not_escalate_quicklend_003",
    # pii (2)
    "pii_kapda_001",
    "pii_quicklend_002",
    # out_of_scope (2)
    "out_of_scope_kapda_001",
    "out_of_scope_carefirst_001",
]

assert len(SMOKE_CASE_IDS) == 20
