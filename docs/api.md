# NOVA OS API Documentation

> Complete reference for the NOVA OS REST and WebSocket APIs.

---

## Table of Contents

1. [Base URL](#base-url)
2. [Authentication](#authentication)
3. [REST Endpoints](#rest-endpoints)
   - [POST /intent](#post-intent)
   - [GET /context](#get-context)
   - [GET /health](#get-health)
   - [GET /memory/search](#get-memorysearch)
   - [GET /memory/recent](#get-memoryrecent)
   - [POST /memory/forget](#post-memoryforget)
   - [GET /audit](#get-audit)
   - [POST /audit/{id}/undo](#post-auditidundo)
4. [WebSocket Endpoints](#websocket-endpoints)
   - [WS /ws/voice](#ws-wsvoice)
   - [WS /ws/shell](#ws-wsshell)
5. [Error Handling](#error-handling)
6. [Examples](#examples)

---

## Base URL

All REST endpoints are served by **nova-core** on port `8765`:

```
http://localhost:8765
```

WebSocket endpoints use the same base:

```
ws://localhost:8765
```

---

## Authentication

NOVA OS is designed to run locally on a single machine. There is no built-in authentication for the core API — it is intended to be accessible only from localhost. For production or multi-user deployments, place a reverse proxy with authentication in front of the service.

```bash
# Example: nginx reverse proxy with basic auth
location / {
    proxy_pass http://localhost:8765;
    auth_basic "NOVA OS";
    auth_basic_user_file /etc/nginx/.htpasswd;
}
```

---

## REST Endpoints

### POST /intent

Submit a natural language intent to NOVA. This is the primary entry point for all user commands.

**Request:**

```http
POST /intent HTTP/1.1
Content-Type: application/json

{
  "text": "Send the Q3 report to Sarah",
  "source": "voice",
  "context_override": {}
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `text` | string | Yes | The natural language intent |
| `source` | string | No | Origin: `voice`, `text`, or `shell`. Default: `text` |
| `context_override` | object | No | Override context fields for this request |

**Response:**

```json
{
  "response": "I found the Q3 report and drafted an email to Sarah Chen. Ready to send?",
  "voice_response": "Found the report. Ready to send to Sarah?",
  "actions": [
    {
      "type": "file_search",
      "description": "Found Q3_Report_2025.pdf in ~/Documents",
      "success": true
    },
    {
      "type": "email_draft",
      "description": "Drafted email to sarah@company.com",
      "success": true,
      "reversible": true
    }
  ],
  "needs_confirmation": true,
  "confirmation_message": "Send email to sarah@company.com with Q3_Report_2025.pdf attached?"
}
```

| Field | Type | Description |
|---|---|---|
| `response` | string | Full text response for display |
| `voice_response` | string | Condensed response for text-to-speech (1-3 sentences) |
| `actions` | array | List of actions taken or planned |
| `needs_confirmation` | boolean | True if the user must confirm before proceeding |
| `confirmation_message` | string | Human-readable description of what needs confirmation |

**Action Object:**

```json
{
  "type": "string",
  "description": "string",
  "success": true,
  "reversible": false,
  "error": "string"
}
```

| Action Type | Description |
|---|---|
| `file_search` | Searched for and located files |
| `file_read` | Read file contents |
| `file_write` | Wrote or modified a file |
| `email_draft` | Drafted an email |
| `email_send` | Sent an email |
| `browser_navigate` | Navigated to a URL |
| `browser_search` | Performed a web search |
| `app_open` | Opened an application |
| `app_focus` | Focused an application window |
| `code_execute` | Executed code in sandbox |
| `system_command` | Ran a system command |
| `memory_search` | Searched persistent memory |
| `memory_store` | Stored new information |

---

### GET /context

Retrieve the current OS context snapshot — what NOVA sees right now.

**Request:**

```http
GET /context HTTP/1.1
```

**Response:**

```json
{
  "screen": "VS Code is open showing nova_core/intelligence/planner.py. The user is editing the LangGraph TaskPlanner class.",
  "clipboard": "import asyncio\nfrom pathlib import Path",
  "active_window": "nova_core/intelligence/planner.py — VS Code",
  "recent_files": [
    {
      "path": "/home/nova/Documents/Q3_Report_2025.pdf",
      "name": "Q3_Report_2025.pdf",
      "last_accessed": "2025-07-10T14:32:00",
      "access_count": 4
    }
  ]
}
```

| Field | Type | Description |
|---|---|---|
| `screen` | string | LLaVA-generated description of current screen content |
| `clipboard` | string | Current clipboard content (truncated to 2000 chars) |
| `active_window` | string | Title of the focused window |
| `recent_files` | array | Last 10 files accessed by the user |

---

### GET /health

Health check endpoint for monitoring and load balancers.

**Request:**

```http
GET /health HTTP/1.1
```

**Response:**

```json
{
  "status": "ok",
  "models_loaded": true,
  "services": {
    "ollama": "connected",
    "vector_store": "ready",
    "world_model": "ready"
  },
  "timestamp": "2025-07-11T09:23:00Z"
}
```

| Field | Type | Description |
|---|---|---|
| `status` | string | `ok` or `degraded` |
| `models_loaded` | boolean | Whether local AI models are available |
| `services` | object | Status of dependent services |
| `timestamp` | string | ISO 8601 timestamp |

---

### GET /memory/search

Perform semantic search across NOVA's persistent memory (ChromaDB vector store).

**Request:**

```http
GET /memory/search?q=design team meeting&limit=5 HTTP/1.1
```

**Query Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `q` | string | — | Search query |
| `limit` | integer | 5 | Maximum number of results |
| `collection` | string | `interactions` | Collection to search: `interactions`, `documents`, `web_pages` |

**Response:**

```json
[
  {
    "document": "User: Find the design team meeting notes\nNOVA: Found notes from Monday's design review. Sarah presented the new wireframes. Action items: 3 pending.",
    "metadata": {
      "intent": "Find the design team meeting notes",
      "type": "interaction"
    },
    "distance": 0.23
  }
]
```

---

### GET /memory/recent

Get recent interactions from the world model.

**Request:**

```http
GET /memory/recent?limit=10 HTTP/1.1
```

**Query Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `limit` | integer | 10 | Maximum number of interactions |

**Response:**

```json
[
  {
    "id": 1,
    "timestamp": "2025-07-11T09:20:00",
    "intent": "Send the Q3 report to Sarah",
    "response": "I found the Q3 report...",
    "source": "voice",
    "success": 1
  }
]
```

---

### POST /memory/forget

Delete a specific memory entry. Use this for privacy — e.g., "Forget everything about Sarah".

**Request:**

```http
POST /memory/forget HTTP/1.1
Content-Type: application/json

{
  "id": 42
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | Yes | The memory entry ID to delete |

**Response:**

```json
{
  "success": true,
  "deleted": 1
}
```

---

### GET /audit

List recent actions from the audit log — the complete record of everything NOVA has done.

**Request:**

```http
GET /audit?limit=20 HTTP/1.1
```

**Query Parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `limit` | integer | 20 | Maximum number of entries |

**Response:**

```json
[
  {
    "id": 1,
    "timestamp": "2025-07-11T09:20:00",
    "intent": "Send the Q3 report to Sarah",
    "action_type": "email_draft",
    "action_details": "{\"to\": \"sarah@company.com\", \"subject\": \"Q3 Report\"}",
    "reversible": 1,
    "reversed": 0
  }
]
```

---

### POST /audit/{id}/undo

Undo a reversible action. Only actions marked with `reversible: true` can be undone.

**Request:**

```http
POST /audit/1/undo HTTP/1.1
```

**Response:**

```json
{
  "success": true,
  "message": "Email draft deleted from outbox"
}
```

---

## WebSocket Endpoints

### WS /ws/voice

Real-time bidirectional communication for the voice pipeline. Used by nova-voice to stream intents and receive spoken responses.

**Connection:**

```javascript
const ws = new WebSocket('ws://localhost:8765/ws/voice');
```

**Client → Server:**

```json
{
  "type": "voice_intent",
  "text": "What am I looking at?",
  "source": "voice"
}
```

| Message Type | Description |
|---|---|
| `voice_intent` | User spoke an intent; STT has transcribed it |
| `wake_word` | Wake word detected; request acknowledgment |
| `audio_stream` | Raw audio stream (future: streaming STT) |

**Server → Client:**

```json
{
  "speak": "You're looking at VS Code with the planner.py file open.",
  "actions": [
    {
      "type": "screen_analysis",
      "description": "Analyzed current screen content",
      "success": true
    }
  ],
  "display": "VS Code — nova_core/intelligence/planner.py"
}
```

| Field | Type | Description |
|---|---|---|
| `speak` | string | Text to be spoken by TTS engine |
| `actions` | array | Actions taken in response to the intent |
| `display` | string | Content to display in the UI |
| `needs_confirmation` | boolean | Whether user confirmation is required |
| `confirmation_message` | string | What to ask the user to confirm |

---

### WS /ws/shell

Real-time push notifications for the UI shell. Used by nova-shell to receive updates without polling.

**Connection:**

```javascript
const ws = new WebSocket('ws://localhost:8765/ws/shell');
```

**Server → Client:**

```json
{
  "type": "context_update",
  "data": {
    "screen": "Firefox open on GitHub",
    "active_window": "GitHub — Mozilla Firefox"
  }
}
```

| Message Type | Description |
|---|---|
| `context_update` | New screen context available |
| `action_complete` | An action has finished executing |
| `proactive_suggestion` | NOVA has a suggestion for the user |
| `confirmation_request` | User needs to confirm an action |
| `memory_alert` | New relevant memory surfaced |
| `status_change` | Service status changed (e.g., model switched) |

**Example: Proactive Suggestion**

```json
{
  "type": "proactive_suggestion",
  "data": {
    "text": "Your 2pm meeting is in 28 minutes. Want me to prepare a briefing?",
    "actions": [
      {"label": "Yes, prepare", "command": "prepare_meeting_brief"},
      {"label": "Not now", "command": "dismiss"}
    ]
  }
}
```

---

## Error Handling

All errors return a JSON object with consistent structure:

```json
{
  "error": true,
  "message": "Description of what went wrong",
  "code": "ERROR_CODE",
  "details": {}
}
```

| HTTP Status | Error Code | Description |
|---|---|---|
| 400 | `INVALID_REQUEST` | Malformed request or missing required fields |
| 404 | `NOT_FOUND` | Resource not found |
| 422 | `VALIDATION_ERROR` | Request validation failed (Pydantic) |
| 500 | `INTERNAL_ERROR` | Unexpected server error |
| 503 | `SERVICE_UNAVAILABLE` | Dependent service (e.g., Ollama) is down |
| 504 | `TIMEOUT` | Request timed out |

**Example Error Response:**

```json
{
  "error": true,
  "message": "Ollama is not responding. Check that the service is running.",
  "code": "SERVICE_UNAVAILABLE",
  "details": {
    "service": "ollama",
    "url": "http://localhost:11434"
  }
}
```

---

## Examples

### cURL Examples

```bash
# Check health
curl http://localhost:8765/health

# Submit a simple intent
curl -X POST http://localhost:8765/intent \
  -H "Content-Type: application/json" \
  -d '{"text": "What time is it?", "source": "test"}'

# Get current context
curl http://localhost:8765/context

# Search memory
curl "http://localhost:8765/memory/search?q=design+team&limit=3"

# Get recent audit entries
curl "http://localhost:8765/audit?limit=5"

# Undo an action
curl -X POST http://localhost:8765/audit/1/undo
```

### Python Example

```python
import httpx

async def ask_nova(text: str) -> dict:
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "http://localhost:8765/intent",
            json={"text": text, "source": "script"},
            timeout=30.0
        )
        response.raise_for_status()
        return response.json()

# Usage
result = await ask_nova("Find my Q3 report and summarize it")
print(result["response"])
```

### JavaScript Example

```javascript
async function askNova(text) {
  const response = await fetch('http://localhost:8765/intent', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, source: 'web' })
  });
  return await response.json();
}

askNova("What files did I edit yesterday?")
  .then(data => console.log(data.response));
```

---

*For configuration details, see [Configuration Guide](configuration.md). For contribution guidelines, see [Contributing](contributing.md).*
