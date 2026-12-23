#!/usr/bin/env python3
"""PreToolUse guard (Read, Grep, Bash): the owner's password file is never opened, and private answers aren't printed into a chat.

Our own programs may still use the profile and answers; they don't go through these tools."""
import json
import re
import sys

NEVER = re.compile(r"(^|[\s/'\"=<:(])(credentials\.txt|\.env(\.(?!example\b)\w+)?|\.secrets)(?=$|[\s'\";|&)<>])")
PRIVATE = re.compile(r"(^|/|\b)(config/(profile|answers)\.yaml|config/resumes/|materials/|data/(approved|pending|dashboard-answers)\.json|"
                     r"data/screenshots/|data/browser-profile)")
PRINTS = re.compile(r"(^|[\s;|&(`])(cat|bat|head|tail|less|more|sed|awk|grep|rg|strings|xxd|od|cp|mv|curl|wget|scp|rsync|base64|pdftotext)\s")
AGENT_ONLY = "Private file: ask the owner first, or use it through jobagent without printing it."


def refusal(tool: str, args: dict) -> str:
    if tool in ("Read", "Grep"):
        path = str(args.get("file_path") or args.get("path") or "") + " " + str(args.get("glob") or "")
        if NEVER.search(path.strip()) or NEVER.search(path):
            return "Never opened (AGENTS.md): passwords and keys."
        return AGENT_ONLY if PRIVATE.search(path) else ""
    if tool == "Bash":
        command = str(args.get("command") or "")
        for part in re.split(r"\n|;|&&|\|\|", command):
            if PRINTS.search(" " + part.strip() + " ") or re.search(r"<\s*\S", part):
                if NEVER.search(part):
                    return "Never opened (AGENTS.md): passwords and keys."
                if PRIVATE.search(part):
                    return AGENT_ONLY
        if re.search(r"\bgit\s+add\s+(.*\s)?(-f|--force)\b", command):
            return "git add -f could commit an ignored private file."
    return ""


if __name__ == "__main__":
    try:
        call = json.load(sys.stdin)
        why = refusal(call.get("tool_name", ""), call.get("tool_input") or {})
    except Exception as e:  # can't tell what it is
        why = f"The private-file guard couldn't read this call ({type(e).__name__})."
    if why:
        print(why, file=sys.stderr)
        sys.exit(2)
