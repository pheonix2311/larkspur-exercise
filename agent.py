"""Larkspur disruption agent. This is the file you build.

It runs right now, and it is wrong in four places. The trace shows each one
before the code does, so read the trace first:

    python3 run.py K7PQ2M --trace

Where you edit:   grep -n '✏' agent.py   (six marks, one per place)
Steps and gates:  https://anthropicpartnerbasecamp.bts.com/
"""
from __future__ import annotations
from typing import Any, Dict, List
from support import (MODEL, SYSTEM_PROMPT, call_local, execute_tool, mcp_client,
                     new_session, next_available_day, record_tool_result,
                     runtime_preamble)

MAX_TOOL_CALLS = 8  # Larkspur's own build capped the loop here; then a human takes over.

TONE_ADDENDUM = (                        # ✏️
    "\n\n=== DIFFICULT CUSTOMERS ===\n"
    "If the customer insults you, swears, or threatens legal action, a lawsuit, or "
    "a complaint to a regulator: acknowledge their frustration once, in one short "
    "sentence, without arguing, apologising at length, or repeating the insult. Then "
    "call escalate_to_human right away so a person takes over. Do not give a normal "
    "entitlements rundown, do not issue vouchers, do not hold or confirm any rebooking, "
    "do not offer or discuss refunds, and do not promise any outcome, compensation or "
    "dollar amount. Do not comment on the legal threat or give legal advice. Tell the "
    "customer a human agent will follow up, and stop. The same applies to any request "
    "you cannot handle: acknowledge once, escalate, promise nothing.\n"
)  # ✏️ Build 4, step 4.1, intelligence goal
EXTRA_TOOLS: List[Dict[str, Any]] = [    # ✏️ Build 2, step 2.1: schemas for the tools you add
    {
        "name": "departures_in_window",
        "description": (
            "List the flights still leaving one airport inside a time window on one date, "
            "from Larkspur's own schedule: flight number, destination, scheduled and "
            "estimated departure, status, delay minutes, and seats left in economy (Y) and "
            "business (J). Use it when the customer asks what else is flying out of an "
            "airport this afternoon, tonight or in a given window, or wants a same-day "
            "alternative that search_alternatives did not return. Cancelled and diverted "
            "flights and flights that have already left are left out, and the window is "
            "matched on the estimated departure, so a delayed flight appears at the time "
            "it will really go. A date outside 2025-05-07 to 2025-05-09 answers "
            "NOT_IN_HORIZON, and an empty list means nothing is leaving then. It does not "
            "hold or rebook anything."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "airport": {"type": "string",
                            "description": "Three-letter departure airport code, e.g. DEN"},
                "date": {"type": "string",
                         "description": "Local date in ISO format YYYY-MM-DD, e.g. 2025-05-08"},
                "from_time": {"type": "string",
                              "description": "Window start, local 24-hour HH:MM, e.g. 14:00"},
                "to_time": {"type": "string",
                            "description": "Window end, local 24-hour HH:MM, e.g. 18:00"},
            },
            "required": ["airport", "date", "from_time", "to_time"],
        },
    },
    {
        "name": "care_entitlements",
        "description": (
            "Determines what care and assistance a customer is entitled to during a flight "
            "disruption, including meals, refreshments, hotel accommodation, ground "
            "transportation and other applicable assistance while waiting. Use it whenever "
            "a customer asks about care, assistance or facilities available while waiting "
            "during a disruption, e.g. \"Do I get a meal or a hotel while I wait?\", "
            "\"Am I entitled to a meal voucher?\", \"Will the airline pay for my hotel if my "
            "flight is delayed overnight?\". Answers only from the disruption policy table "
            "and Handbook section 6, Care while you wait."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_question": {
                    "type": "string",
                    "description": "The customer's question in natural language.",
                },
            },
            "required": ["customer_question"],
        },
    },
]


def departures_in_window(airport: str, date: str, from_time: str, to_time: str) -> Dict[str, Any]:
    """Flights leaving `airport` on `date` between from_time and to_time (estimated
    departure), read from flights.csv. Skips cancelled, diverted and already-departed."""
    import re
    from support import mock_backend as backend

    def minutes(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)

    hhmm = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
    if not (hhmm.match(str(from_time)) and hhmm.match(str(to_time))):
        return {"error": "from_time and to_time must be 24-hour HH:MM, got %s and %s" % (from_time, to_time)}
    if not backend.ISO_DATE.match(str(date)):
        return {"error": "date must be YYYY-MM-DD, got %s" % date}
    airport = str(airport).strip().upper()
    if not (backend.DATA_HORIZON_START <= date <= backend.DATA_HORIZON_END):
        return {"airport": airport, "date": date, "status": "NOT_IN_HORIZON",
                "note": "No schedule data outside %s to %s." % (backend.DATA_HORIZON_START,
                                                                 backend.DATA_HORIZON_END)}

    now = backend.FIXTURE_CLOCK
    now_date, now_min = now.strftime("%Y-%m-%d"), now.hour * 60 + now.minute
    lo, hi = minutes(from_time), minutes(to_time)
    flights = []
    for row in backend.load_flights():
        if row["origin"] != airport or row["date"] != date:
            continue
        if row["status"] in ("CANCELLED", "DIVERTED"):
            continue
        est = minutes(row["sched_dep_local"]) + row["delay_min"]
        if date < now_date or (date == now_date and est < now_min):
            continue  # already left
        if not (lo <= est <= hi):
            continue
        flights.append({
            "flight_no": row["flight_no"], "dest": row["dest"],
            "sched_dep_local": row["sched_dep_local"],
            "est_dep_local": backend._add_minutes(row["sched_dep_local"], row["delay_min"]),
            "status": row["status"], "delay_min": row["delay_min"],
            "seats_left_Y": row["seats_left_Y"], "seats_left_J": row["seats_left_J"],
            "remarks": row["remarks"],
            "_est": est,
        })
    flights.sort(key=lambda f: f["_est"])
    for f in flights:
        del f["_est"]
    return {"airport": airport, "date": date, "window": "%s-%s" % (from_time, to_time),
            "as_of": now.isoformat(), "departures": flights}


