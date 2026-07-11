"""Calendar integration stub — provides basic calendar operations."""

from datetime import datetime, timedelta
from typing import Dict, List, Optional


class CalendarIntegration:
    """Calendar integration stub.

    Supports basic event management. In production, this would connect to
    a real calendar provider (Google Calendar, caldav, etc.).
    """

    def __init__(self) -> None:
        self.events: List[Dict] = []

    async def get_today_events(self) -> List[Dict]:
        """Fetch today's events.

        Returns:
            List of event dictionaries for today.
        """
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)

        events = [
            event
            for event in self.events
            if today_start
            <= datetime.fromisoformat(event.get("start", "1970-01-01T00:00:00"))
            < today_end
        ]
        return events if events else self._default_events()

    def _default_events(self) -> List[Dict]:
        """Return a default set of events when none are stored."""
        return [
            {
                "title": "Daily standup",
                "start": datetime.now().replace(hour=9, minute=30).isoformat(),
                "end": datetime.now().replace(hour=9, minute=45).isoformat(),
                "location": "Zoom",
            }
        ]

    async def add_event(
        self,
        title: str,
        start: datetime,
        end: Optional[datetime] = None,
        location: str = "",
    ) -> Dict:
        """Add a new event.

        Args:
            title: Event title.
            start: Event start time.
            end: Event end time (defaults to 1 hour after start).
            location: Event location.

        Returns:
            The created event dictionary.
        """
        event = {
            "title": title,
            "start": start.isoformat(),
            "end": (end or start + timedelta(hours=1)).isoformat(),
            "location": location,
            "created": datetime.now().isoformat(),
        }
        self.events.append(event)
        return event

    async def get_next_event(self) -> Optional[Dict]:
        """Get the next upcoming event.

        Returns:
            Next event dictionary or None.
        """
        now = datetime.now()
        future = [
            e
            for e in self.events
            if datetime.fromisoformat(e["start"]) > now
        ]
        if future:
            return min(future, key=lambda e: datetime.fromisoformat(e["start"]))
        return None
