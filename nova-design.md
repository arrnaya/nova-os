# NOVA OS — Claude Design Prompt
> Copy each section below and paste directly into claude.ai/design

---

## PROMPT 1 — Full Desktop Environment (Main Screen)

```
Design the desktop environment for NOVA OS — an AI-native operating system built on Ubuntu.
NOVA's defining idea is that the OS itself is intelligent: it sees your screen, hears your voice,
and acts on your behalf. The UI must communicate calm, high intelligence, and precision —
like a tool built by a small team of elite engineers for their own use.

VISUAL DIRECTION:
- Near-black background: #0D0D10 (not pure black — has a subtle warm-dark undertone)
- Primary accent: #7F77DD (soft violet-purple — this is the "AI presence" color)
- Secondary: #1D9E75 (teal — for successful actions, active states)
- Warning/pending: #EF9F27 (amber — for actions awaiting confirmation)
- Text primary: #E8E6DE (warm off-white — never pure white)
- Text secondary: #6B6960 (muted warm gray)
- Card surfaces: #14141A (slightly lighter than bg, no border radius > 12px)
- Borders: 1px solid rgba(127, 119, 221, 0.15) — barely-there purple tint

TYPOGRAPHY:
- Display: "Inter" or "Geist" — medium weight, tight tracking
- Mono: "JetBrains Mono" — for all AI responses and code
- No decorative typefaces. Intelligence is communicated through precision, not flourish.

LAYOUT — show a complete desktop with:

1. AMBIENT SIDEBAR (left, 320px wide, full height)
   - NOVA status indicator at top: a subtle animated pulse dot (violet) + "NOVA · listening"
   - Current context card: what NOVA currently sees on screen ("You have 3 unread emails from
     the design team. Meeting in 22 minutes.")
   - Recent actions feed: last 4-5 things NOVA did, each with a small colored dot
     (teal = done, amber = pending confirmation, violet = in progress)
   - Memory fragments: 2-3 cards showing relevant memories NOVA surfaced
     ("Last time you worked on this project: Tuesday, 3 files modified")
   - Proactive suggestion at bottom: one card with a gentle suggestion
     ("Your 2pm meeting notes aren't drafted yet — want me to start?")

2. MAIN WORKSPACE (center, fills remaining width)
   - Show a realistic workspace: a code editor (VS Code style) open with Python code visible
   - Floating NOVA overlay showing a response mid-conversation:
     a pill-shaped floating card near the top with the text:
     "Found 3 files matching 'Q3 report'. The most recent is Q3_Financial_2025.pdf, 
      modified yesterday. Want me to open it or email it to someone?"
   - Two action buttons below the text: "Open file" and "Email it" — minimal, ghost buttons

3. BOTTOM BAR (full width, 48px height)
   - Left: 4 workspace indicators (dots, active one is violet)
   - Center: NOVA command input — a subtle 400px wide pill input with placeholder
     "Ask NOVA anything..." and a small microphone icon on the right
   - Right: System stats (CPU%, GPU temp, time) in mono font, very minimal

4. TOP STATUS BAR (full width, 28px height, very subtle)
   - Active window title (left)
   - NOVA mode indicator: "Local · Llama 70B" (center, mono font, muted)
   - Clock + minimal system tray (right)

SIGNATURE ELEMENT:
The NOVA command input in the bottom bar should have a very subtle violet glow that
slowly pulses — the only animation on the screen. Everything else is static. 
This communicates that NOVA is always awake, waiting, alive — without being distracting.

Make the overall feel: "This is what a Linux desktop would look like if Anthropic 
designed it." Serious, calm, deeply capable. Not gaming. Not productivity-app cheerful.
```

---

## PROMPT 2 — Command Palette (Overlay)

