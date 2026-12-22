# Start Here — the master path

This repository is the canonical home of the builder–reviewer approach:
one AI agent builds, separate reviewer agents judge the evidence,
rejected work loops back with findings, and only genuine decisions
escalate to a human. Pick your route:

## 5 minutes — see the gate bite

```bash
python -m pip install -e .
ai-builder-reviewer-loop demo
```

A builder skips a failing login test instead of fixing it. The reviewer
catches it and returns `revise` (exit 3). That is the whole idea.

## 30 minutes — run one real task

```bash
ai-builder-reviewer-loop init "Fix the failing login test" \
  --type testing --output packet.json \
  --scope src/ --scope tests/ \
  --criterion "login test passes without skip markers" \
  --accountable-human "Your Name" \
  --builder-actor builder-1 --reviewer-actor reviewer-1
ai-builder-reviewer-loop prompt packet.json --role builder
# builder works, then save its diff and real test output:
ai-builder-reviewer-loop prompt packet.json --role reviewer \
  --diff-file change.diff --test-output-file tests.txt
ai-builder-reviewer-loop evaluate --packet packet.json \
  --diff-file change.diff --test-output-file tests.txt \
  --test-command "pytest -q" --test-exit-code 0
ai-builder-reviewer-loop verify packet.json
ai-builder-reviewer-loop decide packet.json approve --by "Your Name" \
  --reason "evidence checked"
```

## Adoption levels

| Level | Name | You get | Exit criterion |
| --- | --- | --- | --- |
| L0 | Method | Skill prompts only (`skill/`) | One task reviewed by a separate agent |
| L1 | Packet | Schema-v2 packets with provenance | `verify` passes on a real packet |
| L2 | Gate | `evaluate` in CI on every PR | Exit 3/4 blocks merge; templates in `templates/` |
| L3 | Loop | Revise loop + recorded human decisions | Escalations decided with `decide`, never bypassed |
| L4 | Fleet | Many agents, actor identity, audit | Builder≠reviewer enforced; head hash anchored in PRs |

Levels are a ladder, not a certification. Nothing here certifies
compliance with any regulation.

## Read next

- [SPEC.md](../SPEC.md) — the normative contract
- [Master guide](master-guide.md) — principles and operating model
- [15-year roadmap](roadmap-15-years.md) — where this goes as agents
  take over more of software engineering
- [100-expert review](expert-review-100.md) — how this design was tested
- [Templates](../templates/) — copyable CI, packet, decision, waiver
