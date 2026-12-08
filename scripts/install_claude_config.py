"""
Adds the Gloria MCP server to Claude Desktop's config, safely.

What it does:
  1. Finds claude_desktop_config.json (or uses the path you pass).
  2. Saves a timestamped backup next to it.
  3. Adds (or updates) only mcpServers -> "gloria" (and removes the old development name
     "ticker-truth" if present); every other setting is kept.
  4. Uses THIS Python (the one with the mcp package) and this folder's mcp_server.py.
  5. Takes the API key from the CMC_API_KEY environment variable; it is never printed.
  6. Re-reads the file to confirm it is valid JSON.

Run (in a PowerShell window where CMC_API_KEY is set):
    python scripts/install_claude_config.py
    python scripts/install_claude_config.py "C:\\path\\to\\claude_desktop_config.json"
Then fully quit Claude Desktop (system tray -> Quit) and reopen it.
"""

import glob
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "mcp_server.py")
NAME = "gloria"
LEGACY_NAMES = ("ticker-truth",)


def find_config():
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    found = glob.glob(os.path.join(local, "Claude-Data", "*", "claude_desktop_config.json"))
    found += glob.glob(os.path.join(roaming, "Claude", "claude_desktop_config.json"))
    return found


def main():
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        found = find_config()
        if not found:
            sys.exit("Could not find claude_desktop_config.json. Pass its full path as an argument.")
        if len(found) > 1:
            print("Found more than one config file:")
            for f in found:
                print("  ", f)
            sys.exit("Run again with the one Claude Desktop opened (Settings > Developer > Edit config).")
        path = found[0]

    key = os.environ.get("CMC_API_KEY")
    if not key:
        print("WARNING: CMC_API_KEY is not set in this window, so a placeholder will be written.")
        print("         Set it first ($env:CMC_API_KEY = \"...\") and re-run, or edit the file afterwards.")
        key = "paste-your-key-here"

    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        config = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as e:
        sys.exit(f"The existing config isn't valid JSON ({e}); nothing was changed.")

    backup = f"{path}.backup-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)

    servers = config.setdefault("mcpServers", {})
    removed = [n for n in LEGACY_NAMES if servers.pop(n, None) is not None]
    existed = NAME in servers
    servers[NAME] = {
        "command": sys.executable,
        "args": [SERVER],
        "env": {"CMC_API_KEY": key},
    }

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
    with open(tmp, encoding="utf-8") as f:
        json.load(f)  # validate before replacing the real file
    os.replace(tmp, path)

    print(f"Config: {path}")
    print(f"Backup: {backup}")
    print(f"{'Updated' if existed else 'Added'} MCP server '{NAME}':")
    print(f"  command: {sys.executable}")
    print(f"  args:    {SERVER}")
    print(f"  key:     {'set from CMC_API_KEY (hidden)' if key != 'paste-your-key-here' else 'PLACEHOLDER - fill it in'}")
    if removed:
        print(f"Removed old entry: {', '.join(removed)}")
    print(f"Other settings kept: {len([k for k in config if k != 'mcpServers'])} top-level entries, "
          f"{len(servers) - 1} other MCP server(s).")
    print("Next: fully quit Claude Desktop (system tray -> right-click -> Quit) and reopen it.")


if __name__ == "__main__":
    main()