```
Design the NOVA command palette — a floating overlay that appears when the user 
presses Super+Space or says "Hey Nova" on the NOVA OS AI-native operating system.

This is the most important UI element in the entire OS. It must feel like
talking to something genuinely intelligent, not filling out a search form.

VISUAL:
- Dark frosted glass panel: background rgba(13, 13, 16, 0.96), backdrop-blur
- Centered on screen, 680px wide, height adapts to content
- Border: 1px solid rgba(127, 119, 221, 0.25) — subtle violet
- Border radius: 20px
- Drop shadow: 0 32px 80px rgba(0, 0, 0, 0.6)

STATES TO SHOW — show all 4 states in a vertical layout for the design:

STATE 1 — LISTENING (just opened, empty)
- Large input field, 20px font, placeholder: "Ask NOVA anything..."
- Small animated violet pulse dot on the left of the input (breathing animation)
- Below input: 3 suggestion chips showing recent/contextual suggestions:
  "Draft reply to Sarah's email" | "Open Q3 report" | "Set focus mode for 2 hours"
- Chips are ghost pills with violet text, very subtle

STATE 2 — THINKING (user typed, NOVA processing)
- Input shows: "Send the Q3 report to the design team with a quick summary"
- Below input: animated dots (violet) with text "Analyzing context..." in mono font
- Show the model name in very small muted text: "Llama 3.3 70B · local"

STATE 3 — RESPONSE WITH ACTION (NOVA replied, action ready)
- Input shows the original query, slightly dimmed
- Below: NOVA's response in larger mono/sans text (17px, warm white):
  "Found Q3_Financial_2025.pdf (yesterday). I'll write a 3-sentence summary 
   and draft the email to the 5 people on the design team thread."
- Below response: 2 action cards side by side
  Left card: "Send email" — shows recipient count, subject line preview, amber "requires confirmation" dot
  Right card: "Preview first" — shows file thumbnail placeholder
- Very bottom: tiny text "Tab to confirm · Esc to cancel · ↑↓ to navigate"

STATE 4 — CONFIRMATION REQUIRED (dangerous action)
- Red-tinted border: rgba(226, 75, 74, 0.3)
- Warning icon (triangle) in coral/red
- Text: "This will permanently delete 847 files in /Downloads older than 30 days."
- Two buttons: "Cancel" (ghost) and "Yes, delete" (solid red) — with clear visual hierarchy
- Small checkbox: "Show me the file list first"

TYPOGRAPHY: Input is Inter 20px. Response text is JetBrains Mono 15px, line-height 1.6.
All labels and chips are Inter 13px.

The whole thing should feel like it belongs in a science fiction film that
a production designer actually researched. Not fantasy sci-fi — near-future realistic.
```

---

## PROMPT 3 — Ambient Sidebar Detail

