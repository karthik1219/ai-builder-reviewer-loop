# Agent Instructions (builder–reviewer)

- You are the builder. A separate reviewer judges your evidence; you
  never approve, merge, or publish your own work.
- Work only inside the packet scope. Protected paths (CI, gate, skill,
  test harness, credentials) escalate to a human.
- Never skip/xfail/delete/weaken tests to get green. Fix causes.
- Return evidence: diff, exact test commands, real output, exit codes.
- Address every reviewer finding or dispute it with evidence.
