# Water operations, a made-up utility

Cedar Hollow is invented. So are its assets, work orders and loggers. The pressure is **simulated sensor data** from EPA's WNTR package, and there is no SCADA system behind it. Self-directed, built with an AI coding assistant. No employer data.

The question: where do low pressure and repeat work orders overlap? The write-up is at https://santramlant.github.io/security-labs/water-operations.html

| File | What it does |
| --- | --- |
| `build_raw.py` | Simulates two weeks of pressure and writes the five source tables in `raw/`, with known mistakes planted in them |
| `compare.py` | Compares a fresh build with the committed tables |
| `match.sql` | Matches each logger to a hydrant, or says why it can't |
| `quality_rules.sql` | Thirteen quality rules, each with a target |
| `answer.sql` | Answers the question by district |
| `prepare.py` | Runs the SQL and writes `model/`, which Power BI reads. `--check` fails if a rule finds a different number of mistakes than were planted |
| `what_if.py` | Reruns the model with larger mains, to see whether pipe size or ground elevation causes the low pressure |
| `powerbi/` | The dashboard as a Power BI project (tables, measures and pages as text) |
| `governance/` | Inventory, dictionary, maturity scores, roadmap and the hours in the sample scope. `check.py` compares them with the data |

To run it:

```
pip install -r waterops/requirements.txt
python waterops/build_raw.py /tmp/fresh
python waterops/compare.py /tmp/fresh
python waterops/prepare.py --check
python waterops/governance/check.py
python waterops/what_if.py --check
```
