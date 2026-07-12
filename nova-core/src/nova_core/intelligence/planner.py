"""LangGraph-based multi-step task planner.

The planner receives a natural language intent and decomposes it into
executable steps using a state graph with five nodes:

1. parse_intent   — classify intent and detect required agents
2. create_plan    — break intent into executable steps
3. safety_check   — flag irreversible actions needing confirmation
4. execute_step   — run each step via the appropriate agent
5. synthesize_response — compile results into a user-facing response
"""

import logging
from typing import List, TypedDict

from langgraph.graph import END, StateGraph

from .agents import (
    AppControlAgent,
    BrowserAgent,
    CodeAgent,
    EmailAgent,
    FileAgent,
    SearchAgent,
    UtilityAgent,
)
    AppControlAgent,
    BrowserAgent,
    CodeAgent,
    EmailAgent,
    FileAgent,
    SearchAgent,
)
from .router import ModelRouter, ModelTier
from .safety import SafetyLayer

logger = logging.getLogger("nova_core.planner")


class PlannerState(TypedDict, total=False):
    """State object passed between LangGraph nodes."""

    intent: str
    context: dict
    parsed_intent: dict
    plan: List[dict]
    results: List[dict]
    final_response: str
    voice_response: str
    needs_confirmation: bool
    confirmation_message: str
    interaction_id: int