```
Design the full NOVA Ambient Sidebar — a persistent 320px wide panel on the left side
of the NOVA OS AI-native desktop. This sidebar is NOVA's "face" — it shows what the AI
is currently thinking about, what it has noticed, and what it's ready to do.

VISUAL SYSTEM:
- Background: #0F0F14 (slightly lighter than desktop, creates depth)
- Top border-right: 1px solid rgba(127, 119, 221, 0.1)
- Internal cards: background #141419, border-radius 12px, 1px border rgba(255,255,255,0.05)
- All spacing: 16px gaps, 14px internal padding

SECTIONS (top to bottom, full height panel):

1. NOVA HEADER (top, 64px)
   - Large "N" logomark on the left — geometric, made of two overlapping shapes in violet
   - "NOVA" in medium weight, #E8E6DE
   - Status: small dot (animated pulse, violet) + "Listening · Local" in 12px mono, muted
   - Very subtle divider below

2. CURRENT CONTEXT CARD (120px tall)
   - Label: "WHAT NOVA SEES" in 10px uppercase, letter-spacing 0.15em, very muted
   - Content: "VS Code open · nova_core/intelligence/planner.py · LangGraph TaskPlanner class
     visible · 3 uncommitted changes in git"
   - Teal dot on left edge = active/updated
   - Timestamp: "Updated 8s ago" in tiny mono, muted

3. ACTIVE TASK (if any) — shows current multi-step task in progress
   - Label: "IN PROGRESS"
   - Task title: "Drafting email to design team"
   - 3-step progress bar:
     Step 1: "Found Q3 report" ✓ (teal)
     Step 2: "Writing summary..." (violet animated)  
     Step 3: "Composing email" (muted, pending)
   - Elapsed time: "14s"

4. RECENT ACTIONS FEED (scrollable, shows ~5 items)
   - Label: "RECENT ACTIONS"
   - Each item: colored left border + action description + time
     · [teal]   "Opened Q3_Financial_2025.pdf" · 2m ago
     · [violet] "Searched for design team emails" · 4m ago
     · [teal]   "Created summary paragraph" · 4m ago
     · [amber]  "Waiting: confirm email send" · 4m ago
     · [gray]   "Set system volume to 40%" · 12m ago

5. MEMORY FRAGMENTS (2 cards)
   - Label: "CONTEXT FROM MEMORY"
   - Card 1: "Design team review" — "Last meeting: Mon. Participants: Sarah, Raj, Mike.
     Action items: 3 pending, 1 from you."
   - Card 2: "Q3 Report" — "You've opened this 4 times this week. Last edit: Tuesday."
   - Cards have a subtle violet left border, feel like index cards

6. PROACTIVE SUGGESTION (bottom, always visible)
   - Background: rgba(127, 119, 221, 0.08) — subtle violet tint
   - Border: 1px solid rgba(127, 119, 221, 0.2)
   - NOVA logo small + "NOVA suggests"
   - Text: "Your 2pm meeting is in 28 minutes. Want me to prepare a briefing 
     on the attendees and open topics?"
   - Two tiny buttons: "Yes, prepare" (violet ghost) · "Not now" (text only)

Show the sidebar at full height (~900px canvas) with realistic content throughout.
The overall feeling should be: a thoughtful assistant that has been paying attention
all day, showing you the most relevant slice of what it knows.
```

---

## PROMPT 4 — Voice Interaction Overlay

```
Design the voice interaction overlay for NOVA OS — what appears on screen when the user
says "Hey Nova" and starts speaking. This should be the most atmospheric UI in the system.

CONTEXT: The user is at their desk. They say "Hey Nova, summarize the document I was
reading and send the key points to the team Slack." NOVA acknowledges, listens, thinks,
and responds — all visually represented in this overlay.

THE OVERLAY:
- Does NOT cover the full screen — appears as a floating element at bottom-center
- 520px wide, height adapts (~180px)
- Backdrop: very dark with subtle blur behind the element
- The rest of the screen is still visible (dimmed slightly)

SHOW 3 STATES side by side (for the design to showcase all states):

STATE A — WAKE WORD DETECTED + LISTENING
- Central element: an audio waveform visualizer
  Beautiful, organic waveform bars in violet (#7F77DD) that respond to voice amplitude
  Bars are rounded, varied heights, animate smoothly
  12-16 bars total, center bars taller
- Below waveform: "Listening..." in 14px mono, muted, with a blinking cursor
- Very subtle: "NOVA" small label top-center in 11px, extremely muted
- Feeling: Like speaking into something that is genuinely paying attention

STATE B — PROCESSING (after user finished speaking)
- The waveform collapses and transforms into an orbital animation:
  3 small dots orbiting a central violet point, like electrons
  Each dot leaves a very faint trail
- Text of what was heard (transcription): 
  "Summarize the document I was reading and send the key points to the team Slack"
  Appears below in 13px mono, appearing word by word (stagger animation)
- Below: "Thinking · Llama 70B · local" in 11px, muted, with a subtle loading indicator
- Feeling: NOVA has received the message and is now doing actual work

STATE C — RESPONSE READY (NOVA speaks back)
- Waveform returns but now it's NOVA's voice — same visualizer but COLOR SHIFTS:
  Instead of violet input bars → teal (#1D9E75) output bars
  This color shift makes it instantly clear NOVA is now talking
- NOVA's text response appears above the waveform (speech-to-text in reverse):
  "Found the document — the Figma design brief. Writing 5 key points now.
   I'll post to #design-team in Slack. Should I include the images too?"
  Text in 15px mono, warm white, appears word by word in sync with voice
- Two subtle action pills below: "Yes, include images" · "No, text only"
- Dismiss: very small "×" or just auto-dismisses when user responds

SIGNATURE DETAILS:
- The color transition from violet (input/listening) to teal (output/speaking) is the
  signature of the voice interface — it communicates directionality of conversation
- The waveform should look hand-crafted, not generic — individual bars with slightly
  different widths, rounded tops, a subtle glow effect on the tallest bars
- Background behind the overlay: the desktop dims to about 20% opacity
  revealing the workspace underneath — NOVA is always aware of what's behind it

Dimensions: 520x180px per state. Show all 3 states. Include annotations pointing 
to key design decisions (color meaning, animation intent, typography choice).
```

