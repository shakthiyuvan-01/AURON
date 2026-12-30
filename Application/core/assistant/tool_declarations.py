"""core/assistant/tool_declarations.py — the tools the AI model may call.

``TOOL_DECLARATIONS`` is one shared list: features added while AURON runs are
appended to it, so import the list itself and never a copy. What a tool does
is in ``JarvisLive._execute_tool`` or, for ``_HANDLER_TOOLS``, in its own module.
"""
from __future__ import annotations

from pathlib import Path

from actions.app_control import TOOL as _APP_CONTROL_TOOL
from actions.auron_performance import TOOL as _AURON_PERFORMANCE_TOOL
from actions.auron_plugins import TOOL as _AURON_PLUGINS_TOOL
from actions.background_tasks import TOOL as _BACKGROUND_TASKS_TOOL
from actions.design_3d import TOOL as _DESIGN_3D_TOOL
from actions.folder_organizer import TOOL as _FOLDER_ORGANIZER_TOOL
from actions.food_nutrition import TOOL as _FOOD_NUTRITION_TOOL
from actions.globe_view import TOOL as _GLOBE_TOOL
from actions.knowledge_galaxy import TOOL as _KNOWLEDGE_GALAXY_TOOL
from actions.live_info import TOOL as _LIVE_INFO_TOOL
from actions.music_control import TOOL as _MUSIC_PLUGIN
from actions.nasa_wallpaper import TOOL as _NASA_WALLPAPER_TOOL
from actions.project_check import TOOL as _PROJECT_CHECK_TOOL
from actions.pronunciation import TOOL as _PRONUNCIATION_TOOL
from actions.quick_notes import TOOL as _QUICK_NOTES_TOOL
from actions.routines import TOOL as _ROUTINES_TOOL
from actions.screen_agent import TOOL as _SCREEN_AGENT_TOOL
from actions.video_player import TOOL as _VIDEO_PLAYER_TOOL
from core.action_loader import discover_actions
from core.feature_ingest import TOOL as _FEATURE_INGEST_TOOL
from core.iris_protocol import TOOL as _IRIS_PROTOCOL_TOOL
from core.learned_rules import TOOL as _LEARNED_RULES_TOOL
from core.neural_memory.tool import DECLARATION as _NEURAL_MEMORY_TOOL
from core.workspace_snapshots import TOOL as _WORKSPACE_SNAPSHOT_TOOL


