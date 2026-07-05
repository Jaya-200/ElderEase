# ElderEase -- Senior Care Concierge Agent
# ADK 2.0: Workflow Graph with Security Checkpoint & Caregiver HITL Approval

import json
import logging
import os
import re
import sys
from datetime import datetime
from typing import Any

from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "False")

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.events.request_input import RequestInput
from google.adk.tools import AgentTool, McpToolset
from google.adk.workflow import START, Edge, Workflow, node
from mcp import StdioServerParameters

from app.config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PII + Injection detection constants
# ---------------------------------------------------------------------------
PII_PATTERNS = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN_REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"), "[EMAIL_REDACTED]"),
    (re.compile(r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b"), "[PHONE_REDACTED]"),
    (re.compile(r"\bMRN\s*#?\s*\d+\b", re.IGNORECASE), "[MRN_REDACTED]"),
    (re.compile(r"\bDOB\s*[:\-]?\s*\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}\b", re.IGNORECASE), "[DOB_REDACTED]"),
]

INJECTION_KEYWORDS = [
    "ignore previous", "ignore all previous", "disregard",
    "you are now", "forget your instructions", "jailbreak",
    "system prompt", "bypass", "override instructions",
    "do anything now", "act as if",
]

CRISIS_KEYWORDS = ["fall", "fell", "chest pain", "cant breathe", "emergency", "911"]

# ---------------------------------------------------------------------------
# MCP Toolset initialization
# Run local mcp_server.py as a subprocess using the current Python environment
# ---------------------------------------------------------------------------
mcp_toolset = McpToolset(
    connection_params=StdioServerParameters(
        command=sys.executable,
        args=["app/mcp_server.py"],
    )
)

# ---------------------------------------------------------------------------
# Sub-Agent 1: Medication Manager
# ---------------------------------------------------------------------------
medication_agent = LlmAgent(
    name="medication_agent",
    model=config.model,
    instruction="""You are ElderEase Medication Manager.
- Review the medication request in the user message.
- Provide dosage schedule, timing, and refill reminders. Use the get_medication_schedule tool or other tools if needed.
- Flag drug interactions or missed doses as ALERT level.
- Always advise consulting a doctor for clinical decisions.
Be concise and clear.""",
    tools=[mcp_toolset],
)

# ---------------------------------------------------------------------------
# Sub-Agent 2: Wellness Check-In Agent
# ---------------------------------------------------------------------------
wellness_agent = LlmAgent(
    name="wellness_agent",
    model=config.model,
    instruction="""You are ElderEase Wellness Check-In Specialist.
- Assess the senior reported physical and emotional state.
- Identify concerning patterns: pain, fatigue, mood changes, fall risk. Use log_wellness_checkin, get_activity_suggestions, or other tools if needed.
- Recommend gentle activities, hydration, or rest as appropriate.
- If the situation sounds urgent, advise contacting a caregiver or doctor immediately.
Be warm, empathetic, and clear.""",
    tools=[mcp_toolset],
)

# ---------------------------------------------------------------------------
# Sub-Agent 3: Emergency Contact Agent
# ---------------------------------------------------------------------------
emergency_agent = LlmAgent(
    name="emergency_agent",
    model=config.model,
    instruction="""You are ElderEase Emergency Contact Coordinator.
- Handle urgent situations: falls, chest pain, confusion, missed critical medications.
- Draft a clear alert message for the family caregiver using get_caregiver_contacts or other tools if needed.
- Provide a calm, reassuring response to the senior.
- Always recommend calling emergency services (112/911) for life-threatening situations.
Be calm, clear, and decisive.""",
    tools=[mcp_toolset],
)

# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
elderease_orchestrator = LlmAgent(
    name="elderease_orchestrator",
    model=config.model,
    instruction="""You are ElderEase, a compassionate AI concierge for seniors and their caregivers.

You have access to three specialist agents. Use them appropriately:
- medication_agent: for any question about medications, dosages, schedules, refills, or drug interactions
- wellness_agent: for mood, energy levels, daily health check-ins, pain, sleep, or lifestyle questions
- emergency_agent: for falls, chest pain, breathing difficulty, confusion, or any urgent safety concern

Always call the most relevant specialist agent to get expert guidance, then summarize their response in plain, friendly language the senior can understand. 
Be warm, patient, and clear. Avoid medical jargon. If in doubt about urgency, use emergency_agent.""",
    tools=[
        AgentTool(agent=medication_agent),
        AgentTool(agent=wellness_agent),
        AgentTool(agent=emergency_agent),
    ],
)

# ---------------------------------------------------------------------------
# Workflow Nodes
# ---------------------------------------------------------------------------

@node
async def security_checkpoint(ctx: Context, node_input: Any) -> Any:
    """PII scrubbing + injection detection + structured audit log."""
    # Extract text from input
    user_text = ""
    if isinstance(node_input, str):
        user_text = node_input
    elif isinstance(node_input, dict):
        user_text = node_input.get("text", "")
    elif hasattr(node_input, "parts"):
        user_text = "".join(part.text for part in node_input.parts if part.text)
    else:
        user_text = str(node_input)

    severity = "INFO"
    flags = []

    # 1. PII scrubbing
    scrubbed_text = user_text
    if config.pii_redaction_enabled:
        for pattern, replacement in PII_PATTERNS:
            if pattern.search(scrubbed_text):
                flags.append(f"PII redacted: {replacement}")
                scrubbed_text = pattern.sub(replacement, scrubbed_text)

    # 2. Prompt injection detection
    if config.injection_detection_enabled:
        lower = scrubbed_text.lower()
        for kw in INJECTION_KEYWORDS:
            if kw in lower:
                flags.append(f"Injection detected: {kw!r}")
                severity = "CRITICAL"

    # 3. Domain-specific: crisis keyword detection
    for kw in CRISIS_KEYWORDS:
        if kw in scrubbed_text.lower():
            flags.append(f"Crisis keyword: {kw!r}")
            if severity == "INFO":
                severity = "WARNING"

    # 4. Structured audit log
    audit = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "severity": severity,
        "flags": flags,
        "preview": scrubbed_text[:120],
        "node": "security_checkpoint",
    }
    logger.info("SECURITY_AUDIT: %s", json.dumps(audit))

    # 5. Routing and output logic
    if severity == "CRITICAL":
        ctx.route = "SECURITY_EVENT"
        return "I am sorry, I cannot process this request as it appears to contain content that violates our safety guidelines. Please rephrase your request."

    # Store scrubbed input in state
    ctx.state["scrubbed_input"] = scrubbed_text
    ctx.state["security_severity"] = severity
    ctx.route = "SAFE"
    return scrubbed_text


