"""FastAPI service entrypoint for the NOVA execution layer."""

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from nova_exec.computer import ComputerController
from nova_exec.browser import BrowserAgent
from nova_exec.filesystem import FileOperations
from nova_exec.code import CodeExecutor
from nova_exec.comms import CommsStub


# ---------------------------------------------------------------------------
# Pydantic request/response models
# ---------------------------------------------------------------------------

class ClickRequest(BaseModel):
    x: int = Field(..., description="X coordinate on screen")
    y: int = Field(..., description="Y coordinate on screen")
    button: int = Field(1, description="Mouse button (1=left, 2=middle, 3=right)")


class TypeRequest(BaseModel):
    text: str = Field(..., description="Text to type")
    delay: int = Field(12, description="Keystroke delay in milliseconds")


class KeyComboRequest(BaseModel):
    combo: str = Field(..., description="Key combination string (e.g. 'ctrl+c')")


class FocusWindowRequest(BaseModel):
    window_name: str = Field(..., description="Window name or title substring")


class OpenAppRequest(BaseModel):
    app_name: str = Field(..., description="Application executable name")


class NavigateRequest(BaseModel):
    url: str = Field(..., description="URL to navigate to")


class SearchRequest(BaseModel):
    query: str = Field(..., description="Search query")


class FillFormRequest(BaseModel):
    selectors_values: dict[str, str] = Field(..., description="CSS selector → value mapping")
    submit_selector: str | None = Field(None, description="Optional submit button selector")


class ExtractTextRequest(BaseModel):
    url: str = Field(..., description="URL to extract text from")


class ReadFileRequest(BaseModel):
    path: str = Field(..., description="File path to read")
    max_bytes: int | None = Field(None, description="Maximum bytes to read")


class WriteFileRequest(BaseModel):
    path: str = Field(..., description="File path to write")
    content: str = Field(..., description="Content to write")
    append: bool = Field(False, description="Append instead of overwrite")


class ListDirRequest(BaseModel):
    path: str = Field(..., description="Directory path to list")


class SearchFilesRequest(BaseModel):
    pattern: str = Field(..., description="Glob pattern (e.g. '*.pdf')")
    root: str = Field("~", description="Root directory to search")
    max_depth: int = Field(5, description="Maximum recursion depth")


class PathRequest(BaseModel):
    path: str = Field(..., description="File or directory path")


class RunCodeRequest(BaseModel):
    code: str = Field(..., description="Python source code to execute")
    context: dict[str, Any] = Field(default_factory=dict, description="Variables to inject")


class RunShellRequest(BaseModel):
    command: str = Field(..., description="Shell command to execute")


class DraftEmailRequest(BaseModel):
    to: str = Field(..., description="Recipient email address")
    subject: str = Field(..., description="Email subject")
    body: str = Field(..., description="Email body")
    cc: str | None = Field(None, description="CC recipients")
    bcc: str | None = Field(None, description="BCC recipients")
    attachments: list[str] | None = Field(None, description="File paths to attach")


class SendEmailRequest(BaseModel):
    draft_id: str = Field(..., description="Draft ID to send")


class SendMessageRequest(BaseModel):
    platform: str = Field(..., description="Messaging platform name")
    recipient: str = Field(..., description="Recipient identifier")
    message: str = Field(..., description="Message text")