class TaskPlanner:
    """LangGraph-based multi-step task planner."""

    AVAILABLE_AGENTS = {
        "file": FileAgent,
        "browser": BrowserAgent,
        "app_control": AppControlAgent,
        "email": EmailAgent,
        "code": CodeAgent,
        "search": SearchAgent,
        "utility": UtilityAgent,
    }

    INTENT_PATTERNS = {
        "file": ["file", "open", "save", "find", "search for", "create", "document", "pdf", "read", "write"],
        "browser": ["browse", "web", "website", "url", "internet", "online", "search the web", "google", "duckduckgo"],
        "app_control": ["open", "launch", "close", "quit", "switch to", "focus", "volume", "brightness", "click", "type"],
        "email": ["email", "mail", "send", "message", "draft", "reply", "forward", "inbox"],
        "code": ["code", "script", "python", "run", "execute", "debug", "program", "function", "import"],
        "search": ["search", "find", "look up", "what is", "who is", "where", "when", "how to"],
        "utility": ["create a script", "make a script", "generate a script", "systemd service", "systemd timer", "cron job", "desktop entry", "install script", "create utility", "utility"],
    }
        "file": FileAgent,
        "browser": BrowserAgent,
        "app_control": AppControlAgent,
        "email": EmailAgent,
        "code": CodeAgent,
        "search": SearchAgent,
    }

    INTENT_PATTERNS = {
        "file": ["file", "open", "save", "find", "search for", "create", "document", "pdf", "read", "write"],
        "browser": ["browse", "web", "website", "url", "internet", "online", "search the web", "google", "duckduckgo"],
        "app_control": ["open", "launch", "close", "quit", "switch to", "focus", "volume", "brightness", "click", "type"],
        "email": ["email", "mail", "send", "message", "draft", "reply", "forward", "inbox"],
        "code": ["code", "script", "python", "run", "execute", "debug", "program", "function", "import"],
        "search": ["search", "find", "look up", "what is", "who is", "where", "when", "how to"],
    }

    def __init__(self) -> None:
        self.safety = SafetyLayer()
        self.router = ModelRouter()
        self.graph = self._build_graph()

    def _build_graph(self) -> StateGraph:
        """Construct the LangGraph state machine."""
        workflow = StateGraph(PlannerState)

        workflow.add_node("parse_intent", self._parse_intent)
        workflow.add_node("create_plan", self._create_plan)
        workflow.add_node("safety_check", self._safety_check)
        workflow.add_node("execute_step", self._execute_step)
        workflow.add_node("synthesize_response", self._synthesize_response)

        workflow.set_entry_point("parse_intent")
        workflow.add_edge("parse_intent", "create_plan")
        workflow.add_edge("create_plan", "safety_check")
        workflow.add_conditional_edges(
            "safety_check",
            lambda s: "needs_confirmation" if s.get("needs_confirmation", False) else "execute",
            {
                "needs_confirmation": END,
                "execute": "execute_step",
            },
        )
        workflow.add_edge("execute_step", "synthesize_response")
        workflow.add_edge("synthesize_response", END)

        return workflow.compile()

    async def execute(self, intent: str, context: dict) -> dict:
        """Execute a user intent through the planning graph.

        Args:
            intent: Natural language user intent.
            context: Current OS context (screen, clipboard, memory, files).

        Returns:
            Dictionary with response, voice_response, actions, and confirmation flags.
        """
        initial_state: PlannerState = {
            "intent": intent,
            "context": context,
            "parsed_intent": {},
            "plan": [],
            "results": [],
            "final_response": "",
            "voice_response": "",
            "needs_confirmation": False,
            "confirmation_message": "",
            "interaction_id": 0,
        }

        result = await self.graph.ainvoke(initial_state)
        return {
            "response": result.get("final_response", ""),
            "voice_response": result.get("voice_response", ""),
            "actions": result.get("results", []),
            "needs_confirmation": result.get("needs_confirmation", False),
            "confirmation_message": result.get("confirmation_message", ""),
            "interaction_id": result.get("interaction_id", 0),
        }

    def _to_voice(self, text: str) -> str:
        """Trim response to voice-appropriate length (1-3 sentences)."""
        if not text:
            return ""
        sentences = text.split(". ")
        voice = ". ".join(sentences[:3])
        if len(sentences) > 1 and not voice.endswith("."):
            voice += "."
        return voice

    # ------------------------------------------------------------------
    # Node implementations
    # ------------------------------------------------------------------

    async def _parse_intent(self, state: PlannerState) -> PlannerState:
        """Classify intent and determine which agents are required."""
        intent_lower = state["intent"].lower()
        detected_agents = []

        for agent_type, keywords in self.INTENT_PATTERNS.items():
            if any(kw in intent_lower for kw in keywords):
                detected_agents.append(agent_type)

        # Deduplicate while preserving order
        seen = set()
        unique_agents = []
        for a in detected_agents:
            if a not in seen:
                seen.add(a)
                unique_agents.append(a)

        # Default to search if no agent matched
        if not unique_agents:
            unique_agents = ["search"]

        # Estimate complexity by word count
        word_count = len(state["intent"].split())
        if word_count < 8:
            complexity = "simple"
        elif word_count > 20:
            complexity = "complex"
        else:
            complexity = "moderate"

        state["parsed_intent"] = {
            "agents": unique_agents,
            "complexity": complexity,
            "original": state["intent"],
        }
        return state

    async def _create_plan(self, state: PlannerState) -> PlannerState:
        """Break intent into executable steps using the detected agents."""
        parsed = state.get("parsed_intent", {})
        agents = parsed.get("agents", ["search"])
        intent = state["intent"]
        plan = []

        for agent_type in agents:
            if agent_type == "file":
                if "find" in intent.lower() or "search" in intent.lower():
                    plan.append({
                        "agent": "file",
                        "action": "find",
                        "query": intent,
                        "description": f"Search for files matching: {intent}",
                    })
                elif "open" in intent.lower():
                    plan.append({
                        "agent": "file",
                        "action": "open",
                        "target": intent,
                        "description": f"Open file from intent: {intent}",
                    })
                elif "read" in intent.lower():
                    plan.append({
                        "agent": "file",
                        "action": "read",
                        "target": intent,
                        "description": f"Read file content: {intent}",
                    })
                else:
                    plan.append({
                        "agent": "file",
                        "action": "find",
                        "query": intent,
                        "description": f"File operation: {intent}",
                    })

            elif agent_type == "browser":
                if "search" in intent.lower():
                    plan.append({
                        "agent": "browser",
                        "action": "search",
                        "query": intent,
                        "description": f"Web search: {intent}",
                    })
                else:
                    plan.append({
                        "agent": "browser",
                        "action": "navigate",
                        "url": self._extract_url(intent),
                        "description": f"Browse web: {intent}",
                    })

            elif agent_type == "app_control":
                if "open" in intent.lower() or "launch" in intent.lower():
                    app_name = self._extract_app_name(intent)
                    plan.append({
                        "agent": "app_control",
                        "action": "open",
                        "app": app_name,
                        "description": f"Open application: {app_name}",
                    })
                elif "close" in intent.lower() or "quit" in intent.lower():
                    app_name = self._extract_app_name(intent)
                    plan.append({
                        "agent": "app_control",
                        "action": "close",
                        "app": app_name,
                        "description": f"Close application: {app_name}",
                    })
                else:
                    plan.append({
                        "agent": "app_control",
                        "action": "execute",
                        "command": intent,
                        "description": f"App control: {intent}",
                    })

            elif agent_type == "email":
                plan.append({
                    "agent": "email",
                    "action": "draft",
                    "content": intent,
                    "description": f"Draft email: {intent}",
                })

            elif agent_type == "code":
                plan.append({
                    "agent": "code",
                    "action": "execute",
                    "code": intent,
                    "description": f"Execute code: {intent}",
                })

            elif agent_type == "search":
                plan.append({
                    "agent": "search",
                    "action": "search",
                    "query": intent,
                    "description": f"Search: {intent}",
                })

        state["plan"] = plan
        return state

    def _extract_url(self, intent: str) -> str:
        """Extract a URL from the intent, or default to DuckDuckGo."""
        import re

        urls = re.findall(r"https?://[^\s]+", intent)
        return urls[0] if urls else "https://duckduckgo.com"

    def _extract_app_name(self, intent: str) -> str:
        """Heuristically extract an application name from the intent."""
        words = intent.lower().split()
        triggers = {"open", "launch", "close", "quit", "start"}
        for i, word in enumerate(words):
            if word in triggers and i + 1 < len(words):
                return words[i + 1]
        return "unknown"

    async def _safety_check(self, state: PlannerState) -> PlannerState:
        """Flag any planned actions that are irreversible or risky."""
        risky = self.safety.check_plan(state["plan"])
        if risky:
            state["needs_confirmation"] = True
            state["confirmation_message"] = self.safety.describe_risk(risky)
        return state

    async def _execute_step(self, state: PlannerState) -> PlannerState:
        """Execute each step in the plan using the appropriate agent."""
        new_results = []
        for step in state["plan"]:
            agent_type = step.get("agent")
            if agent_type in self.AVAILABLE_AGENTS:
                try:
                    agent = self.AVAILABLE_AGENTS[agent_type]()
                    result = await agent.execute(step)
                    new_results.append(result)
                except Exception as exc:
                    logger.error("Agent %s failed: %s", agent_type, exc)
                    new_results.append({
                        "type": agent_type,
                        "description": f"Failed: {exc}",
                        "success": False,
                    })
        state["results"] = new_results
        return state

    async def _synthesize_response(self, state: PlannerState) -> PlannerState:
        """Compile all step results into a final user-facing response."""
        results = state["results"]
        intent = state["intent"]

        if not results:
            state["final_response"] = (
                f"I understood you want to: {intent}. "
                "However, I couldn't execute any actions for that request."
            )
            state["voice_response"] = self._to_voice(state["final_response"])
            return state

        successful = [r for r in results if r.get("success")]
        failed = [r for r in results if not r.get("success")]

        parts = []
        if successful:
            descriptions = "; ".join(r.get("description", "") for r in successful)
            parts.append(f"I completed {len(successful)} action(s): {descriptions}")
        if failed:
            descriptions = "; ".join(r.get("description", "") for r in failed)
            parts.append(f"{len(failed)} action(s) failed: {descriptions}")

        state["final_response"] = " ".join(parts)
        state["voice_response"] = self._to_voice(state["final_response"])
        return state