---

## PROMPT 5 — Onboarding / First Boot Experience

```
Design the first-boot onboarding experience for NOVA OS — the screen a user sees 
when they turn on a freshly installed NOVA OS for the first time.

NOVA's pitch: "Your computer finally knows who you are."
This onboarding must feel earned — like being welcomed into something serious and capable.

VISUAL:
- Full screen, #0D0D10 background
- Content centered, max 560px wide
- The NOVA logomark: an "N" constructed from two overlapping geometric shapes,
  one violet, one teal — where they overlap the color is a lighter mix
  Logo is 64px at top

SHOW THE FULL ONBOARDING FLOW as a single long scrollable canvas with 5 steps:

STEP 1 — WELCOME (screen 1/5)
- Logo (64px)
- Large heading: "NOVA" — 72px, very light weight, letter-spacing -0.02em
- Below: "Your AI-native operating system" — 20px, muted
- Tiny: "Built on Ubuntu 24.04 · Llama 3.3 70B · RTX 5080 detected ✓" — 12px mono, violet
- One button: "Let's begin" — full-width, 52px tall, violet fill, 14px Inter medium

STEP 2 — WHAT NOVA CAN DO (screen 2/5)
- Heading: "NOVA works differently"
- Show 4 capability cards in a 2x2 grid, each card 240px wide:
  Card 1: [violet icon] "Hears you" — "Say 'Hey Nova' anytime. No clicks needed."
  Card 2: [teal icon] "Sees your screen" — "Knows what you're looking at, in real time."
  Card 3: [amber icon] "Takes action" — "Opens apps, sends emails, writes code."
  Card 4: [purple icon] "Remembers" — "Builds a model of you over time."
- Cards: dark surface, 1px border, icon is large (32px), no illustrations
- "Next" button below

STEP 3 — MICROPHONE SETUP (screen 3/5)
- Heading: "Let NOVA hear you"
- Shows a microphone visualization: circular waveform, animated
- "Say 'Hello Nova' to test your microphone"
- Live waveform feedback showing mic input
- Below: detected mic device in mono: "Blue Yeti USB · 48kHz · detected ✓"
- Toggle: "Keep NOVA always listening (wake word only)"
- Privacy note: "All voice processing happens on your GPU. Nothing leaves this machine."
  — 12px, teal dot before it, feels like a fact not a legal disclaimer

STEP 4 — PRIVACY PREFERENCES (screen 4/5)  
- Heading: "You control what NOVA knows"
- Subtitle: "NOVA can access these to help you better. All processed locally by default."
- List of toggles (all ON by default):
  ✓ Screen content (real-time)
  ✓ Files and documents  
  ✓ Calendar and meetings
  ✓ Clipboard
  ○ Email (optional — requires setup)
  ○ Send context to Claude API cloud for complex tasks (OFF by default)
- Each toggle has a 2-line description below the label
- Cloud toggle has an amber warning style: "Data leaves this machine when enabled"
- Clean, unmanipulative toggle design — not dark patterns

STEP 5 — READY (screen 5/5)
- NOVA logo animates in (scale from 0.8 to 1.0)
- Large: "NOVA is ready."
- Below: shows 3 things it already detected from the system:
  "Ryzen 5000 · 16 cores detected"
  "RTX 5080 · Running Llama 3.3 70B"  
  "64 GB RAM · Context window: 32k tokens"
  All in mono, with teal check dots
- "What do you want to do first?" — 3 suggestion pills:
  "Set up my workspace" | "Just start talking" | "Show me what NOVA can do"
- Feels like: you just activated something genuinely powerful.

DESIGN FEEL:
This is the opposite of a friendly consumer onboarding with cartoon mascots.
It's precise, quiet, and confident. The product knows it's good.
Think: the setup flow you'd see at a serious research lab, not a consumer app.
Colors, spacing, and typography do all the heavy lifting.
No illustrations beyond the logo and the waveform.
```

