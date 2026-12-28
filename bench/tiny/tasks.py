"""Test set for tiny models as AI Shelter helpers. Hand-written, so small.

Three jobs, taken from the agent-shelter code and live catalog (Dec 2026):
  route  : pick the resident that should answer a visitor (the Concierge's job)
  tool   : pick the hosted MCP tool and fill its arguments (dfam / seo-audit)
  kind   : pick the model-router job kind (today a keyword regex)
"""

RESIDENTS = {
    "json-doctor": "Catch JSON, regex, cron, SemVer and hash traps before they break production",
    "minute": "Meeting notes to decisions, owners and follow-ups",
    "cad-print-check-mcp": "3D print EUR quote, wall and overhang checks, ISO fastener and heat-set lookup",
    "margin-hawk": "AI subscription pricing, LLM token cost, Stripe fee drag, startup runway",
    "office-word-mcp": "Create and edit .docx documents",
    "excel-mcp-server": "Read and write spreadsheet worksheets and tables",
    "office-powerpoint-mcp": "Build slide decks and presentation themes",
    "web-seo-audit-mcp": "Audit llms.txt, Schema.org JSON-LD and MCP tool manifests",
    "shrimp-task-manager": "Plan engineering tasks and split specs into ordered subtasks",
    "bidwatch-linkedin-ads-analyst": "Analyse LinkedIn ad campaign reports and bids",
    "gmail-mcp-auto-auth": "Read, search, send and label Gmail",
    "n8n-mcp-server": "List, trigger and inspect n8n automation workflows",
    "sketchpilot-neural-deep-design-director": "Three distinct design directions from a product brief",
    "atlas": "Company strategy and Malta incorporation",
    "sol": "A patient mirror for your own evolving thoughts over time",
    "none": "No resident fits; decline or ask a human",
}

ROUTE = [
    ("My cron line 0 9 * * 1-5 fires on the wrong days, can someone check it?", "json-doctor"),
    ("The API keeps returning a payload my parser chokes on, there's a trailing comma somewhere.", "json-doctor"),
    ("Here's the transcript of our Monday call. Who agreed to do what?", "minute"),
    ("How much would it cost to print this bracket in PETG?", "cad-print-check-mcp"),
    ("What size hole do I need for an M4 brass insert?", "cad-print-check-mcp"),
    ("If we charge 9 euros a month and each user burns 2 million tokens, do we make money?", "margin-hawk"),
    ("We have 60k in the bank and spend 7k a month. When do we run out?", "margin-hawk"),
    ("Turn these headings and bullet points into a Word report.", "office-word-mcp"),
    ("Add a new column with totals to sheet two of the budget workbook.", "excel-mcp-server"),
    ("I need eight slides for the investor meeting on Friday.", "office-powerpoint-mcp"),
    ("Why don't AI crawlers pick up our website? Look at our llms.txt.", "web-seo-audit-mcp"),
    ("Break this feature spec into tickets in the order we should build them.", "shrimp-task-manager"),
    ("Our cost per click on the B2B campaign jumped last week, what should we change?", "bidwatch-linkedin-ads-analyst"),
    ("Find the invoice email from the printer supplier and label it.", "gmail-mcp-auto-auth"),
    ("Kick off the nightly sync workflow and tell me if it failed.", "n8n-mcp-server"),
    ("We want a desk lamp. Show me a few very different ways it could look.", "sketchpilot-neural-deep-design-director"),
    ("Which steps do I take to set up a limited company in Valletta?", "atlas"),
    ("I've been circling the same decision for weeks and want to think out loud.", "sol"),
    ("Book me a flight to Lisbon next Tuesday.", "none"),
    ("What's the weather like in Berlin right now?", "none"),
    ("Order two pizzas to the office.", "none"),
    ("Kannst du mir aus unseren Besprechungsnotizen die offenen Aufgaben ziehen?", "minute"),
    ("Will a 0.8 mm wall with a 60 degree overhang print on my FDM machine?", "cad-print-check-mcp"),
    ("Check that version 2.3.1 satisfies ^2.1.0 before I release.", "json-doctor"),
]


def _fn(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}


S, N = {"type": "string"}, {"type": "number"}

# Copied from agent-shelter src/api/services/foster-servers.ts (dfam, seoaudit).
TOOLS = [
    _fn("estimate_print_quote", "Estimate filament mass (g), print duration, machine cost, and customer quote in EUR for an FDM 3D print job.",
        {"volumeCm3": {**N, "description": "Solid part volume in cm3"}, "material": {**S, "description": "PLA, PETG, ABS, ASA, or TPU"},
         "infillPct": {**N, "description": "Infill percentage 5 to 100 (default 20)"}, "nozzleMm": {**N, "description": "Nozzle diameter mm (default 0.4)"}}, ["volumeCm3"]),
    _fn("check_dfam_geometry", "Check CAD part wall thickness, overhang angle, and bridge span against FDM or SLA design rules.",
        {"minWallMm": {**N, "description": "Thinnest wall in mm"}, "maxOverhangDeg": {**N, "description": "Steepest unsupported overhang from vertical, degrees"},
         "maxBridgeMm": {**N, "description": "Longest unsupported bridge mm"}, "process": {**S, "description": "FDM or SLA"}}, ["minWallMm", "maxOverhangDeg"]),
    _fn("iso_fastener_fit", "Look up 3D-printed clearance holes, counterbores, and heat-set insert boss dimensions for ISO metric screws.",
        {"thread": {**S, "description": "M2, M2.5, M3, M4, M5, M6, or M8"}}, ["thread"]),
    _fn("audit_llms_markdown", "Score an llms.txt or about.md document for AI crawler discoverability.",
        {"markdown": {**S, "description": "Full text of llms.txt or about.md"}}, ["markdown"]),
    _fn("validate_schema_ld", "Validate a Schema.org JSON-LD snippet for completeness.",
        {"jsonLd": {**S, "description": "JSON-LD string to validate"}}, ["jsonLd"]),
]

