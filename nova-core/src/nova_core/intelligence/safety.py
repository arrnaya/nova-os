"""Safety layer — flags risky actions requiring user confirmation."""

from typing import Any, Dict, List


class SafetyLayer:
    """Checks plans for risky actions requiring user confirmation."""

    RISKY_ACTIONS = [
        "delete", "remove", "rm ", "send", "email", "mail", "format",
        "wipe", "destroy", "overwrite", "replace", "uninstall", "purge",
        "kill", "terminate", "shutdown", "reboot", "power off",
        "transfer", "pay", "purchase", "buy", "subscribe",
    ]

    IRREVERSIBLE_TYPES = {
        "email_send", "file_delete", "system_format", "money_transfer",
    }

    def check_plan(self, plan: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Return any steps from the plan that are considered risky.

        Args:
            plan: List of plan step dictionaries.

        Returns:
            Subset of steps that match risky keywords or irreversible types.
        """
        risky = []
        for step in plan:
            action_desc = step.get("action", "") + " " + step.get("description", "")
            action_lower = action_desc.lower()
            if any(risk in action_lower for risk in self.RISKY_ACTIONS):
                risky.append(step)
            elif step.get("agent") == "email" and "send" in action_lower:
                risky.append(step)
        return risky

    def describe_risk(self, risky_steps: List[Dict[str, Any]]) -> str:
        """Generate a human-readable confirmation message for risky steps.

        Args:
            risky_steps: List of risky plan steps.

        Returns:
            Confirmation message explaining the risk.
        """
        actions = [step.get("description", "unknown action") for step in risky_steps]
        if len(actions) == 1:
            return (
                f"This action requires confirmation: {actions[0]}. "
                "Please confirm to proceed."
            )
        return (
            f"These actions require confirmation: {'; '.join(actions)}. "
            "Please confirm to proceed."
        )
