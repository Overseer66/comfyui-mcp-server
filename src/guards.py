"""Input checks for the MCP tools that touch files or the network.

- Workflow files can only be read from WORKFLOW_DIR.
- download_image can only fetch http(s) URLs from the configured ComfyUI
  server (plus hosts listed in DOWNLOAD_ALLOWED_HOSTS), never follows
  redirects, and can only write inside DOWNLOAD_DIR.
"""
import os
import urllib.error
import urllib.parse
import urllib.request

MAX_DOWNLOAD_BYTES = int(os.environ.get("DOWNLOAD_MAX_BYTES", 50 * 1024 * 1024))


def _resolve_inside(base_dir: str, user_path: str) -> str:
    """Return the real path of user_path, which must stay inside base_dir.

    A relative user_path is taken relative to base_dir. Symlinks and ".."
    are resolved before the check, so neither can escape the folder.
    """
    if not user_path or "\x00" in user_path:
        raise ValueError("Path is empty or invalid.")
    base = os.path.realpath(base_dir)
    candidate = os.path.realpath(os.path.join(base, user_path))
    if os.path.commonpath([base, candidate]) != base:
        raise ValueError(f"Path must be inside {base_dir!r}.")
    return candidate


def workflow_file_path(file_path: str) -> str:
    """Resolve a workflow file name or path that must live in WORKFLOW_DIR."""
    workflow_dir = os.environ.get("WORKFLOW_DIR", "workflows")
    path = _resolve_inside(workflow_dir, file_path)
    if not path.lower().endswith(".json"):
        raise ValueError("Workflow file must be a .json file.")
    if not os.path.isfile(path):
        raise ValueError(f"Workflow file not found in {workflow_dir!r}.")
    return path


def download_save_path(save_path: str) -> str:
    """Resolve where download_image may write: only inside DOWNLOAD_DIR."""
    download_dir = os.environ.get("DOWNLOAD_DIR", "downloads")
    os.makedirs(download_dir, exist_ok=True)
    path = _resolve_inside(download_dir, save_path)
    if os.path.isdir(path):
        raise ValueError("save_path must be a file name, not a folder.")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def _allowed_hosts() -> set[tuple[str, int]]:
    host = os.environ.get("COMFYUI_HOST", "localhost").strip().lower()
    port = int(os.environ.get("COMFYUI_PORT", 8188))
    allowed = {(host, port)}
    for item in os.environ.get("DOWNLOAD_ALLOWED_HOSTS", "").split(","):
        item = item.strip().lower()
        if not item:
            continue
        name, _, item_port = item.rpartition(":")
        if name and item_port.isdigit():
            allowed.add((name, int(item_port)))
        else:
            allowed.add((item, 443))
            allowed.add((item, 80))
    return allowed


def check_download_url(url: str) -> str:
    """Allow only http(s) URLs pointing at the ComfyUI server or an allowed host."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Only http and https URLs can be downloaded.")
    if not parsed.hostname:
        raise ValueError("URL has no host.")
    if parsed.username or parsed.password:
        raise ValueError("URLs with credentials are not allowed.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if (parsed.hostname.lower(), port) not in _allowed_hosts():
        raise ValueError(
            "Downloads are only allowed from the configured ComfyUI server "
            "(COMFYUI_HOST/COMFYUI_PORT) or hosts in DOWNLOAD_ALLOWED_HOSTS."
        )
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "Redirects are not allowed.", headers, fp)


_opener = urllib.request.build_opener(_NoRedirect)


def safe_download(url: str, save_path: str, headers: dict | None = None) -> str:
    """Download url to a file inside DOWNLOAD_DIR after all checks pass."""
    check_download_url(url)
    path = download_save_path(save_path)
    req = urllib.request.Request(url, headers=headers or {})
    with _opener.open(req, timeout=60) as response:
        content_type = response.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            raise ValueError(f"URL did not return an image (Content-Type: {content_type!r}).")
        data = response.read(MAX_DOWNLOAD_BYTES + 1)
        if len(data) > MAX_DOWNLOAD_BYTES:
            raise ValueError("Image is larger than DOWNLOAD_MAX_BYTES.")
    with open(path, "wb") as f:
        f.write(data)
    return path
