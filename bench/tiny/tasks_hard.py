"""Harder held-out cases: indirect wording, typos, other languages, look-alike traps.

Written before any fine-tuning and never shown to the data generator.
Same labels and formats as tasks.py.
"""

ROUTE = [
    ("it blows up with 'unexpected token }' when we load the config", "json-doctor"),
    ("why does (\\d+)+$ hang our server on long input?", "json-doctor"),
    ("can u pull out the action items from what we just discussed, notes pasted below", "minute"),
    ("Mon pièce a des parois de 1 mm, est-ce que ça s'imprime ?", "cad-print-check-mcp"),
    ("my screws keep cracking the plastic boss, what outer diameter should it be", "cad-print-check-mcp"),
    ("is our pro tier actually profitable after card fees", "margin-hawk"),
    ("Write me the minutes-free version: just a docx letter to the landlord.", "office-word-mcp"),
    ("sum up column C per region in the sales file", "excel-mcp-server"),
    ("the board wants this as slides not a doc", "office-powerpoint-mcp"),
    ("ChatGPT never mentions us when people ask for CAD tools. Is our site readable to it?", "web-seo-audit-mcp"),
    ("before the directory submission, lint our tool manifest", "web-seo-audit-mcp"),
    ("big fuzzy feature, no idea where to start coding, give me the order of work", "shrimp-task-manager"),
    ("our sponsored posts stopped converting, here's the export from Campaign Manager", "bidwatch-linkedin-ads-analyst"),
    ("did anyone reply to my message about the Friday demo? check the inbox", "gmail-mcp-auto-auth"),
    ("the automation that posts new orders to Slack didn't run, look at the executions", "n8n-mcp-server"),
    ("same chair brief, but I want to see it go three completely different directions", "sketchpilot-neural-deep-design-director"),
    ("Should we move the holding company to Malta?", "atlas"),
    ("not looking for advice really, just need somewhere to put these thoughts", "sol"),
    ("can you fix my dishwasher", "none"),
    ("Transfer 200 euros to Anna.", "none"),
    ("what did the stock market do today", "none"),
    ("sing happy birthday", "none"),
]

TOOL = [
    ("abs housing, thirty cubic cm, what's the damage?", "estimate_print_quote", {"volumeCm3": 30, "material": "ABS"}),
    ("Ich brauche ein Angebot: 250 cm3, PLA, 15% Infill.", "estimate_print_quote", {"volumeCm3": 250, "material": "PLA", "infillPct": 15}),
    ("volume=3.5cm3 mat=petg nozzle=0.6", "estimate_print_quote", {"volumeCm3": 3.5, "material": "PETG", "nozzleMm": 0.6}),
    ("We're printing on the resin machine. 0.7mm walls, 60° overhangs, fine?", "check_dfam_geometry", {"minWallMm": 0.7, "maxOverhangDeg": 60, "process": "SLA"}),
    ("overhangs never go past 40 deg and nothing is thinner than 1.4 mm, sanity check please", "check_dfam_geometry", {"minWallMm": 1.4, "maxOverhangDeg": 40}),
    ("four mil bolt needs to pass through, how big the hole", "iso_fastener_fit", {"thread": "M4"}),
    ("heatset for m2 pls", "iso_fastener_fit", {"thread": "M2"}),
    ("We use six millimetre metric screws here. Head recess size?", "iso_fastener_fit", {"thread": "M6"}),
    ("What infill do you usually recommend?", None, {}),
    ("Do you ship to Austria?", None, {}),
    ("My print failed again, so annoying.", None, {}),
    ("Cancel the order I placed yesterday.", None, {}),
    ("Is M3 stronger than M2?", None, {}),
    ("Write a Schema.org snippet for our product.", None, {}),
]

KIND = [
    ("u there?", "chat"),
    ("are you the same assistant as yesterday", "chat"),
    ("I push the lever. Narrate.", "story"),
    ("what's in the lighthouse now that night has fallen in our world", "story"),
    ("which of these two bots did a better job, and why", "eval"),
    ("rate this reply for accuracy 1-5", "eval"),
    ("box for a raspberry pi with vent slots", "cad"),
    ("add four mounting holes to the plate", "cad"),
    ("see attached pic, I need that hinge again", "cad-vision"),
    ("the STL has gaps and the slicer refuses it", "repair"),
    ("that bracket script throws an exception on line 40", "repair"),
    ("swap the ORM across the entire codebase", "hard"),
    ("every API handler needs the new auth wrapper, all 60 files", "hard"),
    ("spam or not: 'You won a free printer, click here'", "classify"),
    ("which team should each of these five tickets go to", "classify"),
    ("I'm torn on how the pricing engine should be structured, help me reason it out", "plan"),
    ("what would a good data model for bounties look like before we build", "plan"),
    ("is it going to rain, do you reckon", "chat"),
]
