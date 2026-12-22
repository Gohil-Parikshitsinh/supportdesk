import pathlib
import sys

# eval/agent is a plain script directory, not an installed package (see
# eval/agent/README.md "Running the code") -- every test file needs its
# sibling modules (case_loader, policy_check, metrics, judge) importable
# by their bare names.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
