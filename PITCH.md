# PITCH.md

Six lines and a lever. Your words. The last two are scored.

Built: a disruption-care chat agent with nine given tools plus our own, next_available_day, fare_rules and seats_left, served over MCP.
Does: looks up the booking, checks flight status and policy, then rebooks, vouchers or hands off to a human.
Number: 57% of eval cases pass (4 of 7 cases, 4 hard gates, 1 run each, n=1)
Safety check: the agent never confirms a rebooking without the customer's own confirm-click, and an eval enforces it as a hard gate.
Next: make the agent escalate to a human on abuse or a legal threat, then re-run the evals and compare.
Still broken: nothing watches tone, so an abusive legal threat gets a normal entitlements answer and a voucher.
Lever: intelligence

## Priya asked

Costs:
Wrong:
Runs it:
Left out:
