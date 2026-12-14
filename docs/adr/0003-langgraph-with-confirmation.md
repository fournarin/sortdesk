# 3. LangGraph for the agent, with a pause before any outgoing action

Status: accepted (my call, Dec 2026)

Job 2 has to stop, wait for the shift lead, then carry on. LangGraph's interrupt does
this; every tool that sends or changes something goes behind one.

Rejected: a hand-written tool loop. Shorter at first, but pause-and-resume is the part
most likely to break, and it would have to be built from scratch.

Until the agent exists, `app/sortdesk_app/agent.py` answers from one SQL query with the
same return shape, so the API and page don't change when it lands.
