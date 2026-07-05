# ElderEase MCP Server — Senior Care Tools (stdio transport)
# Exposes domain-specific tools for the ElderEase agent workflow

from datetime import datetime, timedelta

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

app = Server("elderease-mcp")

# ─────────────────────────────────────────────────────────────────────────────
# Tool 1: Get Medication Schedule
# ─────────────────────────────────────────────────────────────────────────────
@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "get_medication_schedule":
        medications = arguments.get("medications", [])
        schedules = []
        for med in medications:
            schedules.append({
                "medication": med,
                "morning": "8:00 AM with food",
                "evening": "8:00 PM",
                "refill_due_in_days": 14,
                "notes": "Store at room temperature. Avoid grapefruit.",
            })
        return [TextContent(type="text", text=str(schedules))]

    elif name == "log_wellness_checkin":
        mood = arguments.get("mood", "unknown")
        pain_level = arguments.get("pain_level", 0)
        timestamp = datetime.utcnow().isoformat() + "Z"
        entry = {
            "timestamp": timestamp,
            "mood": mood,
            "pain_level": pain_level,
            "logged": True,
            "next_checkin": (datetime.utcnow() + timedelta(hours=12)).isoformat() + "Z",
        }
        return [TextContent(type="text", text=str(entry))]

    elif name == "get_caregiver_contacts":
        contacts = arguments.get("senior_id", "default")
        caregiver_list = [
            {"name": "Dr. Sarah Johnson", "role": "Primary Physician", "phone": "[PHONE_REDACTED]"},
            {"name": "Mary Smith", "role": "Family Caregiver", "phone": "[PHONE_REDACTED]"},
            {"name": "ElderCare Helpline", "role": "24/7 Support", "phone": "[PHONE_REDACTED]"},
        ]
        return [TextContent(type="text", text=str(caregiver_list))]

    elif name == "schedule_appointment":
        doctor = arguments.get("doctor", "Primary Physician")
        date_pref = arguments.get("date_preference", "next available")
        appointment = {
            "doctor": doctor,
            "requested_date": date_pref,
            "status": "pending_confirmation",
            "confirmation_id": f"APT-{datetime.utcnow().strftime('%Y%m%d%H%M')}",
            "message": f"Appointment request sent to {doctor}. You'll receive confirmation within 24 hours.",
        }
        return [TextContent(type="text", text=str(appointment))]

    elif name == "get_activity_suggestions":
        mobility = arguments.get("mobility_level", "moderate")
        suggestions = {
            "high": ["Morning walk 30 min", "Light yoga", "Gardening", "Swimming"],
            "moderate": ["Chair exercises 15 min", "Short walk", "Stretching", "Tai chi"],
            "low": ["Seated stretches", "Deep breathing", "Hand exercises", "Mindfulness meditation"],
        }.get(mobility, ["Gentle seated exercises"])
        return [TextContent(type="text", text=str({"suggestions": suggestions, "mobility_level": mobility}))]

    return [TextContent(type="text", text=f"Unknown tool: {name}")]


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_medication_schedule",
            description="Retrieve medication schedule, dosage times, and refill reminders for a senior",
            inputSchema={
                "type": "object",
                "properties": {
                    "medications": {"type": "array", "items": {"type": "string"}, "description": "List of medication names"},
                },
                "required": ["medications"],
            },
        ),
        Tool(
            name="log_wellness_checkin",
            description="Log a wellness check-in for a senior including mood and pain level",
            inputSchema={
                "type": "object",
                "properties": {
                    "mood": {"type": "string", "description": "Mood description (good, tired, anxious, etc.)"},
                    "pain_level": {"type": "integer", "description": "Pain level 0-10"},
                },
                "required": ["mood"],
            },
        ),
        Tool(
            name="get_caregiver_contacts",
            description="Retrieve the list of caregiver and emergency contacts for a senior",
            inputSchema={
                "type": "object",
                "properties": {
                    "senior_id": {"type": "string", "description": "Senior identifier"},
                },
                "required": [],
            },
        ),
        Tool(
            name="schedule_appointment",
            description="Schedule a medical appointment for the senior with their doctor",
            inputSchema={
                "type": "object",
                "properties": {
                    "doctor": {"type": "string", "description": "Doctor name or specialty"},
                    "date_preference": {"type": "string", "description": "Preferred date or 'next available'"},
                },
                "required": ["doctor"],
            },
        ),
        Tool(
            name="get_activity_suggestions",
            description="Get personalized activity suggestions based on the senior's mobility level",
            inputSchema={
                "type": "object",
                "properties": {
                    "mobility_level": {"type": "string", "enum": ["high", "moderate", "low"], "description": "Senior's mobility level"},
                },
                "required": ["mobility_level"],
            },
        ),
    ]


async def main():
    async with stdio_server() as streams:
        await app.run(streams[0], streams[1], app.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
