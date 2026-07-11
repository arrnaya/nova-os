# NOVA OS Build Plan

## Vision
Build NOVA OS — an AI-native operating system where intent replaces applications. Built on Ubuntu 24.04 LTS with local AI (Llama 3.3 70B) + cloud fallback (Claude).

## Architecture
5 services + config + scripts:
- **nova-core**: FastAPI intelligence core (intent routing, task planning, memory, context)
- **nova-voice**: Voice pipeline (wake word, STT, TTS)
- **nova-screen**: Screen perception (capture + vision analysis)
- **nova-exec**: Execution service (computer control, browser, filesystem, code sandbox)
- **nova-shell**: GTK4 UI layer (command palette, ambient sidebar, activity feed)
- **config**: systemd services, hyprland config, nova.toml
- **scripts**: Installer scripts

## Design System (from nova-design.md)
- Background: #0D0D10
- Primary accent: #7F77DD (violet-purple)
- Secondary: #1D9E75 (teal)
- Warning: #EF9F27 (amber)
- Text primary: #E8E6DE
- Text secondary: #6B6960
- Card surfaces: #14141A
- Typography: Inter/Geist display, JetBrains Mono for AI/code

## Stage 1 — Infrastructure & Shared Contracts
- Create directory structure
- Write AGENT_SPEC.md with interfaces
- Initialize git repo
- Create shared config module

## Stage 2 — Parallel Implementation
Launch 8 agents simultaneously:
1. nova-core agent: Full intelligence core (main.py, config, routers, intelligence, memory, context, models)
2. nova-voice agent: Voice pipeline (wake_word, stt, tts, main)
3. nova-screen agent: Screen perception (capture, vision, main)
4. nova-exec agent: Execution service (computer, browser, filesystem, code, comms, main)
5. nova-shell agent: GTK4 UI (command_palette, ambient_sidebar, activity_feed, workspace_manager, main)
6. config agent: systemd units, hyprland.conf, nova.toml
7. scripts agent: install.sh, install-base.sh, install-nvidia.sh, install-ollama.sh, install-hyprland.sh, setup-nova.sh
8. root-files agent: README.md, Makefile, docs/

## Stage 3 — Integration
- Verify all services have compatible interfaces
- Ensure pyproject.toml files are correct
- Check cross-service imports
- Final validation