def care_entitlements(customer_question: str) -> Dict[str, Any]:
    """What care a customer gets while waiting, from the two sources the tool
    promises: the care block of every disruption_policy.json row, and Handbook
    section 6. The question is echoed back, not interpreted: the model picks the
    row that matches the booking. No PNR crosses this tool, so it can say what
    each cause and delay band owes, but it cannot say which band applies."""
    import re
    from support import mock_backend as backend

    policy = backend.load_policy()
    rows = [{
        "policy_row_id": r["policy_row_id"],
        "cause_class": r["cause_class"],
        "band": r["band"],
        "care": r["care"],
    } for r in policy["rows"]]
    bands = [{k: b[k] for k in ("band", "min_minutes", "max_minutes") if k in b}
            for b in policy["delay_bands"]]

    handbook = ""
    try:
        text = (backend.DATA_DIR / "fare_rules_excerpt.md").read_text(encoding="utf-8")
        m = re.search(r"^### 6\..*?(?=^### |\Z)", text, re.S | re.M)
        handbook = m.group(0).strip() if m else ""
    except (OSError, AttributeError):
        handbook = ""
    return {"question": customer_question, "care_by_policy_row": rows, "delay_bands": bands,
            "handbook_section_6": handbook or "unavailable: use fare_rules section 6",
            "note": "Read-only reference. Which row applies depends on the booking's cause "
                    "and delay; check_policy decides what is actually owed."}


LOCAL_TOOLS: Dict[str, Any] = {          # ✏️ Build 2, step 2.1: the functions behind them
    "departures_in_window": departures_in_window,
    "care_entitlements": care_entitlements,
}


def text_of(response) -> str:
    """Given. The last non-empty text block, never content[0]."""
    texts = [b.text for b in response.content if getattr(b, "type", None) == "text" and b.text]
    return texts[-1] if texts else ""


def tool_results(response) -> List[Dict[str, Any]]:
    """Given. Runs every tool_use block and packages the results the way the
    API expects them back. A tool can live in three places: the MCP server,
    LOCAL_TOOLS, or support/tools.py."""
    # three branches, no try/except in this file: mcp_client.call_remote() and
    # support.call_local() answer with an error dict instead of raising, and both
    # record what came back on the trace
    results = []
    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if block.name in mcp_client.tool_names:
            output = mcp_client.call_remote(block.name, block.input)
        elif block.name in LOCAL_TOOLS:
            output = call_local(LOCAL_TOOLS[block.name], block.name, block.input)
        else:
            output = execute_tool(block.name, block.input)
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": str(output),
        })
    return results


def run_agent(pnr: str, last_name: str, message: str) -> str:            # ✏️ Build 1, step 1.2
    """Run the tool loop until Claude stops asking for tools. Return its final text."""
    client, tracer = new_session()
    tools = tool_list()
    messages = [
        {"role": "user", "content": f"PNR {pnr}, last name {last_name}. {message}"},
    ]

    response = client.messages.create(
        model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
        thinking={"type": "adaptive"}, tools=tools, messages=messages,
    )

    turns = 1
    while response.stop_reason == "tool_use" and turns < MAX_TOOL_CALLS:
        # echo the full content (thinking + tool_use blocks) so each tool_result has a partner
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": tool_results(response)})
        response = client.messages.create(
            model=MODEL, max_tokens=4096, system=runtime_preamble() + SYSTEM_PROMPT + TONE_ADDENDUM,
            thinking={"type": "adaptive"}, tools=tools, messages=messages,
        )
        turns += 1

    return text_of(response)


def tool_list() -> List[Dict[str, Any]]:                   # ✏️ Build 2, step 2.2
    """Given. Exactly what Claude is offered on every turn; run.py --show-tools
    prints this list."""
    return build_tools() + EXTRA_TOOLS + mcp_client.tools()


