"""NOVA OS Execution Service.

Provides computer control, browser automation, file operations,
code execution, and messaging primitives for the NOVA intelligence core.
"""

from .computer import ComputerController
from .browser import BrowserAgent
from .filesystem import FileOperations
from .code import CodeExecutor
from .comms import CommsStub

__all__ = [
    "ComputerController",
    "BrowserAgent",
    "FileOperations",
    "CodeExecutor",
    "CommsStub",
]

__version__ = "0.1.0"