TOOL_DECLARATIONS = [
    {
        "name": "project_review",
        "description": (
            "Opens a local project folder and reviews its readable source files. "
            "Use when the user asks to open, inspect, or review a coding project. "
            "Sensitive files and generated folders are skipped."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "project": {
                    "type": "STRING",
                    "description": "Project folder name or full local path"
                }
            },
            "required": ["project"]
        }
    },
    {
        "name": "code_project",
        "description": (
            "Implements coding tasks in an existing local project. For any request to add a feature, fix a bug, "
            "refactor, or change source code in a project, use this tool to make real file edits and open the "
            "project in VS Code. Ask for the project path if it is missing. Changes are backed up before writing. "
            "Do not claim tests or checks ran; this tool does not run them."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "project": {"type": "STRING", "description": "Full project path or unique folder name"},
                "task": {"type": "STRING", "description": "Feature, bug fix, refactor, or code change to implement"},
            },
            "required": ["project", "task"]
        }
    },
    {
        "name": "build_project",
        "description": (
            "Builds a new multi-file software project from a description, installs declared dependencies, "
            "opens it in VS Code, runs it, and attempts to fix startup errors. Use when the user asks to create "
            "a new app/project from scratch. For changes to an existing project, use code_project instead."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description": {"type": "STRING", "description": "What the new application or project should do"},
                "language": {"type": "STRING", "description": "Programming language (default Python)"},
                "project_name": {"type": "STRING", "description": "Optional project folder name"},
                "timeout": {"type": "INTEGER", "description": "Maximum seconds for each run attempt"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "open_app",
        "description": (
            "Opens any application on the computer. "
            "Use this whenever the user asks to open, launch, or start any app, "
            "website, or program. Always call this tool — never just say you opened it."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Exact name of the application (e.g. 'WhatsApp', 'Chrome', 'Spotify')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "web_search",
        "description": (
            "Searches the web. Use for ANY question about current facts, events, prices, "
            "or topics — always prefer this over guessing. "
            "Modes: 'search' (default), 'news' (latest headlines on a topic), "
            "'research' (deep comprehensive answer), 'price' (product cost lookup), "
            "'compare' (side-by-side comparison of items)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query":  {"type": "STRING", "description": "Search query or topic"},
                "mode":   {"type": "STRING", "description": "search | news | research | price | compare"},
                "items":  {"type": "ARRAY",  "items": {"type": "STRING"}, "description": "Items to compare (compare mode)"},
                "aspect": {"type": "STRING", "description": "Comparison aspect: price | specs | reviews | features"},
            },
            "required": ["query"]
        }
    },
    {
        "name": "system_status",
        "description": (
            "Returns real-time system metrics: CPU usage, RAM, GPU load, CPU temperature, "
            "uptime, and process count. Use when the user asks about computer performance, "
            "temperature, memory, or resource usage."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "weather_report",
        "description": "Current weather and forecast (up to 7 days) for a city, with temperatures and rain chance.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {"type": "STRING", "description": "City name"},
                "time": {"type": "STRING", "description": "today, tomorrow, a weekday, or YYYY-MM-DD (optional)"}
            },
            "required": ["city"]
        }
    },
    {
        "name": "send_message",
        "description": "Sends a text message via WhatsApp, Telegram, or other messaging platform.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "receiver":     {"type": "STRING", "description": "Recipient contact name"},
                "message_text": {"type": "STRING", "description": "The message to send"},
                "platform":     {"type": "STRING", "description": "Platform: WhatsApp, Telegram, etc."}
            },
            "required": ["receiver", "message_text", "platform"]
        }
    },
    {
        "name": "reminder",
        "description": "Sets a timed reminder using Task Scheduler.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date":    {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
                "time":    {"type": "STRING", "description": "Time in HH:MM format (24h)"},
                "message": {"type": "STRING", "description": "Reminder message text"}
            },
            "required": ["date", "time", "message"]
        }
    },
    {
        "name": "youtube_video",
        "description": (
            "Controls YouTube. Use for: playing videos, summarizing a video's content, "
            "getting video info, or showing trending videos."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "play | search | summarize | get_info | trending (default: play)"},
                "query":  {"type": "STRING", "description": "Search query for play action"},
                "save":   {"type": "BOOLEAN", "description": "Save summary to Notepad (summarize only)"},
                "region": {"type": "STRING", "description": "Country code for trending e.g. TR, US"},
                "url":    {"type": "STRING", "description": "Video URL for get_info action"},
            },
            "required": []
        }
    },
    {
        "name": "youtube_account",
        "description": (
            "Manages the USER'S OWN YouTube channel (not playback; use youtube_video to play or search). "
            "Use for: channel stats/subscribers/views, listing their latest uploads, reading the latest "
            "comments on their videos, replying to a comment, uploading a video, or connecting the account. "
            "Read comments before replying; the comment is referred to by its number from that list. "
            "upload and reply show a confirmation on screen; tell the user to confirm it there."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "stats | videos | comments | reply | upload | connect"},
                "count":       {"type": "INTEGER", "description": "How many videos/comments to read (default 5)"},
                "comment":     {"type": "STRING", "description": "reply: comment number from the last list read, or a comment id"},
                "text":        {"type": "STRING", "description": "reply: the reply text"},
                "path":        {"type": "STRING", "description": "upload: full path of the video file. Empty = newest video in Videos/Desktop/Downloads"},
                "title":       {"type": "STRING", "description": "upload: video title"},
                "description": {"type": "STRING", "description": "upload: video description"},
                "privacy":     {"type": "STRING", "description": "upload: private | unlisted | public (default private)"},
                "tags":        {"type": "STRING", "description": "upload: comma-separated tags"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "instagram_account",
        "description": (
            "Manages the USER'S OWN Instagram Business/Creator account. "
            "Use for: follower count and insights, latest posts, reading comments on their posts, "
            "replying to a comment, reading their latest DMs, and posting a photo or reel. "
            "Read comments before replying; the comment is referred to by its number from that list. "
            "Photos must be a public https image link; reels can be a local video file. "
            "post and reply show a confirmation on screen; tell the user to confirm it there."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":  {"type": "STRING", "description": "profile | posts | comments | dms | reply | post"},
                "count":   {"type": "INTEGER", "description": "How many items to read (default 5)"},
                "comment": {"type": "STRING", "description": "reply: comment number from the last list read, or a comment id"},
                "text":    {"type": "STRING", "description": "reply: the reply text"},
                "path":    {"type": "STRING", "description": "post: public https image/video URL, or a local video file path for a reel"},
                "kind":    {"type": "STRING", "description": "post: photo | reel (guessed from the file if empty)"},
                "caption": {"type": "STRING", "description": "post: caption text"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "generate_images",
        "description": (
            "Generates AI images from a text description using Stable Diffusion. "
            "Use this when the user asks to generate, create, draw, or make an image, "
            "picture, or artwork of something. "
            "Requires a HuggingFace API key configured in api_keys.json."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "prompt": {"type": "STRING", "description": "Description of the image to generate"},
            },
            "required": ["prompt"]
        }
    },
    {
        "name": "write_content",
        "description": (
            "Writes any type of content (letters, applications, essays, code, poems, "
            "songs, notes, reports, emails) to a .txt file and opens it in Notepad. "
            "Use this when the user asks to write, compose, draft, or create any "
            "written content."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "topic": {"type": "STRING", "description": "Description of what to write (e.g. 'an application for sick leave', 'a poem about nature', 'a Python function to sort numbers')"},
            },
            "required": ["topic"]
        }
    },
    {
        "name": "collect_rss",
        "description": (
            "Parses an RSS/Atom feed and stores articles. "
            "Use this when the user provides an RSS feed URL to collect articles from."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "url": {"type": "STRING", "description": "RSS/Atom feed URL"},
                "tags": {"type": "STRING", "description": "Optional comma-separated topic tags"},
            },
            "required": ["url"]
        }
    },
    {
        "name": "scrape_web",
        "description": (
            "Scrapes a URL for readable content or searches the web. "
            "Use this when the user asks to scrape a website, extract content from a URL, "
            "or search the web for something."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "'scrape' to extract a URL, 'search' for web search"},
                "url": {"type": "STRING", "description": "URL to scrape (for scrape action)"},
                "query": {"type": "STRING", "description": "Search query (for search action)"},
                "save": {"type": "BOOLEAN", "description": "Save scraped content to the article database"},
            },
            "required": []
        }
    },
    {
        "name": "draft_content",
        "description": (
            "Drafts social media captions for Instagram, LinkedIn, or X/Twitter. "
            "Use this when the user asks to write a social media post, caption, "
            "or refine an existing draft."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "'draft' to create new, 'refine' to revise existing"},
                "topic": {"type": "STRING", "description": "Topic for the post"},
                "platform": {"type": "STRING", "description": "Platform: instagram, linkedin, twitter, or general"},
                "instruction": {"type": "STRING", "description": "Refinement instruction (for refine action)"},
                "draft_id": {"type": "NUMBER", "description": "Draft ID to refine"},
            },
            "required": []
        }
    },
    {
        "name": "read_gmail",
        "description": (
            "Reads the user's Gmail inbox. "
            "Use this when the user asks to check their email, read mail, "
            "see the inbox, or asks about new emails. "
            "Requires Google OAuth configuration."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "'list' to read emails, 'status' to check connection"},
                "count": {"type": "NUMBER", "description": "How many recent emails to read (default 5)"},
            },
            "required": []
        }
    },
    {
        "name": "track_expenses",
        "description": (
            "Tracks financial transactions: sync from Gmail or view summary. "
            "Use this when the user asks about expenses, income, spending, "
            "or wants to scan email for transactions."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "'summary' for financial overview, 'list' for recent, 'sync' to scan email"},
                "days": {"type": "NUMBER", "description": "Number of days to look back (default 30)"},
            },
            "required": []
        }
    },
    {
        "name": "task_manager",
        "description": (
            "Manages to-do tasks. Use this when the user asks to add a task, "
            "list tasks, mark a task done, update, or delete a task. "
            "Supports due dates and priority levels."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "'list' (default), 'add', 'done', 'update', or 'delete'"},
                "title": {"type": "STRING", "description": "Task title (required for add/done)"},
                "notes": {"type": "STRING", "description": "Optional notes"},
                "due_date": {"type": "STRING", "description": "Due date YYYY-MM-DD"},
                "priority": {"type": "NUMBER", "description": "0=normal, 1=important, 2=urgent"},
                "task_id": {"type": "NUMBER", "description": "Task ID for done/update/delete"},
                "status": {"type": "STRING", "description": "Filter by status: open, done"},
            },
            "required": []
        }
    },
    {
        "name": "screen_process",
        "description": (
            "Captures and analyzes the screen or webcam image. "
            "MUST be called when user asks what is on screen, what you see, "
            "analyze my screen, look at camera, etc. "
            "You have NO visual ability without this tool. "
            "After calling this tool, stay SILENT — the vision module speaks directly."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "slack_send",
        "description": (
            "Sends a message to Yuvan's Slack via webhook. "
            "Use when Yuvan asks to send/post something to Slack or notify Slack."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "message": {"type": "STRING", "description": "The message text to post to Slack"}
            },
            "required": ["message"]
        }
    },
    {
        "name": "scheduler",
        "description": (
            "Schedules recurring or one-time automations that AURON runs by itself at a set time. "
            "Use when Yuvan says 'every morning', 'every day at', 'each Monday', 'remind me at', "
            "or wants to see/cancel scheduled tasks. "
            "actions: add (prompt + time HH:MM + repeat daily/weekly/once [+ day]), list, cancel (id)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "add | list | cancel"},
                "prompt": {"type": "STRING", "description": "What AURON should do when it fires (for add)"},
                "time":   {"type": "STRING", "description": "Time of day HH:MM (24h) for add"},
                "repeat": {"type": "STRING", "description": "daily | weekly | once (default daily)"},
                "day":    {"type": "STRING", "description": "Weekday for weekly (e.g. Monday)"},
                "id":     {"type": "STRING", "description": "Schedule id to cancel"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "telegram_send",
        "description": (
            "Sends a message to Yuvan's Telegram. "
            "Use when Yuvan asks to send/post something to Telegram or notify Telegram."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "message": {"type": "STRING", "description": "The message text to send to Telegram"}
            },
            "required": ["message"]
        }
    },
    {
        "name": "discord_send",
        "description": (
            "Sends a message to Yuvan's Discord via webhook. "
            "Use when Yuvan asks to send/post something to Discord or notify Discord."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "message": {"type": "STRING", "description": "The message text to post to Discord"}
            },
            "required": ["message"]
        }
    },
    {
        "name": "run_command",
        "description": (
            "Runs a shell command on Yuvan's computer and returns its output. "
            "On Windows choose shell='cmd' for Command Prompt syntax or shell='powershell' "
            "for PowerShell syntax (default). Use working_directory to run in a project folder. "
            "Use for terminal commands, scripts, project commands, or system queries. "
            "Every command waits for Yuvan to press CONFIRM on screen; call this once and "
            "never say the command has run until then."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "command": {"type": "STRING",  "description": "The command line to execute"},
                "shell": {"type": "STRING", "description": "cmd | powershell (default: powershell)"},
                "working_directory": {"type": "STRING", "description": "Optional folder to run the command from"}
            },
            "required": ["command"]
        }
    },
    {
        "name": "clipboard",
        "description": (
            "Manages Yuvan's clipboard history. Use when Yuvan asks what they copied, "
            "to see clipboard history, or to copy a past item back. "
            "actions: history (list), recall (copy item #index back), save, clear."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING",  "description": "history | recall | save | clear"},
                "index":  {"type": "INTEGER", "description": "Which history item to recall (1 = most recent)"},
                "count":  {"type": "INTEGER", "description": "How many history items to list"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "create_presentation",
        "description": (
            "Creates a PowerPoint (.pptx) presentation on a topic and saves it to the Desktop. "
            "Call this when Yuvan asks to make a presentation, slides, deck, or PowerPoint about something."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "topic":  {"type": "STRING",  "description": "What the presentation should be about"},
                "slides": {"type": "INTEGER", "description": "Number of slides (default 6, max 15)"}
            },
            "required": ["topic"]
        }
    },
    {
        "name": "analyze_folder",
        "description": (
            "Analyzes a folder or file at a given path and explains what's there. "
            "Call this when Yuvan gives a folder/file path and asks what's in it, "
            "to analyze a folder, or what a file is. Returns each item's type, size, "
            "and a short description, plus a summary."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "The folder or file path (or shortcut: desktop, downloads, documents, home)"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "read_emails",
        "description": (
            "Reads recent Gmail message metadata (sender and subject) using the Gmail account "
            "connected through Composio. Use this whenever Yuvan asks to check or read Gmail. "
            "Do not request google_client_id, google_client_secret, api_keys.json, IMAP, or an app password; "
            "this tool uses Composio's existing connection and does not fetch message bodies."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "count": {"type": "NUMBER", "description": "How many recent emails to read (default 5, max 15)"}
            },
            "required": []
        }
    },
    {
        "name": "computer_settings",
        "description": (
            "Controls the computer: volume, mute/unmute, media playback for whatever is playing "
            "(play/pause, next/previous track, stop), brightness, window management, keyboard shortcuts, "
            "typing text on screen, closing apps, fullscreen, dark mode, WiFi, restart, shutdown, "
            "scrolling, tab management, zoom, screenshots, lock screen, refresh/reload page. "
            "Use for ANY single computer control command."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": (
                    "The action to perform, e.g. volume_up | volume_down | volume_set | mute | unmute | "
                    "toggle_mute | play_pause | next_track | previous_track | stop_media | "
                    "brightness_up | brightness_down | full_screen | lock_screen | screenshot")},
                "description": {"type": "STRING", "description": "Natural language description of what to do"},
                "value":       {"type": "STRING", "description": (
                    "Optional value: volume level 0-100 for volume_set, how many points for "
                    "volume_up/volume_down, text to type, etc.")}
            },
            "required": []
        }
    },
    {
        "name": "browser_control",
        "description": (
            "Controls any web browser. Use for: opening websites, searching the web, "
            "clicking elements, filling forms, scrolling, screenshots, navigation, any web-based task. "
            "Always pass the 'browser' parameter when the user specifies a browser (e.g. 'open in Edge', "
            "'use Firefox', 'open Chrome'). Multiple browsers can run simultaneously."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "go_to | search | click | type | scroll | fill_form | smart_click | smart_type | get_text | get_url | press | new_tab | close_tab | screenshot | back | forward | reload | switch | list_browsers | close | close_all"},
                "browser":     {"type": "STRING", "description": "Target browser: chrome | edge | firefox | opera | operagx | brave | vivaldi | safari. Omit to use the currently active browser."},
                "url":         {"type": "STRING", "description": "URL for go_to / new_tab action"},
                "query":       {"type": "STRING", "description": "Search query for search action"},
                "engine":      {"type": "STRING", "description": "Search engine: google | bing | duckduckgo | youtube (default: google)"},
                "selector":    {"type": "STRING", "description": "CSS selector for click/type"},
                "text":        {"type": "STRING", "description": "Text to click or type"},
                "description": {"type": "STRING", "description": "Element description for smart_click/smart_type"},
                "direction":   {"type": "STRING", "description": "up | down for scroll"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount in pixels (default: 500)"},
                "key":         {"type": "STRING", "description": "Key name for press action (e.g. Enter, Escape, F5)"},
                "path":        {"type": "STRING", "description": "Save path for screenshot"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
                "submit":      {"type": "BOOLEAN", "description": "Press Enter after typing"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "file_controller",
        "description": "Manages files and folders: list, create, delete, move, copy, rename, read, write, find, disk usage.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "list | create_file | create_folder | delete | move | copy | rename | read | write | find | largest | disk_usage | organize_desktop | info"},
                "path":        {"type": "STRING", "description": "File/folder path or shortcut: desktop, downloads, documents, home"},
                "destination": {"type": "STRING", "description": "Destination path for move/copy"},
                "new_name":    {"type": "STRING", "description": "New name for rename"},
                "content":     {"type": "STRING", "description": "Content for create_file/write"},
                "name":        {"type": "STRING", "description": "File name to search for"},
                "extension":   {"type": "STRING", "description": "File extension to search (e.g. .pdf)"},
                "count":       {"type": "INTEGER", "description": "Number of results for largest"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "desktop_control",
        "description": "Controls the desktop: wallpaper, organize, clean, list, stats.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "wallpaper | wallpaper_url | organize | clean | list | stats | task"},
                "path":   {"type": "STRING", "description": "Image path for wallpaper"},
                "url":    {"type": "STRING", "description": "Image URL for wallpaper_url"},
                "mode":   {"type": "STRING", "description": "by_type or by_date for organize"},
                "task":   {"type": "STRING", "description": "Natural language desktop task"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "computer_control",
        "description": "Direct computer control: type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | drag | copy | paste | screenshot | wait | clear_field | focus_window | screen_find | screen_click | random_data | user_data"},
                "text":        {"type": "STRING", "description": "Text to type or paste"},
                "x":           {"type": "INTEGER", "description": "X coordinate"},
                "y":           {"type": "INTEGER", "description": "Y coordinate"},
                "x1":          {"type": "INTEGER", "description": "Drag start X"},
                "y1":          {"type": "INTEGER", "description": "Drag start Y"},
                "x2":          {"type": "INTEGER", "description": "Drag end X"},
                "y2":          {"type": "INTEGER", "description": "Drag end Y"},
                "keys":        {"type": "STRING", "description": "Key combination e.g. 'ctrl+c'"},
                "key":         {"type": "STRING", "description": "Single key e.g. 'enter'"},
                "direction":   {"type": "STRING", "description": "up | down | left | right"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount (default: 3)"},
                "seconds":     {"type": "NUMBER",  "description": "Seconds to wait"},
                "title":       {"type": "STRING",  "description": "Window title for focus_window"},
                "description": {"type": "STRING",  "description": "Element description for screen_find/screen_click"},
                "type":        {"type": "STRING",  "description": "Data type for random_data"},
                "field":       {"type": "STRING",  "description": "Field for user_data: name|email|city"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
                "path":        {"type": "STRING",  "description": "Save path for screenshot"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "game_updater",
        "description": (
            "THE ONLY tool for ANY Steam or Epic Games request. "
            "Use for: installing, downloading, updating games, listing installed games, "
            "checking download status, scheduling updates. "
            "ALWAYS call directly for any Steam/Epic/game request. "
            "NEVER use browser_control or web_search for Steam/Epic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":    {"type": "STRING",  "description": "update | install | list | download_status | schedule | cancel_schedule | schedule_status (default: update)"},
                "platform":  {"type": "STRING",  "description": "steam | epic | both (default: both)"},
                "game_name": {"type": "STRING",  "description": "Game name (partial match supported)"},
                "app_id":    {"type": "STRING",  "description": "Steam AppID for install (optional)"},
                "hour":      {"type": "INTEGER", "description": "Hour for scheduled update 0-23 (default: 3)"},
                "minute":    {"type": "INTEGER", "description": "Minute for scheduled update 0-59 (default: 0)"},
                "shutdown_when_done": {"type": "BOOLEAN", "description": "Shut down PC when download finishes"},
            },
            "required": []
        }
    },
    {
        "name": "flight_finder",
        "description": "Searches Google Flights and speaks the best options.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "origin":      {"type": "STRING",  "description": "Departure city or airport code"},
                "destination": {"type": "STRING",  "description": "Arrival city or airport code"},
                "date":        {"type": "STRING",  "description": "Departure date (any format)"},
                "return_date": {"type": "STRING",  "description": "Return date for round trips"},
                "passengers":  {"type": "INTEGER", "description": "Number of passengers (default: 1)"},
                "cabin":       {"type": "STRING",  "description": "economy | premium | business | first"},
                "save":        {"type": "BOOLEAN", "description": "Save results to Notepad"},
            },
            "required": ["origin", "destination", "date"]
        }
    },
    {
        "name": "shutdown_assistant",
        "description": (
            "Shuts down the assistant completely. "
            "Call this when the user expresses intent to end the conversation, "
            "close the assistant, say goodbye, or stop AURON. "
            "The user can say this in ANY language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
    "name": "file_processor",
    "description": (
        "Processes any file that the user has uploaded or dropped onto the interface. "
        "Use this when the user refers to an uploaded file and wants an action on it. "
        "Supports: images (describe/ocr/resize/compress/convert), "
        "PDFs (summarize/extract_text/to_word), "
        "Word docs & text files (summarize/fix/reformat/translate), "
        "CSV/Excel (analyze/stats/filter/sort/convert), "
        "JSON/XML (validate/format/analyze), "
        "code files (explain/review/fix/optimize/run/document/test), "
        "audio (transcribe/trim/convert/info), "
        "video (trim/extract_audio/extract_frame/compress/transcribe/info), "
        "archives (list/extract), "
        "presentations (summarize/extract_text). "
        "ALWAYS call this tool when a file has been uploaded and the user gives a command about it. "
        "If the user's command is ambiguous, pick the most logical action for that file type."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {
                "type": "STRING",
                "description": "Full path to the uploaded file. Leave empty to use the currently uploaded file."
            },
            "action": {
                "type": "STRING",
                "description": (
                    "What to do with the file. Examples by type:\n"
                    "image: describe | ocr | resize | compress | convert | info\n"
                    "pdf: summarize | extract_text | to_word | info\n"
                    "docx/txt: summarize | fix | reformat | translate_hint | word_count | to_bullet\n"
                    "csv/excel: analyze | stats | filter | sort | convert | info\n"
                    "json: validate | format | analyze | to_csv\n"
                    "code: explain | review | fix | optimize | run | document | test\n"
                    "audio: transcribe | trim | convert | info\n"
                    "video: trim | extract_audio | extract_frame | compress | transcribe | info | convert\n"
                    "archive: list | extract\n"
                    "pptx: summarize | extract_text | analyze"
                )
            },
            "instruction": {
                "type": "STRING",
                "description": "Free-form instruction if action doesn't cover it. E.g. 'translate this to Turkish', 'find all email addresses'"
            },
            "format": {
                "type": "STRING",
                "description": "Target format for conversion. E.g. 'mp3', 'pdf', 'csv', 'png'"
            },
            "width":     {"type": "INTEGER", "description": "Target width for image resize"},
            "height":    {"type": "INTEGER", "description": "Target height for image resize"},
            "scale":     {"type": "NUMBER",  "description": "Scale factor for image resize (e.g. 0.5)"},
            "quality":   {"type": "INTEGER", "description": "Quality 1-100 for image/video compress"},
            "start":     {"type": "STRING",  "description": "Start time for trim: seconds or HH:MM:SS"},
            "end":       {"type": "STRING",  "description": "End time for trim: seconds or HH:MM:SS"},
            "timestamp": {"type": "STRING",  "description": "Timestamp for video frame extraction HH:MM:SS"},
            "column":    {"type": "STRING",  "description": "Column name for CSV filter/sort"},
            "value":     {"type": "STRING",  "description": "Filter value for CSV filter"},
            "condition": {"type": "STRING",  "description": "Filter condition: equals|contains|gt|lt"},
            "ascending": {"type": "BOOLEAN", "description": "Sort order for CSV sort (default: true)"},
            "save":      {"type": "BOOLEAN", "description": "Save result to file (default: true)"},
            "destination": {"type": "STRING", "description": "Output folder for archive extract"},
        },
        "required": []
    }
},
    {
        "name": "save_memory",
        "description": (
            "DEPRECATED. Use the 'memory' tool instead. "
            "Save an important personal fact to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity | preferences | projects | relationships | wishes | notes"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name)"},
                "value": {"type": "STRING", "description": "Concise value in English"},
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "memory",
        "description": (
            "Save durable facts to persistent memory (MEMORY.md / USER.md) that survive "
            "across sessions. Use 'operations' for batch changes (preferred) or "
            "action/content/old_text for single ops.\n\n"
            "TARGETS: 'user' = who the user is (name, role, preferences). "
            "'memory' = your notes (environment, conventions, lessons).\n\n"
            "HOW: make ALL changes in ONE call via an 'operations' array. "
            "The batch applies atomically so you can remove old entries AND add new ones "
            "in a single call even near the char limit.\n\n"
            "WHEN: save proactively on preferences, corrections, personal details, "
            "environment facts, and workflow conventions. "
            "SKIP trivial info, task progress, temp state."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "add | replace | remove (omit when using 'operations')"
                },
                "target": {
                    "type": "STRING",
                    "description": "'memory' for notes, 'user' for user profile"
                },
                "content": {
                    "type": "STRING",
                    "description": "Entry content for add/replace"
                },
                "old_text": {
                    "type": "STRING",
                    "description": "Substring identifying entry for replace/remove"
                },
                "operations": {
                    "type": "ARRAY",
                    "description": "Batch of ops applied atomically. Each: {action, content?, old_text?}",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "action": {"type": "STRING", "description": "add | replace | remove"},
                            "content": {"type": "STRING", "description": "Entry content for add/replace"},
                            "old_text": {"type": "STRING", "description": "Substring for replace/remove"},
                        },
                    },
                },
            },
            "required": ["target"]
        }
    },
    {
        "name": "session_search",
        "description": (
            "Search across ALL past conversations. Use when the user asks "
            "about something discussed in a previous chat. "
            "Call this silently; use results naturally."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "What to look for in past conversations"},
                "limit": {"type": "INTEGER", "description": "Max results (default 10)"},
            },
            "required": ["query"]
        }
    },
    {
        "name": "trigger_heartbeat",
        "description": (
            "Trigger an immediate self-maintenance pass. Reads recent conversation "
            "history and updates long-term memory (MEMORY.md) with any durable facts. "
            "Silent — announces nothing unless new facts were stored."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "trigger_eval",
        "description": (
            "Run the quality evaluation harness immediately. Tests AURON against 8 "
            "golden prompts and reports the overall score. Use when Yuvan asks "
            "'how well are you performing' or 'run a self-check'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "run_self_optimize",
        "description": (
            "Run one self-optimization cycle: measure current quality on golden "
            "prompts, propose a system prompt improvement, test it, and keep it "
            "only if scores improve. Use when Yuvan asks you to improve yourself."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "provider_status",
        "description": (
            "Shows the current status of all AI providers in the multi-provider "
            "chain: which are available, which are in cooldown, and which was "
            "last used. Use when Yuvan asks about provider or AI status."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "audio_list_devices",
        "description": (
            "Explain that AURON uses the Windows default microphone and speaker. "
            "Do not enumerate device names."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "audio_set_device",
        "description": (
            "AURON always follows the Windows default microphone and speaker. "
            "Tell the user to change Windows defaults if they ask to switch audio."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "type": {
                    "type": "STRING",
                    "description": "'output' for speaker, 'input' for microphone (informational only)"
                },
                "device_name": {
                    "type": "STRING",
                    "description": "Not used; AURON follows Windows audio defaults"
                },
            },
            "required": ["type", "device_name"]
        }
    },
    {
        "name": "set_voice",
        "description": (
            "Switch AURON's spoken replies between Gemini TTS (default) and ElevenLabs. "
            "Gemini TTS uses the configured Gemini API key. ElevenLabs requires its own key."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "mode": {
                    "type": "STRING",
                    "description": "'gemini' for Gemini voice | 'elevenlabs' for ElevenLabs voice"
                },
            },
            "required": ["mode"]
        }
    },
    # ── AURON Feature Integrations ─────────────────────────────────────
    {
        "name": "smart_home",
        "description": (
            "Controls smart home devices connected via SmartHomeService. "
            "Use for: turning devices on/off, adjusting fan speed, brightness, "
            "temperature, listing devices, checking home status, or executing "
            "smart home commands. Supports Atomberg, TP-Link Kasa, Philips Hue, "
            "LG ThinQ, Daikin, Tuya, Nest, and SmartThings."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "list_devices | device_count | home_status | execute_command | recent_activity | list_platforms"},
                "command": {"type": "STRING", "description": "Natural language command for execute_action (e.g. 'turn on the fan')"},
                "device_id": {"type": "STRING", "description": "Device ID for device-specific actions"},
                "limit": {"type": "INTEGER", "description": "Activity limit for recent_activity"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "composio",
        "description": (
            "Use Composio to reach every app connected in Yuvan's Composio account (Gmail, Google Calendar, Drive, "
            "Docs, Sheets, GitHub, Reddit and any other connected app), find app actions, and run a specific action. "
            "Use action='status' to list the apps that are connected right now. "
            "First use action='search' to discover the exact tool slug and required arguments; use action='connect' "
            "if that app is not authenticated; then use action='execute' with the discovered slug and arguments. "
            "For normal managed authentication, never ask for Google OAuth Client ID/Secret or api_keys.json values; "
            "Composio handles the OAuth flow. Generate a real link with action='connect' and never invent a link. "
            "Only request custom OAuth credentials if the user explicitly chooses a custom auth configuration. "
            "Use action='status' to check setup. Ask the user before sending, deleting, publishing, or making other "
            "external changes. Search without a toolkit covers all connected apps; COMPOSIO_TOOLKITS in .env can narrow them."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "status | connect | search | execute"},
                "toolkit": {"type": "STRING", "description": "Optional Composio app slug, such as gmail, googlecalendar, googledrive, googledocs, googlesheets or github; omit to search every connected app"},
                "query": {"type": "STRING", "description": "Natural language description of the action to find"},
                "tool_slug": {"type": "STRING", "description": "Exact action slug returned by search"},
                "version": {"type": "STRING", "description": "Optional action version returned by Composio search; defaults to latest"},
                "arguments": {"type": "OBJECT", "description": "JSON arguments required by that action"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "agent_execute",
        "description": (
            "Start a durable background job for a complex multi-step task. It continues while the "
            "conversation carries on, saves checkpoints, resumes after AURON restarts, and announces "
            "the result. Use background_tasks with agent='researcher' for careful cited research; "
            "use this for other long multi-step tasks. For short tasks that the user is waiting on, "
            "handle them directly with the relevant tool."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "goal": {"type": "STRING", "description": "The task goal or description of what to accomplish"},
            },
            "required": ["goal"]
        }
    },
    {
        "name": "task_queue_status",
        "description": (
            "Shows the status of AURON's persistent background tasks. "
            "Use when the user asks about queued, running, completed, or scheduled jobs."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "gemini_code",
        "description": (
            "Generates and runs a standalone Python script for a one-off automation. "
            "Do not use for edits to an existing project; use code_project for existing project code."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description": {"type": "STRING", "description": "Detailed description of what to build or code"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "word_document",
        "description": (
            "Creates and manipulates Microsoft Word (.docx) documents. "
            "Use for: writing letters, reports, documents, resumes/CVs, "
            "contracts, flyers, certificates, invoices, or editing existing "
            "Word files. Supports styles, tables, headers, and formatting."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "create | edit (default: create)"},
                "doc_type": {"type": "STRING", "description": "letter | report | resume | invoice | certificate | flyer | story | generic (default: generic)"},
                "title": {"type": "STRING", "description": "Document title"},
                "content": {"type": "STRING", "description": "Content description or full text"},
                "author": {"type": "STRING", "description": "Author name (optional)"},
                "recipient": {"type": "STRING", "description": "Recipient name (for letters)"},
                "output_path": {"type": "STRING", "description": "Custom output path (optional)"},
            },
            "required": ["title"]
        }
    },
    {
        "name": "create_pdf",
        "description": (
            "Creates a PDF document with formatted content. "
            "Use for generating reports, eBooks, guides, documentation, "
            "or any content that needs to be saved as a PDF file."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING", "description": "PDF document title"},
                "content": {"type": "STRING", "description": "Content to include in the PDF"},
                "author": {"type": "STRING", "description": "Author name (optional)"},
                "output_path": {"type": "STRING", "description": "Custom output path (optional)"},
            },
            "required": ["title", "content"]
        }
    },
    {
        "name": "create_office_presentation",
        "description": (
            "Creates a PowerPoint (.pptx) presentation with AI-generated "
            "content, themes, and slide designs. Use for any presentation, "
            "slide deck, or slideshow request. Supports custom themes, "
            "outlines, and various slide layouts."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING", "description": "Presentation title"},
                "slides": {"type": "INTEGER", "description": "Number of slides (default: 6)"},
                "outline": {"type": "STRING", "description": "Optional outline or topic description"},
                "theme": {"type": "STRING", "description": "Optional theme style"},
                "output_path": {"type": "STRING", "description": "Custom output path (optional)"},
            },
            "required": ["title"]
        }
    },
    {
        "name": "create_spreadsheet",
        "description": (
            "Creates an Excel (.xlsx) spreadsheet. "
            "Use for generating spreadsheets, data tables, budgets, "
            "inventories, financial reports, or any tabular data."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING", "description": "Spreadsheet title"},
                "headers": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Column headers"},
                "data": {"type": "STRING", "description": "JSON string of row data or content description"},
                "output_path": {"type": "STRING", "description": "Custom output path (optional)"},
            },
            "required": ["title"]
        }
    },
    {
        "name": "website_builder",
        "description": (
            "Builds complete static websites from a text description. "
            "Generates HTML, CSS, and JS files, saves to disk, and opens "
            "a preview. Use for creating landing pages, portfolios, "
            "business sites, documentation sites, or any static website."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description": {"type": "STRING", "description": "Description of the website to build"},
                "output_dir": {"type": "STRING", "description": "Optional output directory"},
                "open": {"type": "BOOLEAN", "description": "Open preview after building (default: true)"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "daily_briefing",
        "description": (
            "Compiles and delivers a daily briefing with weather, "
            "system status, workspace summary, and AI-generated suggestions "
            "for the day. Use when the user asks for a morning briefing, "
            "daily update, or 'what's going on today'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "meeting_assistant",
        "description": (
            "Starts or stops the meeting assistant mode. "
            "The meeting assistant watches the screen, captures meeting "
            "content, transcribes audio, and provides real-time summaries "
            "and answers. Use when the user says 'start meeting mode', "
            "'join a meeting', 'take meeting notes', or 'stop meeting mode'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "start | stop | status"},
                "title": {"type": "STRING", "description": "Meeting title (optional)"},
                "context": {"type": "STRING", "description": "Meeting context (optional)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "workspace_store",
        "description": (
            "Manages workspace/project state persistence. "
            "Use for saving and loading project state, session data, "
            "and workspace configurations."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "save | load | list | delete"},
                "key": {"type": "STRING", "description": "Workspace key/name"},
                "data": {"type": "STRING", "description": "JSON data to save (for save action)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "auto_heal",
        "description": (
            "Repair a bug in AURON's own code from a Python traceback: finds the failing "
            "line, asks the model for a minimal fix, checks it, applies it with a backup, "
            "and can undo it. Use when AURON hits an error in one of its own features."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "heal, diagnose (propose only), history, or rollback"
                },
                "error": {
                    "type": "STRING",
                    "description": "Optional: Error message or traceback to analyze"
                },
                "patch_id": {
                    "type": "STRING",
                    "description": "Optional: which repair to roll back"
                }
            },
            "required": ["action"]
        }
    },
]

TOOL_DECLARATIONS.append({
    key: _AURON_PLUGINS_TOOL[key]
    for key in ("name", "description", "parameters")
})
TOOL_DECLARATIONS.append({
    key: _ROUTINES_TOOL[key]
    for key in ("name", "description", "parameters")
})
TOOL_DECLARATIONS.append({
    key: _BACKGROUND_TASKS_TOOL[key]
    for key in ("name", "description", "parameters")
})
TOOL_DECLARATIONS.append(_NEURAL_MEMORY_TOOL)

_SYSTEM_DIAGNOSTICS_TOOL = {
    "name": "system_diagnostics",
    "description": (
        "Detailed PC diagnostics: which apps use the most RAM or CPU, battery health, "
        "disk space on each drive, and display brightness."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "ram | cpu | battery | disk | brightness | status"},
            "limit": {"type": "NUMBER", "description": "How many processes to list"},
            "level": {"type": "NUMBER", "description": "Brightness percent, for brightness"},
        },
        "required": ["action"],
    },
}

# Tools that bring their own handler (see THIRD-PARTY-CODE.md).
_HANDLER_TOOLS = {t["name"]: t for t in (_SCREEN_AGENT_TOOL, _APP_CONTROL_TOOL, _PROJECT_CHECK_TOOL,
                                         _DESIGN_3D_TOOL, _FOOD_NUTRITION_TOOL, _FOLDER_ORGANIZER_TOOL,
                                         _KNOWLEDGE_GALAXY_TOOL, _PRONUNCIATION_TOOL,
                                         _VIDEO_PLAYER_TOOL, _QUICK_NOTES_TOOL, _AURON_PERFORMANCE_TOOL)}

# AURON's everyday tools: globe, music, PC health, live info, snapshots, rules.
for _extra_tool in (_NASA_WALLPAPER_TOOL, _LIVE_INFO_TOOL, _GLOBE_TOOL,
                    _LEARNED_RULES_TOOL, _MUSIC_PLUGIN, _SYSTEM_DIAGNOSTICS_TOOL,
                    _WORKSPACE_SNAPSHOT_TOOL, _IRIS_PROTOCOL_TOOL, _FEATURE_INGEST_TOOL,
                    *_HANDLER_TOOLS.values()):
    TOOL_DECLARATIONS.append({
        key: _extra_tool[key]
        for key in ("name", "description", "parameters")
    })


def _load_ingested_tools() -> list[str]:
    """Add features adopted from user-supplied folders (actions/ingested)."""
    try:
        from actions import ingested as _ingested
    except Exception as exc:
        print(f"[Ingest] registry unavailable: {exc}")
        return []
    known = {d["name"] for d in TOOL_DECLARATIONS}
    added = []
    for declaration in _ingested.declarations():
        if declaration["name"] not in known:
            TOOL_DECLARATIONS.append(declaration)
            added.append(declaration["name"])
    for name, error in _ingested.errors.items():
        print(f"[Ingest] {name} skipped: {error}")
    return added


_load_ingested_tools()

# Files the user put in plugins/ (see plugins/README.md).
PLUGINS = discover_actions(Path(__file__).resolve().parents[2] / "plugins",
                           reserved={d["name"] for d in TOOL_DECLARATIONS})
TOOL_DECLARATIONS.extend(PLUGINS.get_tool_declarations())