# ---------------------------------------------------------------------------
# Lifespan & shared state
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown of shared execution resources."""
    app.state.computer = ComputerController()
    app.state.browser = BrowserAgent()
    app.state.files = FileOperations()
    app.state.code = CodeExecutor()
    app.state.comms = CommsStub()

    yield

    # Shutdown
    try:
        await app.state.browser.close()
    except Exception:
        pass


app = FastAPI(
    title="NOVA Execution Service",
    description="Computer control, browser automation, file operations, and code execution",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health() -> dict[str, Any]:
    """Service health check."""
    return {"status": "ok", "service": "nova-exec", "version": "0.1.0"}


# ---------------------------------------------------------------------------
# Computer control endpoints
# ---------------------------------------------------------------------------

@app.post("/exec/computer/click")
async def computer_click(request: ClickRequest) -> dict[str, Any]:
    """Click at screen coordinates."""
    success = await app.state.computer.click(request.x, request.y, request.button)
    return {"success": success}


@app.post("/exec/computer/type")
async def computer_type(request: TypeRequest) -> dict[str, Any]:
    """Type text with realistic keystroke delay."""
    success = await app.state.computer.type_text(request.text, request.delay)
    return {"success": success}


@app.post("/exec/computer/key")
async def computer_key(request: KeyComboRequest) -> dict[str, Any]:
    """Press a key combination."""
    success = await app.state.computer.key_combo(request.combo)
    return {"success": success}


@app.post("/exec/computer/focus")
async def computer_focus(request: FocusWindowRequest) -> dict[str, Any]:
    """Focus a window by name."""
    success = await app.state.computer.focus_window(request.window_name)
    return {"success": success}


@app.post("/exec/computer/open")
async def computer_open(request: OpenAppRequest) -> dict[str, Any]:
    """Open an application."""
    success = await app.state.computer.open_application(request.app_name)
    return {"success": success}


@app.get("/exec/computer/mouse")
async def computer_mouse() -> dict[str, Any]:
    """Get current mouse cursor position."""
    pos = await app.state.computer.get_mouse_position()
    return {"success": True, **pos}


@app.get("/exec/computer/windows")
async def computer_windows() -> dict[str, Any]:
    """List all open windows."""
    windows = await app.state.computer.get_window_list()
    return {"success": True, "windows": windows}


# ---------------------------------------------------------------------------
# Browser automation endpoints
# ---------------------------------------------------------------------------

@app.post("/exec/browser/navigate")
async def browser_navigate(request: NavigateRequest) -> dict[str, Any]:
    """Navigate the browser to a URL and return page content."""
    try:
        content = await app.state.browser.navigate(request.url)
        return {"success": True, "content": content}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/exec/browser/search")
async def browser_search(request: SearchRequest) -> dict[str, Any]:
    """Search DuckDuckGo and return top results."""
    try:
        results = await app.state.browser.search(request.query)
        return {"success": True, "results": results}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/exec/browser/fill")
async def browser_fill(request: FillFormRequest) -> dict[str, Any]:
    """Fill form fields and optionally submit."""
    try:
        success = await app.state.browser.fill_form(
            request.selectors_values, request.submit_selector
        )
        return {"success": success}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/exec/browser/extract")
async def browser_extract(request: ExtractTextRequest) -> dict[str, Any]:
    """Extract main text content from a URL."""
    try:
        text = await app.state.browser.extract_text(request.url)
        return {"success": True, "text": text}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/exec/browser/screenshot")
async def browser_screenshot(request: PathRequest) -> dict[str, Any]:
    """Take a screenshot of the current page."""
    try:
        success = await app.state.browser.screenshot(request.path)
        return {"success": success, "path": request.path}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/exec/browser/click")
async def browser_click(request: PathRequest) -> dict[str, Any]:
    """Click an element on the current page by CSS selector."""
    try:
        success = await app.state.browser.click(request.path)
        return {"success": success}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/exec/browser/close")
async def browser_close() -> dict[str, Any]:
    """Close the browser and release resources."""
    try:
        await app.state.browser.close()
        return {"success": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# File system endpoints
# ---------------------------------------------------------------------------

@app.post("/exec/files/read")
async def files_read(request: ReadFileRequest) -> dict[str, Any]:
    """Read a file's contents."""
    return await app.state.files.read(request.path, request.max_bytes)


@app.post("/exec/files/write")
async def files_write(request: WriteFileRequest) -> dict[str, Any]:
    """Write or append text to a file."""
    return await app.state.files.write(request.path, request.content, request.append)


@app.post("/exec/files/list")
async def files_list(request: ListDirRequest) -> dict[str, Any]:
    """List contents of a directory."""
    return await app.state.files.list_dir(request.path)


@app.post("/exec/files/search")
async def files_search(request: SearchFilesRequest) -> dict[str, Any]:
    """Search for files by glob pattern."""
    return await app.state.files.search(request.pattern, request.root, request.max_depth)


@app.post("/exec/files/exists")
async def files_exists(request: PathRequest) -> dict[str, Any]:
    """Check if a path exists and what type it is."""
    return await app.state.files.exists(request.path)


@app.post("/exec/files/delete")
async def files_delete(request: PathRequest) -> dict[str, Any]:
    """Delete a file or empty directory."""
    return await app.state.files.delete(request.path)


# ---------------------------------------------------------------------------
# Code execution endpoints
# ---------------------------------------------------------------------------

@app.post("/exec/code/run")
async def code_run(request: RunCodeRequest) -> dict[str, Any]:
    """Execute Python code in a sandboxed environment."""
    return await app.state.code.execute_python(request.code, request.context)


@app.post("/exec/code/shell")
async def code_shell(request: RunShellRequest) -> dict[str, Any]:
    """Execute a shell command in a restricted sandbox."""
    return await app.state.code.execute_shell(request.command)


# ---------------------------------------------------------------------------
# Comms endpoints
# ---------------------------------------------------------------------------

@app.post("/exec/comms/email/draft")
async def comms_email_draft(request: DraftEmailRequest) -> dict[str, Any]:
    """Draft an email and return a preview."""
    return await app.state.comms.draft_email(
        to=request.to,
        subject=request.subject,
        body=request.body,
        cc=request.cc,
        bcc=request.bcc,
        attachments=request.attachments,
    )


@app.post("/exec/comms/email/send")
async def comms_email_send(request: SendEmailRequest) -> dict[str, Any]:
    """Send a previously drafted email."""
    return await app.state.comms.send_email(request.draft_id)


@app.get("/exec/comms/email/drafts")
async def comms_email_drafts() -> dict[str, Any]:
    """List all pending email drafts."""
    return await app.state.comms.list_drafts()


@app.post("/exec/comms/message")
async def comms_message(request: SendMessageRequest) -> dict[str, Any]:
    """Send a message via a messaging platform."""
    return await app.state.comms.send_message(
        platform=request.platform,
        recipient=request.recipient,
        message=request.message,
    )


@app.get("/exec/comms/contacts")
async def comms_contacts(query: str | None = None) -> dict[str, Any]:
    """Search contacts."""
    return await app.state.comms.get_contacts(query)


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    """Run the NOVA execution service with uvicorn."""
    uvicorn.run(
        "nova_exec.main:app",
        host="0.0.0.0",
        port=8768,
        log_level="info",
        reload=False,
    )


if __name__ == "__main__":
    main()
