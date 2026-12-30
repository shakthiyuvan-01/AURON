"""What the AI is told about the tools that work on the computer and the web.

``schema`` turns one line for each argument into the form Gemini expects. The live
conversation and the background agents share these.
"""
from __future__ import annotations


def schema(name: str, description: str, *arguments: str, required: str = "") -> dict:
    """``arguments`` are "name TYPE what it means"; the type may be left out for text."""
    kinds = {"BOOLEAN", "INTEGER", "NUMBER", "ARRAY"}
    properties = {}
    for argument in arguments:
        key, meaning = argument.split(" ", 1)
        first, _, rest = meaning.partition(" ")
        kind = first if first in kinds else "STRING"
        properties[key] = {"type": kind, "description": rest if kind == first else meaning}
        if kind == "ARRAY":
            properties[key]["items"] = {"type": "STRING"}
    parameters: dict = {"type": "OBJECT", "properties": properties}
    if required:
        parameters["required"] = required.split()
    return {"name": name, "description": description, "parameters": parameters}


_ALL = (
    schema("open_app",
           "Starts an app or program on this computer, or opens a well-known site by name. To open something, "
           "call this: saying it is open does nothing.",
           "app_name Its name, such as Spotify, Word or Gmail", required="app_name"),
    schema("web_search",
           "Looks things up on the web. Call it for anything that may have changed or that you are not sure of, "
           "instead of answering from memory.",
           "query What to look up",
           "mode search (normal), news (headlines), research (a thorough answer), price (what something costs) "
           "or compare (several things next to each other)",
           "items ARRAY The things to compare, for compare",
           "aspect What to compare them on: price, specs, reviews or features", required="query"),
    schema("system_status",
           "Measures this computer now: processor, memory and graphics load, temperature, running programs and "
           "time since it started. For questions about speed, heat or memory use."),
    schema("weather_report", "The weather now or on one of the next 7 days, with temperatures and chance of rain.",
           "city The place", "time Which day: today, tomorrow, a weekday or YYYY-MM-DD", required="city"),
    schema("send_message", "Sends someone a message through a chat app on this computer.",
           "receiver Whom to send it to, as saved in the app", "message_text The exact message",
           "platform The app, such as WhatsApp or Telegram", required="receiver message_text platform"),
    schema("reminder", "Sets a reminder that appears at a date and time, even when AURON is closed.",
           "date The day, as YYYY-MM-DD", "time The time on a 24-hour clock, as HH:MM",
           "message What to remind the user of", required="date time message"),
    schema("youtube_video", "Plays and searches YouTube, sums up a video, and shows its details or what is trending.",
           "action play (normal), search, summarize, get_info or trending", "query What to play or search for",
           "url The address of the video, for summarize and get_info",
           "region The two-letter country, such as IN, for trending",
           "save BOOLEAN Whether to keep the summary in a text file"),
    schema("dev_agent",
           "Makes a new program from a description: plans it, writes the files, installs what it needs, runs it and "
           "repairs what fails.",
           "description What the program should do", "language The programming language, normally python",
           "project_name What to call the folder", "timeout INTEGER How many seconds a run may take, normally 30",
           required="description"),
    schema("screen_process",
           "Your eyes. Takes a picture of the screen or from the camera and answers a question about it. Without it "
           "you see nothing, so call it whenever the user asks what is there or what you see. The answer is spoken "
           "for you: say nothing yourself afterwards.",
           "angle screen (normal) or camera", "text What the user wants to know about the picture", required="text"),
    schema("browser_control",
           "Works in a web browser: opens pages, searches, reads, clicks, types and fills in forms. If the user "
           "names a browser, pass it. Several can be open together.",
           "action go_to, search, click, type, scroll, fill_form, smart_click, smart_type, get_text, get_url, press, "
           "new_tab, close_tab, screenshot, back, forward, reload, switch, list_browsers, close or close_all",
           "browser chrome, edge, firefox, opera, operagx, brave, vivaldi or safari; without it, the one in use",
           "url The page, for go_to and new_tab", "query What to search for, for search",
           "engine Where to search: google (normal), bing, duckduckgo or youtube",
           "selector The CSS selector of the element, for click and type",
           "text What to type, or the words on the element to click",
           "description What the element looks like or is for, for smart_click and smart_type",
           "direction up or down, for scroll", "amount INTEGER How many pixels to scroll, normally 500",
           "key The key to press, such as Enter, Escape or F5", "path Where to save the screenshot",
           "clear_first BOOLEAN Whether to empty the field before typing, normally true",
           "submit BOOLEAN Whether to press Enter afterwards", required="action"),
    schema("file_controller",
           "Works with files and folders on this computer: shows, finds, reads, makes, changes, moves and deletes them.",
           "action list, create_file, create_folder, delete, move, copy, rename, read, write, find, largest, "
           "disk_usage, organize_desktop or info",
           "path The file or folder: a full path, or desktop, downloads, documents or home",
           "destination Where it goes, for move and copy", "new_name What it will be called, for rename",
           "content The text to put in it, for create_file and write",
           "name Part of the file's name, for find", "extension The kind of file, such as .pdf, for find",
           "count INTEGER How many files to show, for largest", required="action"),
    schema("desktop_control", "Changes the wallpaper, and tidies or describes what lies on the desktop.",
           "action wallpaper, wallpaper_url, organize, clean, list, stats or task",
           "path The picture on this computer, for wallpaper", "url The web address of the picture, for wallpaper_url",
           "mode by_type or by_date, for organize", "task What to do in the user's words, for task", required="action"),
    schema("computer_control",
           "Uses the mouse and keyboard directly: click, type, press keys, scroll, and find things on the screen.",
           "action type, smart_type, click, double_click, right_click, hotkey, press, scroll, move, drag, copy, paste, "
           "screenshot, wait, clear_field, focus_window, screen_find, screen_click, random_data or user_data",
           "text What to type or paste", "x INTEGER Pixels from the left edge", "y INTEGER Pixels from the top edge",
           "x1 INTEGER Where the drag starts, from the left", "y1 INTEGER Where the drag starts, from the top",
           "x2 INTEGER Where the drag ends, from the left", "y2 INTEGER Where the drag ends, from the top",
           "keys Keys pressed together, such as ctrl+c, for hotkey", "key One key, such as enter, for press",
           "direction up, down, left or right, for scroll", "amount INTEGER How far to scroll, normally 3",
           "seconds NUMBER How long to wait", "title Part of the window's title, for focus_window",
           "description What to look for, for screen_find and screen_click",
           "type The kind of made-up data, for random_data", "field name, email or city, for user_data",
           "clear_first BOOLEAN Whether to empty the field before typing, normally true",
           "path Where to save the screenshot", required="action"),
    schema("game_updater",
           "Everything about Steam and Epic Games: installs and updates games, lists them, shows downloads and plans "
           "nightly updates. Use it for these instead of the browser or a web search.",
           "action update (normal), install, list, download_status, schedule, cancel_schedule or schedule_status",
           "platform steam, epic or both (normal)", "game_name The game, or part of its name",
           "app_id The game's number on Steam, if known, for install",
           "hour INTEGER The hour of the nightly update, 0 to 23, normally 3",
           "minute INTEGER The minute of the nightly update, 0 to 59, normally 0",
           "shutdown_when_done BOOLEAN Whether to turn the computer off once the download is finished"),
    schema("flight_finder", "Looks up flights on Google Flights and reports the best ones.",
           "origin Where the trip starts: a city or airport code", "destination Where it goes: a city or airport code",
           "date The day of the flight", "return_date The day of the flight back, if there is one",
           "passengers INTEGER How many people, normally 1", "cabin economy (normal), premium, business or first",
           "save BOOLEAN Whether to keep the results in a text file", required="origin destination date"),
    schema("shutdown_assistant",
           "Closes AURON. Call it when the user, in whatever language, says goodbye or wants AURON to stop or close."),
    schema("file_processor",
           "Works on a file the user has dropped on the window or uploaded: picture, PDF, Word, text, table, JSON, "
           "XML, code, sound, video, archive or presentation. Call it when the user wants something done with such a "
           "file. If they don't say what, choose what suits the file.",
           "file_path The file's full path; leave it out for the file on the window",
           "action What to do.\n"
           "Pictures: describe, ocr, resize, compress, convert, info.\n"
           "PDF: summarize, extract_text, to_word, info.\n"
           "Word and text: summarize, fix, reformat, translate_hint, word_count, to_bullet.\n"
           "Tables: analyze, stats, filter, sort, convert, info.\n"
           "JSON and XML: validate, format, analyze, to_csv.\n"
           "Code: explain, review, fix, optimize, run, document, test.\n"
           "Sound: transcribe, trim, convert, info.\n"
           "Video: trim, extract_audio, extract_frame, compress, transcribe, convert, info.\n"
           "Archives: list, extract.\n"
           "Presentations: summarize, extract_text, analyze.",
           "instruction The request in words, when no action fits it",
           "format The kind of file to convert to, such as mp3, pdf or png",
           "width INTEGER The new width of the picture in pixels", "height INTEGER The new height of the picture in pixels",
           "scale NUMBER How much larger or smaller the picture gets; 0.5 is half",
           "quality INTEGER From 1 (small file) to 100 (best), for compress",
           "start Where to begin, in seconds or HH:MM:SS, for trim", "end Where to stop, in seconds or HH:MM:SS, for trim",
           "timestamp The moment to take a still from, as HH:MM:SS", "column The table column, for filter and sort",
           "value What to compare the column with, for filter", "condition equals, contains, gt or lt, for filter",
           "ascending BOOLEAN Smallest first, normally true, for sort",
           "save BOOLEAN Whether to write the result to a file, normally true",
           "destination The folder to unpack an archive into"),
)

SCHEMAS = {tool["name"]: tool for tool in _ALL}