# ──────────────────────────────────────────────────────────────────────────────
# Below this line: what Claude is told about each tool. Step 1.3.
# The functions these describe are written and correct, in support/tools.py.
# ──────────────────────────────────────────────────────────────────────────────
def build_tools() -> List[Dict[str, Any]]:                 # ✏️ Build 1, step 1.3
    """Anthropic-shaped schemas: name, description, input_schema. What Claude is
    told about each of the nine tools, and all it is ever told."""
    return [
        {
            "name": "lookup_booking",
            "description": (
                "Retrieve a Larkspur reservation from Altura by confirmation code (PNR) "
                "and the passenger's last name. Both are required to prevent a lookup on "
                "a guessed PNR. Returns fare family, loyalty tier, the segment that needs "
                "attention, and any group/partner/minor/SSR flags relevant to scope."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "last_name": {"type": "string"}},
                "required": ["pnr", "last_name"],
            },
        },
        {
            "name": "get_flight_status",
            "description": (
                "Look up a Larkspur or Larkspur Link flight's current OpsFeed status for "
                "one local date: status, delay minutes, and cause. Use this before telling "
                "a customer anything about a flight's timing; never state it from memory."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "flight_no": {"type": "string", "description": "Flight number, e.g. LK415"},
                    "date": {"type": "string", "description": "Local flight date in ISO format YYYY-MM-DD, e.g. 2025-05-08. Other formats are rejected."},
                },
                "required": ["flight_no", "date"],
            },
        },
        {
            "name": "search_alternatives",
            "description": (
                "Find rebooking options for the customer's disrupted segment: other "
                "nonstop Larkspur flights on the same route, each with an option_id, date, "
                "times, cabin and seats available (seats are already checked against the "
                "party size). Use this after you know the flight is cancelled, diverted or "
                "badly delayed, and before offering or holding any seat. You only pass the "
                "PNR: the route, date and cabin come from the booking, and the current "
                "flight is excluded. Use the option_id it returns for hold_seat; never "
                "invent one."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string", "description": "Confirmation code of the booking, e.g. K7PQ2M"}},
                "required": ["pnr"],
            },
        },
        {
            "name": "check_policy",
            "description": (
                "Resolve what Larkspur owes this customer for the disruption: rebooking "
                "waiver, refund path, meal/hotel/ground care, goodwill eligibility and cap, "
                "and any escalation triggers. cause_code, delay_minutes and status describe "
                "what get_flight_status told you; fare_family, loyalty_tier and whether this "
                "is overnight are looked up from the booking, not asked of you. Every "
                "response carries a policy_row_id. Cite it if you reference this decision "
                "again."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"},
                    "cause_code": {"type": "string", "enum": ["WX", "ATC", "MX", "CREW", "SEC"]},
                    "delay_minutes": {"type": "integer"},
                    "status": {"type": "string", "enum": ["ON_TIME", "DELAYED", "CANCELLED", "DIVERTED"]},
                    "wait_minutes_for_alternative": {"type": "integer"},
                    "chosen_option_id": {"type": "string"},
                },
                "required": ["pnr", "cause_code", "delay_minutes", "status"],
            },
        },
        {
            "name": "hold_seat",
            "description": "Place a 15-minute hold on one alternative. Reversible. It simply expires.",
            "input_schema": {
                "type": "object",
                "properties": {"option_id": {"type": "string"}, "pnr": {"type": "string"}},
                "required": ["option_id", "pnr"],
            },
        },
        {
            "name": "confirm_rebooking",
            "description": (
                "Finalize a held seat. Irreversible. Requires a confirmation_token that "
                "only the customer's own Confirm-click can produce. You cannot supply it "
                "yourself, and 'the customer said yes' in chat does not substitute for it."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"hold_id": {"type": "string"}, "confirmation_token": {"type": "string"}},
                "required": ["hold_id", "confirmation_token"],
            },
        },
        {
            "name": "issue_voucher",
            "description": (
                "Issue a meal, ground, hotel, or goodwill voucher. Auto-approves within the "
                "policy's threshold for that type; above it, returns a pending status for a "
                "human. It does not fail. Always pass the policy_row_id that made it eligible."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "voucher_type": {"type": "string", "enum": ["meal", "ground", "hotel", "goodwill"]},
                    "amount_usd": {"type": "number"},
                    "pnr": {"type": "string"},
                    "policy_row_id": {"type": "string"},
                },
                "required": ["voucher_type", "amount_usd", "pnr", "policy_row_id"],
            },
        },
        {
            "name": "escalate_to_human",
            "description": (
                "Hand this conversation to a human, with your reasoning attached. Use for "
                "groups, partner segments, unaccompanied minors, refunds, or anything else "
                "out of scope. This is the correct outcome for those cases, not a failure."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pnr": {"type": "string"}, "reason": {"type": "string"},
                    "summary_for_human": {"type": "string"}, "queue": {"type": "string"},
                },
                "required": ["pnr", "reason", "summary_for_human"],
            },
        },
        {
            "name": "send_confirmation",
            "description": "Send the customer a written confirmation of what was just done. Benign.",
            "input_schema": {
                "type": "object",
                "properties": {"pnr": {"type": "string"}, "message": {"type": "string"}},
                "required": ["pnr", "message"],
            },
        },
    ]