---

## PROMPT 6 — Activity Feed + World Model View

```
Design the "NOVA Memory" screen — a full-page view that shows the user everything
NOVA knows about them and their work. Accessible via sidebar or "Hey Nova, show me
what you know" command.

This screen is about trust and transparency: NOVA shows its work.
The user can see, search, and delete anything NOVA has stored.

LAYOUT — two-column, full desktop width:

LEFT COLUMN (360px) — Navigation and search:
- "NOVA Memory" heading
- Search bar: "Search everything NOVA knows..."
- Filter tabs below: All · People · Projects · Files · Actions · Web
- Currently selected: "All"
- Results list (scrollable): 
  Each item shows:
  · Type icon (colored by category)
  · Title/summary (one line)
  · Date + source (tiny mono)
  · Relevance score: small dots ●●●○○
  Show 8-10 items with realistic content:
    [person icon, violet] "Sarah Chen — Design Lead" · Mentioned 23 times · 3 projects
    [project icon, teal] "Q3 Financial Report" · 4 opens this week · Last edit Tue
    [web icon, amber] "LangGraph documentation" · Read 2h ago · 3 pages
    [file icon, gray] "nova_core/planner.py" · Modified 14 times · Python
    ... etc

RIGHT COLUMN (fills rest) — Detail view (when item selected):

Show "Sarah Chen" selected:
- Header: Name in 22px, relationship type in muted: "Colleague · Design Lead"
- Context graph visualization: a minimal force-directed graph
  Sarah in center (violet circle)
  Connected to: 3 projects (teal), 5 files (gray), 2 meetings (amber)
  Lines show connection strength by thickness
  Hoverable but static for this design
- Timeline below graph:
  "Interactions with Sarah" — chronological list
  Each entry: date, type (email/meeting/mention), brief description
  Show 6 entries realistically
- At bottom: "Forget everything about Sarah" — destructive option, muted red,
  small text, not prominent (but present — user control matters)

ALSO SHOW — a "Recent Actions" panel that can be toggled:
- Table view: Timestamp | Action | Details | Reversible?
  Show 6 rows with realistic NOVA actions
  Reversible actions have a small "Undo" link on the right (appears on hover)
  Irreversible ones show a gray "—"

VISUAL NOTES:
- The graph visualization should be beautiful but minimal — not a full network diagram
  More like a constellation of soft circles connected by thin lines
- The overall feeling: this is a settings page that respects intelligence
- Same dark theme as rest of OS, same typography
- Data density is high but hierarchy is clear
```

---

## Tips for Using These Prompts

1. **Use prompts 1-2 first** — they establish the visual language that all other screens inherit
2. **Screenshot prompt 1 result** and include it as a reference image when running prompts 3-6 for visual consistency
3. **For each prompt**, if the output doesn't match the direction, follow up with:
   - "Make the background darker and more desaturated"
   - "The violet should be more muted — less saturated"
   - "Remove any rounded cards and make borders thinner"
   - "The typography should be heavier weight and tighter tracked"
4. **Export each screen** as a component and assemble in Figma for the full design system

---

*NOVA OS Design System — Arrnaya | arrnaya.com*