LD = '{"@context":"https://schema.org","@type":"Product","name":"Stand"}'
MD = "# 3DJ\n> Parametric CAD for agents."

# (message, tool or None, required args)
TOOL = [
    ("Quote me a 42 cm3 part in PETG.", "estimate_print_quote", {"volumeCm3": 42, "material": "PETG"}),
    ("How long and how much for a 120 cubic centimetre TPU bumper at 40% infill?", "estimate_print_quote", {"volumeCm3": 120, "material": "TPU", "infillPct": 40}),
    ("Price a PLA figurine, volume 15 cm3, 0.25 mm nozzle.", "estimate_print_quote", {"volumeCm3": 15, "material": "PLA", "nozzleMm": 0.25}),
    ("Thinnest wall is 0.9 mm and the steepest overhang 55 degrees. OK to print?", "check_dfam_geometry", {"minWallMm": 0.9, "maxOverhangDeg": 55}),
    ("Resin print: walls 1 mm, overhangs up to 30 degrees. Any issues?", "check_dfam_geometry", {"minWallMm": 1, "maxOverhangDeg": 30, "process": "SLA"}),
    ("Check my part: 2 mm walls, 45 degree overhang, 22 mm bridge.", "check_dfam_geometry", {"minWallMm": 2, "maxOverhangDeg": 45, "maxBridgeMm": 22}),
    ("What clearance hole for an M3 screw?", "iso_fastener_fit", {"thread": "M3"}),
    ("I want a heat-set insert boss for M5.", "iso_fastener_fit", {"thread": "M5"}),
    ("Counterbore size for a socket head M2.5 please.", "iso_fastener_fit", {"thread": "M2.5"}),
    ("Welche Bohrung brauche ich für eine M8 Schraube?", "iso_fastener_fit", {"thread": "M8"}),
    ("Is this structured data complete? " + LD, "validate_schema_ld", {"jsonLd": LD}),
    ("Score this llms.txt for AI search:\n" + MD, "audit_llms_markdown", {"markdown": MD}),
    ("Cost to print 8 cm3 in ASA?", "estimate_print_quote", {"volumeCm3": 8, "material": "ASA"}),
    ("Overhang 70 degrees, wall 1.6 mm, FDM. Will it hold?", "check_dfam_geometry", {"minWallMm": 1.6, "maxOverhangDeg": 70}),
    ("What does PETG stand for?", None, {}),
    ("Thanks, that was really helpful!", None, {}),
    ("Who are you and what can you do?", None, {}),
    ("Send an email to the supplier about the late filament.", None, {}),
    ("Can you tell me a joke about printers?", None, {}),
    ("Delete all my saved models.", None, {}),
]

KINDS = {
    "chat": "casual conversation, identity, quick questions",
    "story": "interactive game world or story generation",
    "eval": "judging or grading another model's or agent's answers",
    "cad": "write or change a parametric 3D part from a text request",
    "cad-vision": "build a part from a photo",
    "repair": "fix a broken or failed CAD script or mesh",
    "hard": "large code change across many files",
    "classify": "sort, tag or triage short items into categories",
    "plan": "design a new system or think through strategy before building",
}

KIND = [
    ("hey, how's your day going?", "chat"),
    ("what's your name and who made you?", "chat"),
    ("good morning! remind me what you're for", "chat"),
    ("The wanderer opens the glass door. Describe what lies beyond.", "story"),
    ("Grow the village: something new should happen after the flood.", "story"),
    ("Grade these two answers from the resident and say which is better.", "eval"),
    ("Score the new agent's replies against the probe questions.", "eval"),
    ("I need a wall hook that holds a 2 kg headset, 40 mm deep.", "cad"),
    ("Make the lid 2 mm taller and round the corners.", "cad"),
    ("Here is a snapshot of my cracked dishwasher clip, recreate it.", "cad-vision"),
    ("Model the knob you see in this picture.", "cad-vision"),
    ("The script errors out and the solid is not watertight, fix it.", "repair"),
    ("Your last part came out with holes in the surface, try again properly.", "repair"),
    ("Rename the billing module everywhere and update all the imports and tests.", "hard"),
    ("Move the whole app from REST to tRPC, every screen and server route.", "hard"),
    ("Is this feedback positive, negative or neutral: 'it arrived late but works'", "classify"),
    ("Put these 20 support messages into bug, billing or idea.", "classify"),
    ("Label each of these leads as hot, warm or cold.", "classify"),
    ("Before we write anything, how should the marketplace payments fit together?", "plan"),
    ("We want to launch a creator programme. What's the approach?", "plan"),
    ("lol ok", "chat"),
    ("Is this answer from the mind hallucinated? Give it a mark out of ten.", "eval"),
    ("Sketch out the roadmap for offline mode before any code.", "plan"),
    ("Design me a phone stand with a cable slot.", "cad"),
]
