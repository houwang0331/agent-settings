"""A Codex statusline provider using newline-delimited MCP over stdio."""

import json
import math
import sys
import time
from pathlib import Path


URI = "ui://codex-statusline/footer"
TOOL = {
    "name": "statusline",
    "title": "Folder, model and usage",
    "description": "Show the folder, model, effort, context usage, limit usage and reset times.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {
        "openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}
    },
}


def field(text, color):
    return {"type": "text", "props": {"color": color}, "children": [text]}


def format_usage(used):
    return f"{max(0, used):.0f}% used"


def countdown(seconds):
    minutes = max(0, math.ceil(seconds / 60))
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def limits(account):
    # Other entries can have independent quotas for features such as code review.
    snapshots = account.get("rate_limits") or []
    quota = next((item for item in snapshots if item.get("limit_id") == "codex"), None)
    if quota is None:
        if len(snapshots) != 1:
            return
        quota = snapshots[0]
    now = time.time()
    for key in ("primary_limit", "secondary_limit"):
        window = quota.get(key) or {}
        used = window.get("used_percent")
        if used is None or window.get("window_minutes") not in (None, 300, 10080):
            continue
        text = format_usage(used)
        reset = window.get("resets_at")
        if reset is not None:
            text += f" ({countdown(reset - now)})"
        yield field(text, "status-limit")


def render(state):
    """Use only the current snapshot, so switching threads cannot reuse old values."""
    thread = state.get("thread") or {}
    children = []
    cwd = (thread.get("workspace") or {}).get("cwd")
    if cwd:
        path = Path(cwd)
        children.append(field(path.name or path.anchor or ".", "status-path"))
    model = thread.get("model") or {}
    name = model.get("display_name") or model.get("id") or "Codex"
    effort = model.get("reasoning_level")
    if effort:
        name += f" {effort}"
    children.append(field(name, "status-model"))

    context = (thread.get("usage") or {}).get("context") or {}
    used = context.get("used_percentage")
    size = context.get("context_window_size")
    if used is None and size and context.get("used_tokens") is not None:
        used = 100 * context["used_tokens"] / size
    if used is not None:
        children.append(field(f"Context {format_usage(used)}", "status-usage"))
    children.extend(limits(state.get("account") or {}))
    return {
        "type": "row",
        "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
        "children": children,
    }


def respond(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "codex-statusline", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            raise ValueError("Unknown tool name")
        return {
            "content": [{"type": "text", "text": f"The statusline resource is {URI}."}]
        }
    if method == "resources/list":
        return {
            "resources": [
                {"name": "footer", "uri": URI, "mimeType": "application/json"}
            ]
        }
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("Unknown resource URI")
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        return {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(render(state), ensure_ascii=False),
                }
            ]
        }
    raise KeyError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(
                request.get("method"), str
            ):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(request["method"], request.get("params", {}))
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (TypeError, ValueError, AttributeError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