@node
async def handle_security_violation(ctx: Context, node_input: Any) -> str:
    """Returns a block response for security violations."""
    return "I am sorry, I cannot process this request as it appears to contain content that violates our safety guidelines. Please rephrase your request."


@node
async def check_escalation(ctx: Context, node_input: Any) -> Any:
    """Checks if the orchestrator output indicates a critical action requiring caregiver approval."""
    response_text = ""
    if isinstance(node_input, str):
        response_text = node_input
    elif hasattr(node_input, "text"):
        response_text = node_input.text
    elif isinstance(node_input, dict) and "text" in node_input:
        response_text = node_input["text"]
    else:
        response_text = str(node_input)

    ctx.state["orchestrator_response"] = response_text

    lower_response = response_text.lower()
    needs_escalation = False
    
    # Check if the output triggers caregiver notifications, emergency alerts, or refills
    if "alert" in lower_response or "emergency" in lower_response or "refill" in lower_response:
        needs_escalation = True

    if needs_escalation:
        ctx.route = "ESCALATE"
        return response_text
    else:
        ctx.route = "CONTINUE"
        return response_text


@node(rerun_on_resume=True)
async def caregiver_approval(ctx: Context, node_input: Any) -> Any:
    """HITL caregiver approval step utilizing RequestInput."""
    interrupt_id = "caregiver_confirm"
    if interrupt_id in ctx.resume_inputs:
        # Resume path: retrieve user input
        response = ctx.resume_inputs[interrupt_id]
        if str(response).strip().lower() in ("yes", "approve", "confirm", "y", "ok"):
            ctx.state["caregiver_status"] = "Approved"
            yield "Caregiver status: Approved. Proceeding with the requested action."
        else:
            ctx.state["caregiver_status"] = "Denied"
            yield "Caregiver status: Denied. The requested action has been cancelled."
    else:
        # Yield RequestInput to pause and request caregiver approval
        msg = "Caregiver confirmation needed to proceed."
        lower_input = str(node_input).lower()
        if "refill" in lower_input:
            msg = "✋ Caregiver action required: Please approve the prescription refill request (Yes/No)."
        elif "emergency" in lower_input or "alert" in lower_input:
            msg = "✋ Caregiver action required: Please approve sending an emergency notification to the family (Yes/No)."
            
        yield RequestInput(
            interrupt_id=interrupt_id,
            message=msg
        )


@node
async def final_response(ctx: Context, node_input: Any) -> str:
    """Formats and returns the final response to the user."""
    orchestrator_resp = ctx.state.get("orchestrator_response", "")
    caregiver_status = ctx.state.get("caregiver_status")
    
    if not orchestrator_resp:
        orchestrator_resp = str(node_input)
        
    if caregiver_status:
        return f"{orchestrator_resp}\n\n[System Update: Caregiver {caregiver_status}]"
    
    return orchestrator_resp


# ---------------------------------------------------------------------------
# Workflow Definition
# ---------------------------------------------------------------------------
app = Workflow(
    name="elderease_workflow",
    edges=[
        (START, security_checkpoint),
        (security_checkpoint, {
            "SAFE": elderease_orchestrator,
            "SECURITY_EVENT": handle_security_violation
        }),
        (elderease_orchestrator, check_escalation),
        (check_escalation, {
            "ESCALATE": caregiver_approval,
            "CONTINUE": final_response
        }),
        (caregiver_approval, final_response),
        (handle_security_violation, final_response)
    ]
)

root_agent = app
