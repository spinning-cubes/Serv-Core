import base64
import fcntl
import hashlib
import hmac
import html
import io
import json
import mimetypes
import os
import pty
import re
import secrets
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path("./portal_workspace").resolve()
ENV_PATHS = [Path("./.env").resolve(), BASE_DIR / ".env"]
CONFIG_FILE = BASE_DIR / "apps.json"
SKINS_CONFIG_FILE = BASE_DIR / "skins.json"
SETTINGS_FILE = BASE_DIR / "settings.json"
UPDATE_LOG_FILE = BASE_DIR / "logs" / "self_update.log"
REPOS_DIR = BASE_DIR / "repos"
PERSIST_DIR = BASE_DIR / "persistent_data"
LOGS_DIR = BASE_DIR / "logs"
SKINS_DIR = BASE_DIR / "skins"

DEFAULT_UPDATE_URL = "https://raw.githubusercontent.com/spinning-cubes/Serv-Core/refs/heads/main/main.py"
DEFAULT_SETTINGS = {
    "update_url": DEFAULT_UPDATE_URL,
    "pre_update_cmd": "",
    "post_update_cmd": "",
}

# {app_id: [{"idx": int, "cmd": str, "cwd": str, "delay": float, "proc": Popen|None,
#            "master_fd": int|None, "log_path": Path, "waiting": bool, "stop_event": Event}, ...]}
PROCESSES = {}
PROC_LOCK = threading.Lock()
UPDATE_LOCK = threading.Lock()
AUTH_LOCK = threading.Lock()
VALID_SESSIONS = set()
SESSION_SECRET = secrets.token_bytes(32)
COOKIE_NAME = "portal_session"

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_TEXT_PREVIEW_BYTES = 512 * 1024
MAX_SKIN_ZIP_BYTES = 16 * 1024 * 1024
LF_TO_CRLF_RE = re.compile(r"(?<!\r)\n")

DEFAULT_SKIN_META = {
    "name": "Light",
    "version": "1.0.0",
    "author": "Built-in",
    "description": "Classic light theme.",
    "css": "skin.css",
    "js": "",
}

BUILTIN_LIGHT_CSS = """
:root {
  --bg: #ffffff;
  --fg: #111111;
  --muted: #555555;
  --surface: #f7f7f7;
  --border: #999999;
  --link: #0044cc;
  --accent: #0044cc;
  --term-bg: #000000;
  --term-fg: #f0f0f0;
}
body {
  background: var(--bg);
  color: var(--fg);
  font-family: system-ui, -apple-system, sans-serif;
  margin: 16px;
}
a { color: var(--link); }
nav {
  background: var(--surface);
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 4px;
}
table {
  border-collapse: collapse;
  background: var(--bg);
}
th, td {
  border-color: var(--border);
}
input, textarea, select, button {
  background: var(--surface);
  color: var(--fg);
  border: 1px solid var(--border);
  padding: 4px 8px;
  border-radius: 3px;
}
button { cursor: pointer; }
pre {
  background: var(--surface);
  border: 1px solid var(--border);
  padding: 10px;
  overflow: auto;
}
#log-term, #term {
  background: var(--term-bg);
  color: var(--term-fg);
  border: 1px solid var(--border);
  padding: 6px;
}
""".strip()

BUILTIN_DARK_CSS = """
:root {
  --bg: #0f131a;
  --fg: #e6edf3;
  --muted: #8b949e;
  --surface: #161b22;
  --border: #30363d;
  --link: #58a6ff;
  --accent: #2f81f7;
  --term-bg: #05070a;
  --term-fg: #e6edf3;
}
body {
  background: var(--bg);
  color: var(--fg);
  font-family: system-ui, -apple-system, sans-serif;
  margin: 16px;
}
a { color: var(--link); }
nav {
  background: var(--surface);
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
table { border-collapse: collapse; background: var(--surface); }
th, td { border-color: var(--border); }
input, textarea, select, button {
  background: #0d1117;
  color: var(--fg);
  border: 1px solid var(--border);
  padding: 4px 8px;
  border-radius: 4px;
}
button { cursor: pointer; }
button:hover { border-color: var(--link); }
pre {
  background: var(--surface);
  border: 1px solid var(--border);
  padding: 10px;
  overflow: auto;
}
#log-term, #term {
  background: var(--term-bg);
  color: var(--term-fg);
  border: 1px solid var(--border);
  padding: 6px;
  border-radius: 6px;
}
""".strip()

BUILTIN_MATERIAL_CSS = """
@import url('https://cdn.jsdelivr.net/npm/mdui@2/mdui.css');
@import url('https://fonts.googleapis.com/css2?family=Roboto:wght@400;500;700&display=swap');

:root {
  color-scheme: light dark;
}

body {
  background-color: rgb(var(--mdui-color-surface));
  color: rgb(var(--mdui-color-on-surface));
  font-family: Roboto, system-ui, -apple-system, sans-serif;
  margin: 16px;
}

input, textarea, select, button {
  font-family: inherit;
}

nav {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 12px;
  background-color: rgb(var(--mdui-color-surface-container));
}

table {
  width: 100%;
  border-collapse: collapse;
  background-color: rgb(var(--mdui-color-surface-container-low));
}

th, td {
  padding: 10px 12px;
  border: 1px solid rgb(var(--mdui-color-outline-variant));
  text-align: left;
}

button {
  background-color: rgb(var(--mdui-color-primary));
  color: rgb(var(--mdui-color-on-primary));
  border: 0;
  border-radius: 9999px;
  padding: 6px 14px;
  cursor: pointer;
}

.cmd-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
}

#log-term, #term {
  background: #0d1015;
  color: #e6edf3;
  border-radius: 12px;
  padding: 8px;
}
""".strip()

BUILTIN_MATERIAL_JS = """
(function () {
  const s = document.createElement('script');
  s.src = 'https://cdn.jsdelivr.net/npm/mdui@2/mdui.global.js';
  s.onload = function () {
    document.documentElement.classList.add('mdui-theme-auto');
    if (window.mdui && typeof window.mdui.setColorScheme === 'function') {
      window.mdui.setColorScheme('#6750A4');
    }
  };
  document.head.appendChild(s);
})();
""".strip()

BUILTIN_SKINS = {
    "light": {
        "meta": dict(DEFAULT_SKIN_META),
        "css": BUILTIN_LIGHT_CSS,
        "js": "",
    },
    "dark": {
        "meta": {
            "name": "Dark",
            "version": "1.0.0",
            "author": "Built-in",
            "description": "Classic dark theme.",
            "css": "skin.css",
            "js": "",
        },
        "css": BUILTIN_DARK_CSS,
        "js": "",
    },
    "material": {
        "meta": {
            "name": "Material",
            "version": "1.0.0",
            "author": "Built-in",
            "description": "Material Design 3 theme.",
            "css": "skin.css",
            "js": "skin.js",
        },
        "css": BUILTIN_MATERIAL_CSS,
        "js": BUILTIN_MATERIAL_JS,
    },
}

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".json", ".jsonl", ".yaml", ".yml", ".toml",
    ".ini", ".cfg", ".conf", ".env", ".log", ".csv", ".tsv", ".xml", ".html",
    ".htm", ".css", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py",
    ".lua", ".c", ".h", ".cpp", ".hpp", ".cc", ".rs", ".go", ".java", ".sh",
    ".bash", ".zsh", ".sql", ".gitignore", ".dockerignore", ".editorconfig",
}


def load_dotenv():
    env_vals = {}
    for p in ENV_PATHS:
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            env_vals[k] = v
    for k, v in env_vals.items():
        os.environ.setdefault(k, v)
    return env_vals


DOTENV = load_dotenv()
PORT = int(os.environ.get("PORTAL_PORT", "8080"))
PORTAL_PASSWORD = os.environ.get("PORTAL_PASSWORD", "")
AUTOSTART_ENABLED = os.environ.get("AUTOSTART", "1").strip().lower() in ("1", "true", "yes", "on")


def init_workspace():
    for d in (BASE_DIR, REPOS_DIR, PERSIST_DIR, LOGS_DIR, SKINS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text("{}", encoding="utf-8")
    if not SETTINGS_FILE.exists():
        save_settings(dict(DEFAULT_SETTINGS))

    # Sync built-in skins into SKINS_DIR
    for skin_id, bundle in BUILTIN_SKINS.items():
        sdir = SKINS_DIR / skin_id
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "skin.json").write_text(json.dumps(bundle["meta"], indent=2), encoding="utf-8")
        (sdir / "skin.css").write_text(bundle["css"], encoding="utf-8")
        js_name = bundle["meta"].get("js") or "skin.js"
        js_path = sdir / js_name
        if bundle.get("js"):
            js_path.write_text(bundle["js"], encoding="utf-8")
        elif js_path.exists():
            js_path.unlink()

    if not SKINS_CONFIG_FILE.exists():
        save_skins_state({"active": "light"})


def load_settings():
    out = dict(DEFAULT_SETTINGS)
    if not SETTINGS_FILE.exists():
        return out
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            url = (data.get("update_url") or "").strip()
            if url:
                out["update_url"] = url
            out["pre_update_cmd"] = (data.get("pre_update_cmd") or "").strip()
            out["post_update_cmd"] = (data.get("post_update_cmd") or "").strip()
    except Exception:
        pass
    return out


def save_settings(settings):
    out = {
        "update_url": (settings.get("update_url") or DEFAULT_UPDATE_URL).strip() or DEFAULT_UPDATE_URL,
        "pre_update_cmd": (settings.get("pre_update_cmd") or "").strip(),
        "post_update_cmd": (settings.get("post_update_cmd") or "").strip(),
    }
    SETTINGS_FILE.write_text(json.dumps(out, indent=2), encoding="utf-8")


def get_self_script_path():
    return Path(__file__).resolve()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def fetch_remote_script(url, timeout=15):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Update URL must use http or https.")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Serv-Core-Updater/1.0", "Cache-Control": "no-cache"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except urllib.error.URLError as e:
        raise RuntimeError(f"Failed to fetch update: {e}") from e
    if not data or len(data) < 200:
        raise RuntimeError("Downloaded script appears empty or truncated.")
    text = data.decode("utf-8", errors="replace")
    try:
        compile(text, "remote_main.py", "exec")
    except SyntaxError as e:
        raise RuntimeError(f"Downloaded script failed syntax check: {e}") from e
    return data


def check_for_updates(url=None):
    settings = load_settings()
    target_url = (url or settings["update_url"]).strip() or DEFAULT_UPDATE_URL
    script_path = get_self_script_path()
    local_bytes = script_path.read_bytes() if script_path.is_file() else b""
    local_hash = sha256_bytes(local_bytes) if local_bytes else ""

    remote_bytes = fetch_remote_script(target_url)
    remote_hash = sha256_bytes(remote_bytes)

    return {
        "url": target_url,
        "script_path": str(script_path),
        "local_hash": local_hash,
        "remote_hash": remote_hash,
        "local_bytes": len(local_bytes),
        "remote_bytes": len(remote_bytes),
        "local_lines": local_bytes.count(b"\n") + (1 if local_bytes else 0),
        "remote_lines": remote_bytes.count(b"\n") + (1 if remote_bytes else 0),
        "update_available": local_hash != remote_hash,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
    }


def _run_hook_command(label, cmd, cwd, log_lines):
    if not cmd:
        return True
    log_lines.append(f"[{label}] running: {cmd}")
    proc = subprocess.run(
        cmd,
        shell=True,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=300,
    )
    if proc.stdout:
        log_lines.append(proc.stdout.rstrip())
    log_lines.append(f"[{label}] exit code: {proc.returncode}")
    return proc.returncode == 0


def apply_server_update(force=False):
    with UPDATE_LOCK:
        settings = load_settings()
        url = settings["update_url"]
        pre_cmd = settings["pre_update_cmd"]
        post_cmd = settings["post_update_cmd"]
        script_path = get_self_script_path()
        work_dir = script_path.parent if script_path.parent.exists() else BASE_DIR
        log_lines = [f"=== Self-Update @ {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())} ==="]
        log_lines.append(f"URL: {url}")
        log_lines.append(f"Target: {script_path}")

        local_bytes = script_path.read_bytes() if script_path.is_file() else b""
        local_hash = sha256_bytes(local_bytes) if local_bytes else ""

        remote_bytes = fetch_remote_script(url)
        remote_hash = sha256_bytes(remote_bytes)

        if local_hash == remote_hash and not force:
            log_lines.append("Already up to date (SHA-256 matches).")
            log_text = "\n".join(log_lines)
            UPDATE_LOG_FILE.write_text(log_text + "\n", encoding="utf-8")
            return False, "Already up to date.", log_text

        if not _run_hook_command("pre-update", pre_cmd, work_dir, log_lines):
            log_text = "\n".join(log_lines)
            UPDATE_LOG_FILE.write_text(log_text + "\n", encoding="utf-8")
            return False, "Pre-update command failed; aborting update.", log_text

        backup_path = script_path.with_suffix(script_path.suffix + ".bak")
        stage_path = script_path.with_suffix(script_path.suffix + ".new")
        try:
            if local_bytes:
                shutil.copy2(script_path, backup_path)
                log_lines.append(f"[backup] saved {backup_path}")
            stage_path.write_bytes(remote_bytes)
            os.replace(stage_path, script_path)
            log_lines.append(f"[update] replaced {script_path} ({local_hash[:12]} -> {remote_hash[:12]})")
        except Exception as e:
            if stage_path.exists():
                stage_path.unlink(missing_ok=True)
            log_lines.append(f"[error] failed writing update: {e}")
            log_text = "\n".join(log_lines)
            UPDATE_LOG_FILE.write_text(log_text + "\n", encoding="utf-8")
            return False, f"Failed writing update: {e}", log_text

        post_ok = _run_hook_command("post-update", post_cmd, work_dir, log_lines)
        log_text = "\n".join(log_lines)
        UPDATE_LOG_FILE.write_text(log_text + "\n", encoding="utf-8")

        if not post_ok:
            return True, "Updated main.py, but post-update command exited non-zero.", log_text
        return True, "Updated main.py successfully.", log_text


def read_update_log():
    if not UPDATE_LOG_FILE.exists():
        return ""
    return UPDATE_LOG_FILE.read_text(encoding="utf-8", errors="replace")


def schedule_server_restart():
    def _do_restart():
        time.sleep(0.5)
        for app_id in list(PROCESSES.keys()):
            stop_app(app_id)
        script_path = get_self_script_path()
        os.execv(sys.executable, [sys.executable, str(script_path)])

    threading.Thread(target=_do_restart, daemon=True).start()


def load_skins_state():
    try:
        data = json.loads(SKINS_CONFIG_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"active": "light"}
        active = data.get("active") or "light"
        return {"active": active}
    except Exception:
        return {"active": "light"}


def save_skins_state(state):
    SKINS_CONFIG_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def sanitize_skin_id(raw_id):
    cleaned = "".join(c for c in (raw_id or "").strip().lower() if c.isalnum() or c in "-_")
    return cleaned


def _safe_skin_rel_asset(skin_dir, rel_name):
    cleaned = (rel_name or "").strip().lstrip("/")
    if not cleaned:
        return None
    parts = [p for p in Path(cleaned).parts if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    target = (skin_dir / Path(*parts)).resolve()
    if target != skin_dir and skin_dir not in target.parents:
        return None
    return target


def list_installed_skins():
    state = load_skins_state()
    active_id = state.get("active", "light")
    skins = []
    if not SKINS_DIR.exists():
        return skins, active_id
    for entry in sorted(SKINS_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        sid = entry.name
        meta = dict(DEFAULT_SKIN_META)
        meta["name"] = sid
        mpath = entry / "skin.json"
        if mpath.is_file():
            try:
                loaded = json.loads(mpath.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for k in ("name", "version", "author", "description", "css", "js"):
                        if k in loaded and isinstance(loaded[k], str):
                            meta[k] = loaded[k]
            except Exception:
                pass
        css_file = _safe_skin_rel_asset(entry, meta.get("css") or "skin.css")
        js_file = _safe_skin_rel_asset(entry, meta.get("js") or "")
        skins.append({
            "id": sid,
            "name": meta["name"],
            "version": meta["version"],
            "author": meta["author"],
            "description": meta["description"],
            "has_css": bool(css_file and css_file.is_file()),
            "has_js": bool(js_file and js_file.is_file()),
            "builtin": sid in BUILTIN_SKINS,
            "active": sid == active_id,
        })
    if not any(s["active"] for s in skins) and skins:
        active_id = skins[0]["id"]
        for s in skins:
            s["active"] = s["id"] == active_id
    return skins, active_id


def get_active_skin_assets():
    skins, active_id = list_installed_skins()
    active = next((s for s in skins if s["id"] == active_id), None)
    if not active:
        return active_id, False, False
    return active_id, active["has_css"], active["has_js"]


def install_skin_from_zip(zip_bytes, preferred_id=""):
    if not zip_bytes:
        raise ValueError("Empty zip file.")
    if len(zip_bytes) > MAX_SKIN_ZIP_BYTES:
        raise ValueError(f"Skin archive exceeds {MAX_SKIN_ZIP_BYTES} bytes.")

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if not infos:
            raise ValueError("Zip archive contains no files.")

        top_dirs = set()
        normalized = []
        for info in infos:
            rel = info.filename.replace("\\", "/").lstrip("/")
            parts = [p for p in Path(rel).parts if p not in ("", ".")]
            if not parts or ".." in parts or rel.startswith("/"):
                raise ValueError(f"Unsafe path in skin archive: {info.filename}")
            normalized.append((parts, info))
            if len(parts) > 1:
                top_dirs.add(parts[0])

        strip_prefix = ""
        if len(top_dirs) == 1 and all(len(parts) > 1 and parts[0] == next(iter(top_dirs)) for parts, _ in normalized):
            strip_prefix = next(iter(top_dirs))

        extracted_files = {}
        for parts, info in normalized:
            sub_parts = parts[1:] if strip_prefix else parts
            if not sub_parts:
                continue
            rel_key = "/".join(sub_parts)
            extracted_files[rel_key] = zf.read(info)

        if "skin.json" not in extracted_files and "skin.css" not in extracted_files:
            raise ValueError("Archive must contain at least skin.json or skin.css.")

        meta = dict(DEFAULT_SKIN_META)
        skin_id_from_meta = ""
        if "skin.json" in extracted_files:
            loaded = json.loads(extracted_files["skin.json"].decode("utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("skin.json must be a JSON object.")
            skin_id_from_meta = str(loaded.get("id", ""))
            for k in ("name", "version", "author", "description", "css", "js"):
                if k in loaded and isinstance(loaded[k], str):
                    meta[k] = loaded[k]

        skin_id = (
            sanitize_skin_id(preferred_id)
            or sanitize_skin_id(skin_id_from_meta)
            or sanitize_skin_id(strip_prefix)
            or sanitize_skin_id(meta.get("name", ""))
        )
        if not skin_id:
            raise ValueError("Could not determine a valid skin ID.")
        if skin_id in BUILTIN_SKINS:
            raise ValueError(f"Cannot overwrite built-in skin '{skin_id}'.")

        target_dir = SKINS_DIR / skin_id
        if target_dir.exists():
            shutil.rmtree(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        for rel_key, content in extracted_files.items():
            dest = _safe_skin_rel_asset(target_dir, rel_key)
            if dest is None:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)

        if not (target_dir / "skin.json").exists():
            meta["name"] = meta.get("name") or skin_id
            (target_dir / "skin.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        return skin_id


def normalize_commands(raw_cmds):
    out = []
    for entry in raw_cmds or []:
        if not isinstance(entry, dict):
            continue
        cmd = (entry.get("cmd") or "").strip()
        if not cmd:
            continue
        cwd = (entry.get("cwd") or "").strip()
        try:
            delay = max(0.0, float(entry.get("delay", 0) or 0))
        except (TypeError, ValueError):
            delay = 0.0
        out.append({"cwd": cwd, "cmd": cmd, "delay": delay})
    return out


def load_apps():
    apps = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    for cfg in apps.values():
        if "commands" not in cfg:
            legacy = cfg.get("run_cmd", "").strip()
            cfg["commands"] = [{"cwd": "", "cmd": legacy, "delay": 0.0}] if legacy else []
        else:
            cfg["commands"] = normalize_commands(cfg["commands"])
    return apps


def save_apps(apps):
    CONFIG_FILE.write_text(json.dumps(apps, indent=2), encoding="utf-8")


def esc(v):
    return html.escape(str(v or ""), quote=True)


def app_build_log_path(app_id):
    return LOGS_DIR / f"{app_id}.build.log"


def proc_log_path(app_id, proc_idx):
    return LOGS_DIR / f"{app_id}.proc{proc_idx}.log"


def get_proc_entry(app_id, proc_idx):
    with PROC_LOCK:
        entries = PROCESSES.get(app_id, [])
        for item in entries:
            if item.get("idx") == proc_idx:
                return item
    return None


def sign_token(token):
    sig = hmac.new(SESSION_SECRET, token.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{token}.{sig}"


def verify_cookie_value(raw_val):
    if not raw_val or "." not in raw_val:
        return False
    token, sig = raw_val.rsplit(".", 1)
    expected = hmac.new(SESSION_SECRET, token.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False
    with AUTH_LOCK:
        return token in VALID_SESSIONS


def create_session_cookie():
    token = secrets.token_urlsafe(24)
    with AUTH_LOCK:
        VALID_SESSIONS.add(token)
    return sign_token(token)


def revoke_session_cookie(raw_val):
    if not raw_val or "." not in raw_val:
        return
    token, _ = raw_val.rsplit(".", 1)
    with AUTH_LOCK:
        VALID_SESSIONS.discard(token)


def get_cookie_from_headers(headers):
    cookie_hdr = headers.get("Cookie", "")
    if not cookie_hdr:
        return ""
    jar = SimpleCookie()
    try:
        jar.load(cookie_hdr)
    except Exception:
        return ""
    morsel = jar.get(COOKIE_NAME)
    return morsel.value if morsel else ""


def safe_name(name):
    cleaned = os.path.basename((name or "").strip())
    if not cleaned or cleaned in (".", ".."):
        raise ValueError("Invalid name.")
    return cleaned


def resolve_mount_root(app_id):
    apps = load_apps()
    if app_id not in apps:
        raise KeyError("Unknown app.")
    root = (PERSIST_DIR / app_id).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_mount_path(app_id, rel_path=""):
    root = resolve_mount_root(app_id)
    cleaned = (rel_path or "").strip().strip("/")
    if not cleaned:
        return root, ""
    parts = [p for p in Path(cleaned).parts if p not in ("", ".")]
    if ".." in parts:
        raise ValueError("Path traversal is not allowed.")
    target = (root / Path(*parts)).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Path escapes mount root.")
    return target, "/".join(parts)


def resolve_context_path(repo_path, rel_cwd):
    rel_clean = (rel_cwd or "").strip().strip("/")
    if not rel_clean:
        return repo_path
    parts = [p for p in Path(rel_clean).parts if p not in ("", ".")]
    if ".." in parts:
        raise ValueError(f"Invalid context path (.. not allowed): {rel_cwd}")
    target = (repo_path / Path(*parts)).resolve()
    if target != repo_path and repo_path not in target.parents:
        raise ValueError(f"Context path escapes repository: {rel_cwd}")
    target.mkdir(parents=True, exist_ok=True)
    return target


def apply_mounts(app_id, app_cfg):
    repo_path = REPOS_DIR / app_id
    app_persist_root = PERSIST_DIR / app_id
    app_persist_root.mkdir(parents=True, exist_ok=True)

    for raw_rel in app_cfg.get("mounts", []):
        rel_path = raw_rel.strip().strip("/")
        parts = [p for p in Path(rel_path).parts if p not in ("", ".")]
        if not parts or ".." in parts:
            continue
        rel = Path(*parts)
        target = repo_path / rel
        backing = app_persist_root / rel

        if target.is_symlink():
            target.unlink()

        if backing.is_file():
            if target.exists():
                target.unlink()
        else:
            backing.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if target.is_dir():
                    if not any(backing.iterdir()):
                        shutil.copytree(target, backing, dirs_exist_ok=True)
                    shutil.rmtree(target)
                else:
                    backing.rmdir()
                    backing.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backing)
                    target.unlink()

        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(backing, target)


def remove_repo_tree(repo_path, mounts=None):
    if not repo_path.exists():
        return
    for raw_rel in mounts or []:
        rel_path = raw_rel.strip().strip("/")
        parts = [p for p in Path(rel_path).parts if p not in ("", ".")]
        if parts and ".." not in parts:
            link_target = repo_path / Path(*parts)
            if link_target.is_symlink():
                link_target.unlink()

    def _handle_remove_readonly(func, path, exc_info):
        try:
            os.chmod(path, 0o700)
        except Exception:
            pass
        func(path)

    shutil.rmtree(repo_path, onerror=_handle_remove_readonly)


def stop_app(app_id):
    with PROC_LOCK:
        entries = PROCESSES.pop(app_id, [])
    for item in entries:
        stop_ev = item.get("stop_event")
        if stop_ev is not None:
            stop_ev.set()
        proc = item.get("proc")
        if proc and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                proc.wait(timeout=5)
            except Exception:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    pass
        mfd = item.get("master_fd")
        if mfd is not None:
            item["master_fd"] = None
            try:
                os.close(mfd)
            except Exception:
                pass


def _normalize_pty_input(data):
    return data.replace("\r\n", "\n").replace("\r", "\n")


def _pump_pty_output(item, master_fd, log_path):
    try:
        with open(log_path, "ab", buffering=0) as lf:
            while True:
                r, _, _ = select.select([master_fd], [], [], 0.25)
                if master_fd in r:
                    try:
                        data = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    lf.write(data)
                else:
                    proc = item.get("proc")
                    if proc is not None and proc.poll() is not None:
                        while True:
                            r2, _, _ = select.select([master_fd], [], [], 0.05)
                            if master_fd not in r2:
                                break
                            try:
                                rem = os.read(master_fd, 4096)
                            except OSError:
                                rem = b""
                            if not rem:
                                break
                            lf.write(rem)
                        break
    except Exception:
        pass
    finally:
        if item.get("master_fd") == master_fd:
            item["master_fd"] = None
        try:
            os.close(master_fd)
        except Exception:
            pass


def deploy_app(app_id, rebuild=True):
    apps = load_apps()
    if app_id not in apps:
        raise KeyError(f"Unknown app: {app_id}")
    cfg = apps[app_id]
    stop_app(app_id)

    repo_path = REPOS_DIR / app_id
    build_log = app_build_log_path(app_id)

    with open(build_log, "a", encoding="utf-8") as log_file:
        log_file.write(f"\n=== {'DEPLOY (DEPTH 1)' if rebuild else 'START'} {app_id} ===\n")
        log_file.flush()

        if rebuild and repo_path.exists():
            remove_repo_tree(repo_path, cfg.get("mounts", []))

        if not (repo_path / ".git").exists():
            if repo_path.exists():
                remove_repo_tree(repo_path, cfg.get("mounts", []))
            cmd = ["git", "clone", "--depth", "1"]
            if cfg.get("branch"):
                cmd += ["--branch", cfg["branch"]]
            cmd += [cfg["repo_url"], str(repo_path)]
            subprocess.run(cmd, stdout=log_file, stderr=subprocess.STDOUT, check=True)
        else:
            branch = (cfg.get("branch") or "").strip()
            fetch_cmd = (
                ["git", "fetch", "--depth", "1", "origin", branch]
                if branch
                else ["git", "fetch", "--depth", "1", "origin"]
            )
            res = subprocess.run(
                fetch_cmd,
                cwd=repo_path,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            if res.returncode != 0 and branch:
                log_file.write(f"[warn] fetch {branch} failed, trying origin HEAD\n")
                log_file.flush()
                subprocess.run(
                    ["git", "fetch", "--depth", "1", "origin", "HEAD"],
                    cwd=repo_path,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    check=True,
                )
            subprocess.run(
                ["git", "reset", "--hard", "FETCH_HEAD"],
                cwd=repo_path,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                check=True,
            )

        apply_mounts(app_id, cfg)

        env = os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        for line in cfg.get("env", "").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()

        if cfg.get("build_cmd"):
            build_cmd = cfg["build_cmd"]
            node_modules = repo_path / "node_modules"
            if node_modules.exists() and "npm" in build_cmd:
                log_file.write("[info] removing stale node_modules before npm build\n")
                log_file.flush()
                remove_repo_tree(node_modules)
            subprocess.run(
                build_cmd,
                shell=True,
                cwd=repo_path,
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                check=True,
            )

        commands = normalize_commands(cfg.get("commands", []))
        if not commands:
            raise ValueError("No run commands configured.")

        stop_event = threading.Event()
        started = []
        for idx, entry in enumerate(commands, start=1):
            plog = proc_log_path(app_id, idx)
            started.append({
                "idx": idx,
                "cmd": entry["cmd"],
                "cwd": f"/{entry['cwd'].strip('/')}" if entry["cwd"].strip("/") else "/",
                "delay": entry["delay"],
                "proc": None,
                "master_fd": None,
                "log_path": plog,
                "waiting": False,
                "stop_event": stop_event,
            })
        with PROC_LOCK:
            PROCESSES[app_id] = started

        def launch_sequence():
            for idx, entry in enumerate(commands, start=1):
                if stop_event.is_set():
                    return
                item = started[idx - 1]
                plog = item["log_path"]
                delay = entry["delay"]

                if idx > 1 and delay > 0:
                    item["waiting"] = True
                    with open(plog, "a", encoding="utf-8") as pf:
                        pf.write(f"\r\n[wait] sleeping {delay:g}s before proc #{idx}\r\n")
                    if stop_event.wait(delay):
                        item["waiting"] = False
                        return
                    item["waiting"] = False

                if stop_event.is_set():
                    return

                cmd_str = entry["cmd"]
                work_dir = resolve_context_path(repo_path, entry["cwd"])
                disp_cwd = item["cwd"]

                with open(plog, "a", encoding="utf-8") as pf:
                    pf.write(f"\r\n=== [proc #{idx}] cwd={disp_cwd} -> {cmd_str} ===\r\n")

                master_fd, slave_fd = pty.openpty()
                try:
                    winsize = struct.pack("HHHH", 32, 120, 0, 0)
                    fcntl.ioctl(master_fd, termios.TIOCSWINSZ, winsize)
                    attrs = termios.tcgetattr(slave_fd)
                    attrs[0] |= termios.ICRNL
                    attrs[1] |= termios.OPOST | termios.ONLCR
                    termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
                except Exception:
                    pass

                try:
                    proc = subprocess.Popen(
                        cmd_str,
                        shell=True,
                        cwd=work_dir,
                        env=env,
                        stdin=slave_fd,
                        stdout=slave_fd,
                        stderr=slave_fd,
                        close_fds=True,
                        start_new_session=True,
                    )
                except Exception:
                    os.close(slave_fd)
                    os.close(master_fd)
                    raise
                finally:
                    try:
                        os.close(slave_fd)
                    except Exception:
                        pass

                item["master_fd"] = master_fd
                item["proc"] = proc
                threading.Thread(
                    target=_pump_pty_output,
                    args=(item, master_fd, plog),
                    daemon=True,
                ).start()

        threading.Thread(target=launch_sequence, daemon=True).start()


def autostart_apps():
    if not AUTOSTART_ENABLED:
        return
    apps = load_apps()
    for app_id, cfg in apps.items():
        if not normalize_commands(cfg.get("commands", [])):
            continue
        try:
            deploy_app(app_id, rebuild=False)
            print(f"[autostart] started {app_id}")
        except Exception as e:
            print(f"[autostart] failed for {app_id}: {e}")


def get_status(app_id):
    with PROC_LOCK:
        entries = list(PROCESSES.get(app_id, []))
    if not entries:
        return "STOPPED"
    parts = []
    running_count = 0
    waiting_count = 0
    for item in entries:
        idx = item["idx"]
        proc = item.get("proc")
        if proc is None:
            if item.get("waiting"):
                waiting_count += 1
                parts.append(f"#{idx}:WAIT({item.get('delay', 0):g}s)")
            else:
                parts.append(f"#{idx}:PENDING")
            continue
        code = proc.poll()
        if code is None:
            running_count += 1
            parts.append(f"#{idx}:PID {proc.pid}")
        else:
            parts.append(f"#{idx}:EXITED({code})")
    if running_count == len(entries):
        state = "RUNNING"
    elif waiting_count > 0 and running_count == 0:
        state = "WAITING"
    elif running_count > 0 or waiting_count > 0:
        state = "PARTIAL"
    else:
        state = "EXITED"
    return f"{state} ({', '.join(parts)})"


def _parse_proc_addr(hex_addr):
    ip_hex, port_hex = hex_addr.split(":")
    port = int(port_hex, 16)
    if len(ip_hex) == 8:
        raw = bytes.fromhex(ip_hex)
        ip = ".".join(str(b) for b in reversed(raw))
    else:
        ip = f"[{ip_hex}]"
    return ip, port


def _collect_managed_pids():
    pgids = {}
    root_pids = {}
    with PROC_LOCK:
        snapshot = {k: list(v) for k, v in PROCESSES.items()}
    for app_id, entries in snapshot.items():
        for item in entries:
            idx = item["idx"]
            proc = item.get("proc")
            if proc and proc.poll() is None:
                root_pids[proc.pid] = (app_id, idx)
                try:
                    pgids[os.getpgid(proc.pid)] = (app_id, idx)
                except Exception:
                    pass

    pid_map = dict(root_pids)
    if not pgids:
        return pid_map

    proc_dir = Path("/proc")
    if not proc_dir.exists():
        return pid_map

    for entry in proc_dir.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in pid_map:
            continue
        try:
            stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            rparen = stat_txt.rfind(")")
            fields = stat_txt[rparen + 2 :].split()
            pgrp = int(fields[2])
            if pgrp in pgids:
                pid_map[pid] = pgids[pgrp]
        except Exception:
            continue
    return pid_map


def get_managed_ports():
    pid_map = _collect_managed_pids()
    if not pid_map:
        return []

    inode_to_pid = {}
    for pid in pid_map:
        fd_dir = Path(f"/proc/{pid}/fd")
        try:
            for fd in fd_dir.iterdir():
                try:
                    link = os.readlink(fd)
                    if link.startswith("socket:[") and link.endswith("]"):
                        inode = link[8:-1]
                        inode_to_pid[inode] = pid
                except Exception:
                    continue
        except Exception:
            continue

    if not inode_to_pid:
        return []

    results = []
    sources = [
        ("tcp", Path("/proc/net/tcp")),
        ("tcp6", Path("/proc/net/tcp6")),
    ]
    for proto, p in sources:
        if not p.exists():
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[1:]
        except Exception:
            continue
        for line in lines:
            cols = line.split()
            if len(cols) < 10:
                continue
            state = cols[3]
            if state != "0A":
                continue
            inode = cols[9]
            if inode not in inode_to_pid:
                continue
            pid = inode_to_pid[inode]
            app_id, proc_idx = pid_map[pid]
            ip, port = _parse_proc_addr(cols[1])
            comm = ""
            try:
                comm = Path(f"/proc/{pid}/comm").read_text(encoding="utf-8", errors="replace").strip()
            except Exception:
                pass
            results.append({
                "app_id": app_id,
                "proc_idx": proc_idx,
                "pid": pid,
                "comm": comm,
                "proto": proto,
                "addr": f"{ip}:{port}",
                "port": port,
            })

    results.sort(key=lambda r: (r["app_id"], r["port"], r["pid"]))
    return results


def classify_preview(path):
    mime, _ = mimetypes.guess_type(path.name)
    mime = mime or ""
    ext = path.suffix.lower()
    if mime.startswith("image/"):
        return "image", mime
    if mime.startswith("video/"):
        return "video", mime
    if mime.startswith("audio/"):
        return "audio", mime
    if mime.startswith("text/") or ext in TEXT_EXTENSIONS:
        return "text", mime or "text/plain"
    return "none", mime or "application/octet-stream"


def parse_multipart_upload(headers, body):
    ctype = headers.get("Content-Type", "")
    if "multipart/form-data" not in ctype or "boundary=" not in ctype:
        raise ValueError("Expected multipart/form-data upload.")
    boundary = ctype.split("boundary=", 1)[1].strip().strip('"').encode("latin-1")
    delimiter = b"--" + boundary
    parts = body.split(delimiter)
    fields = {}
    files = []

    for part in parts[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if b"\r\n\r\n" not in part:
            continue
        raw_headers, content = part.split(b"\r\n\r\n", 1)
        header_text = raw_headers.decode("latin-1", errors="replace")
        disp = ""
        for line in header_text.splitlines():
            if line.lower().startswith("content-disposition:"):
                disp = line
                break
        name_match = None
        for token in disp.split(";"):
            token = token.strip()
            if token.startswith("name="):
                name_match = token[5:].strip('"')
                fields["__last_name"] = name_match
            elif token.startswith("filename="):
                filename = token[9:].strip('"')
                files.append((name_match or "file", filename, content))
                break
        else:
            if name_match:
                fields[name_match] = content.decode("utf-8", errors="replace")
    return fields, files


def nav(msg=""):
    notice = f"<p><b>Notice:</b> {esc(msg)}</p><hr>" if msg else ""
    logout_link = " | <a href='/logout'>Logout</a>" if PORTAL_PASSWORD else ""
    return (
        "<nav>"
        "<a href='/'>Apps</a> | "
        "<a href='/new'>New App</a> | "
        "<a href='/mounts'>Mounts</a> | "
        "<a href='/files'>File Browser</a> | "
        "<a href='/ports'>Ports</a> | "
        "<a href='/logs'>Logs</a> | "
        "<a href='/skins'>Skins</a> | "
        "<a href='/settings'>Settings</a> | "
        "<a href='/terminal'>Terminal</a>"
        f"{logout_link}"
        "</nav><hr>" + notice
    )


def skin_head_tags():
    active_id, has_css, has_js = get_active_skin_assets()
    qid = urllib.parse.quote(active_id)
    tags = []
    if has_css:
        tags.append(f"<link rel='stylesheet' href='/skin_asset?id={qid}&kind=css'>")
    if has_js:
        tags.append(f"<script defer src='/skin_asset?id={qid}&kind=js'></script>")
    return "".join(tags)


def page(title, body, msg="", head_extra=""):
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{esc(title)}</title>"
        + skin_head_tags()
        + head_extra
        + "</head><body>"
        f"<h1>{esc(title)}</h1>"
        + nav(msg)
        + body
        + "</body></html>"
    )


def render_settings(msg="", check_result=None):
    settings = load_settings()
    script_path = get_self_script_path()
    local_bytes = script_path.read_bytes() if script_path.is_file() else b""
    local_hash = sha256_bytes(local_bytes) if local_bytes else "n/a"

    status_html = (
        f"<p><b>Current script:</b> <code>{esc(script_path)}</code> "
        f"(<code>{esc(local_hash[:16])}...</code>, {len(local_bytes)} bytes)</p>"
    )

    if check_result is not None:
        if "error" in check_result:
            status_html += f"<p><b>Update check error:</b> {esc(check_result['error'])}</p>"
        else:
            avail = "<b>UPDATE AVAILABLE</b>" if check_result["update_available"] else "Up to date"
            status_html += (
                "<table border='1' cellpadding='6' cellspacing='0'>"
                f"<tr><th>Status</th><td>{avail} (checked {esc(check_result['checked_at'])})</td></tr>"
                f"<tr><th>Local SHA-256</th><td><code>{esc(check_result['local_hash'])}</code> ({check_result['local_lines']} lines)</td></tr>"
                f"<tr><th>Remote SHA-256</th><td><code>{esc(check_result['remote_hash'])}</code> ({check_result['remote_lines']} lines)</td></tr>"
                "</table><br>"
            )

    update_actions = (
        "<h2>Server Updates</h2>"
        + status_html
        + "<form method='post' action='/update_check' style='display:inline'>"
        "<button type='submit'>Check for updates</button></form> "
        "<form method='post' action='/update_apply' style='display:inline' "
        "onsubmit=\"return confirm('Run pre-update command, replace main.py, and run post-update command?');\">"
        "<button type='submit'>Apply update</button></form> "
        "<form method='post' action='/update_apply' style='display:inline' "
        "onsubmit=\"return confirm('Force re-download and re-run hooks even if hashes match?');\">"
        "<input type='hidden' name='force' value='1'>"
        "<button type='submit'>Force update</button></form> "
        "<form method='post' action='/update_restart' style='display:inline' "
        "onsubmit=\"return confirm('Restart the portal server process now?');\">"
        "<button type='submit'>Restart Server</button></form>"
    )

    settings_form = (
        "<hr><h2>Update Settings</h2>"
        "<form method='post' action='/settings_save'>"
        "<p>Update URL (raw <code>main.py</code>)<br>"
        f"<input name='update_url' size='70' required value='{esc(settings['update_url'])}'></p>"
        "<p>Pre-update command (runs before replacing <code>main.py</code>; abort on non-zero exit)<br>"
        f"<input name='pre_update_cmd' size='70' placeholder='e.g. git -C /opt/serv-core stash' value='{esc(settings['pre_update_cmd'])}'></p>"
        "<p>Post-update command (runs after replacing <code>main.py</code>)<br>"
        f"<input name='post_update_cmd' size='70' placeholder='e.g. systemctl restart serv-core' value='{esc(settings['post_update_cmd'])}'></p>"
        "<button type='submit'>Save Settings</button>"
        "</form>"
    )

    log_txt = read_update_log()
    log_html = (
        "<hr><h2>Last Update Log</h2>"
        f"<pre>{esc(log_txt or '(no update runs yet)')}</pre>"
    )

    return page("Settings", update_actions + settings_form + log_html, msg)


def render_login(msg=""):
    notice = f"<p><b>Notice:</b> {esc(msg)}</p><hr>" if msg else ""
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Login</title>"
        + skin_head_tags()
        + "</head><body>"
        "<h1>Portal Login</h1>"
        + notice
        + "<form method='post' action='/login'>"
        "<p>Password<br><input type='password' name='password' required autofocus></p>"
        "<button type='submit'>Unlock</button>"
        "</form></body></html>"
    )


def xterm_head():
    return (
        "<link rel='stylesheet' href='https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/css/xterm.css'>"
        "<script src='https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/lib/xterm.js'></script>"
        "<script src='https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0/lib/addon-fit.js'></script>"
    )


def render_skins(msg=""):
    skins, _ = list_installed_skins()
    rows = []
    for s in skins:
        status = "<b>ACTIVE</b>" if s["active"] else ""
        assets = ", ".join(
            k for k, ok in (("CSS", s["has_css"]), ("JS", s["has_js"])) if ok
        ) or "(none)"
        actions = []
        if not s["active"]:
            actions.append(
                "<form method='post' action='/skins_activate' style='display:inline'>"
                f"<input type='hidden' name='id' value='{esc(s['id'])}'>"
                "<button type='submit'>Activate</button></form>"
            )
        if not s["builtin"]:
            actions.append(
                "<form method='post' action='/skins_delete' style='display:inline'>"
                f"<input type='hidden' name='id' value='{esc(s['id'])}'>"
                "<button type='submit'>Uninstall</button></form>"
            )
        rows.append(
            "<tr>"
            f"<td><b>{esc(s['name'])}</b><br><small><code>{esc(s['id'])}</code> v{esc(s['version'])} by {esc(s['author'])}</small></td>"
            f"<td>{esc(s['description'])}</td>"
            f"<td>{assets}</td>"
            f"<td>{status}</td>"
            f"<td>{' '.join(actions) or '-'}</td>"
            "</tr>"
        )

    table = (
        "<table border='1' cellpadding='6' cellspacing='0'>"
        "<tr><th>Skin</th><th>Description</th><th>Assets</th><th>State</th><th>Actions</th></tr>"
        + ("".join(rows) if rows else "<tr><td colspan='5'>No skins installed.</td></tr>")
        + "</table>"
    )

    install_form = (
        "<hr><h2>Install Skin (.zip)</h2>"
        "<p>Archive should contain <code>skin.json</code> and/or <code>skin.css</code> "
        "(optional <code>skin.js</code>).</p>"
        "<form method='post' action='/skins_install' enctype='multipart/form-data'>"
        "<p>Custom Skin ID (optional)<br><input name='skin_id' placeholder='my-theme'></p>"
        "<p>Zip Archive<br><input type='file' name='file' accept='.zip' required></p>"
        "<button type='submit'>Install Skin</button>"
        "</form>"
    )

    return page("Skins", table + install_form, msg)


def render_home(msg=""):
    apps = load_apps()
    rows = []
    for app_id, cfg in apps.items():
        qid = urllib.parse.quote(app_id)
        rows.append(
            "<tr>"
            f"<td><a href='/app?id={qid}'><b>{esc(app_id)}</b></a><br><small>{esc(cfg['repo_url'])}</small></td>"
            f"<td>{esc(get_status(app_id))}</td>"
            "<td>"
            "<form method='post' action='/action' style='display:inline'>"
            f"<input type='hidden' name='id' value='{esc(app_id)}'>"
            "<button name='act' value='deploy'>Deploy</button> "
            "<button name='act' value='start'>Start</button> "
            "<button name='act' value='stop'>Stop</button>"
            "</form> "
            f"<a href='/edit?id={qid}'>Edit</a> | "
            f"<a href='/mounts?id={qid}'>Mounts</a> | "
            f"<a href='/files?id={qid}'>Files</a> | "
            f"<a href='/logs?id={qid}'>Logs</a>"
            "</td></tr>"
        )
    table = (
        "<table border='1' cellpadding='6' cellspacing='0'>"
        "<tr><th>App</th><th>Status</th><th>Actions</th></tr>"
        + ("".join(rows) if rows else "<tr><td colspan='3'>No apps yet. <a href='/new'>Create one</a>.</td></tr>")
        + "</table>"
    )
    return page("Apps", table, msg)


def render_form(app_id="", msg=""):
    apps = load_apps()
    cfg = apps.get(app_id, {})
    is_edit = bool(app_id)
    id_field = (
        f"<input type='hidden' name='id' value='{esc(app_id)}'><b>{esc(app_id)}</b>"
        if is_edit
        else "<input name='id' required placeholder='my-app'>"
    )
    commands = cfg.get("commands") or [{"cwd": "", "cmd": "", "delay": 0.0}]
    cmd_rows = []
    for entry in commands:
        delay_val = entry.get("delay", 0)
        cmd_rows.append(
            "<div class='cmd-row'>"
            "<button type='button' class='move-up' title='Move up'>up</button> "
            "<button type='button' class='move-down' title='Move down'>down</button> "
            f"<input name='cmd_cwd' size='18' placeholder='context path (e.g. api)' value='{esc(entry.get('cwd', ''))}'> "
            f"<input name='cmd_exec' size='36' required placeholder='command (e.g. node server.js)' value='{esc(entry.get('cmd', ''))}'> "
            f"<input name='cmd_delay' type='number' step='0.1' min='0' style='width:6em' placeholder='delay s' title='Seconds to wait before this command' value='{esc(delay_val)}'> "
            "<button type='button' class='remove-cmd'>x</button>"
            "</div>"
        )

    body = (
        "<form method='post' action='/save'>"
        f"<p>App ID<br>{id_field}</p>"
        f"<p>Git URL<br><input name='repo_url' size='50' required value='{esc(cfg.get('repo_url', ''))}'></p>"
        f"<p>Branch<br><input name='branch' value='{esc(cfg.get('branch', 'main'))}'></p>"
        f"<p>Build Command<br><input name='build_cmd' size='50' value='{esc(cfg.get('build_cmd', ''))}'></p>"
        "<p>Run Commands (up/down to reorder, context path, command, wait seconds before running) "
        "<button type='button' id='add-cmd'>+</button><br>"
        f"<div id='cmd-list'>{''.join(cmd_rows)}</div>"
        "</p>"
        f"<p>Mounts (comma-separated)<br><input name='mounts' size='50' value='{esc(', '.join(cfg.get('mounts', [])))}'></p>"
        f"<p>Env (KEY=VAL per line)<br><textarea name='env' rows='4' cols='50'>{esc(cfg.get('env', ''))}</textarea></p>"
        "<button type='submit' name='after' value='save'>Save</button> "
        "<button type='submit' name='after' value='deploy'>Save & Deploy</button>"
        "</form>"
        "<script>"
        "const cmdList = document.getElementById('cmd-list');"
        "function bindRow(row) {"
        "  const upBtn = row.querySelector('.move-up');"
        "  const downBtn = row.querySelector('.move-down');"
        "  const rmBtn = row.querySelector('.remove-cmd');"
        "  upBtn.onclick = () => {"
        "    const prev = row.previousElementSibling;"
        "    if (prev) cmdList.insertBefore(row, prev);"
        "  };"
        "  downBtn.onclick = () => {"
        "    const next = row.nextElementSibling;"
        "    if (next) cmdList.insertBefore(next, row);"
        "  };"
        "  rmBtn.onclick = () => {"
        "    if (cmdList.querySelectorAll('.cmd-row').length > 1) {"
        "      row.remove();"
        "    } else {"
        "      row.querySelectorAll('input').forEach(i => i.value = i.type === 'number' ? '0' : '');"
        "    }"
        "  };"
        "}"
        "cmdList.querySelectorAll('.cmd-row').forEach(bindRow);"
        "document.getElementById('add-cmd').onclick = () => {"
        "  const row = document.createElement('div');"
        "  row.className = 'cmd-row';"
        "  row.innerHTML = `<button type='button' class='move-up' title='Move up'>up</button> ` +"
        "                  `<button type='button' class='move-down' title='Move down'>down</button> ` +"
        "                  `<input name='cmd_cwd' size='18' placeholder='context path (e.g. worker)'> ` +"
        "                  `<input name='cmd_exec' size='36' required placeholder='command (e.g. node worker.js)'> ` +"
        "                  `<input name='cmd_delay' type='number' step='0.1' min='0' style='width:6em' value='0' title='Seconds to wait before this command'> ` +"
        "                  `<button type='button' class='remove-cmd'>x</button>`;"
        "  bindRow(row);"
        "  cmdList.appendChild(row);"
        "};"
        "</script>"
    )
    return page("Edit App" if is_edit else "New App", body, msg)


def render_app(app_id, msg=""):
    apps = load_apps()
    if app_id not in apps:
        return page("Not Found", "<p>App does not exist.</p>", msg)
    cfg = apps[app_id]
    qid = urllib.parse.quote(app_id)
    mounts = ", ".join(cfg.get("mounts", [])) or "(none)"

    cmd_items = []
    for idx, entry in enumerate(cfg.get("commands", []), start=1):
        ctx = f"/{entry['cwd'].strip('/')}" if entry.get("cwd", "").strip("/") else "/"
        delay = float(entry.get("delay", 0) or 0)
        wait_txt = f" (wait {delay:g}s before)" if idx > 1 and delay > 0 else ""
        cmd_items.append(
            f"<li>#{idx} <code>[{esc(ctx)}]</code> <code>{esc(entry.get('cmd', ''))}</code>{esc(wait_txt)} "
            f"(<a href='/logs?id={qid}&proc={idx}'>logs</a>)</li>"
        )
    cmds_html = f"<ol>{''.join(cmd_items)}</ol>" if cmd_items else "<p>(none)</p>"

    body = (
        f"<p><b>Status:</b> {esc(get_status(app_id))}</p>"
        f"<p><b>Repo:</b> {esc(cfg['repo_url'])} ({esc(cfg.get('branch', 'main'))}, depth 1)</p>"
        f"<p><b>Build:</b> <code>{esc(cfg.get('build_cmd', ''))}</code></p>"
        f"<p><b>Run Commands:</b></p>{cmds_html}"
        f"<p><b>Mounts:</b> <code>{esc(mounts)}</code></p>"
        "<form method='post' action='/action'>"
        f"<input type='hidden' name='id' value='{esc(app_id)}'>"
        "<button name='act' value='deploy'>Deploy</button> "
        "<button name='act' value='start'>Start</button> "
        "<button name='act' value='stop'>Stop</button> "
        "<button name='act' value='delete'>Delete</button>"
        "</form>"
        f"<p><a href='/edit?id={qid}'>Edit</a> | <a href='/mounts?id={qid}'>Mounts</a> | "
        f"<a href='/files?id={qid}'>Files</a> | <a href='/logs?id={qid}'>Logs</a></p>"
    )
    return page(f"App: {app_id}", body, msg)


def render_mounts(selected_id="", msg=""):
    apps = load_apps()
    if not apps:
        return page("Mounts", "<p>No apps configured.</p>", msg)
    app_id = selected_id if selected_id in apps else next(iter(apps))
    cfg = apps[app_id]
    links = " | ".join(
        f"<a href='/mounts?id={urllib.parse.quote(k)}'>{esc(k)}</a>" for k in apps
    )
    persist_root = PERSIST_DIR / app_id
    files = []
    if persist_root.exists():
        for p in sorted(persist_root.rglob("*")):
            if p.is_file():
                files.append(str(p.relative_to(persist_root)))
    listing = "<br>".join(esc(f) for f in files) or "(empty)"
    body = (
        f"<p>Apps: {links}</p>"
        f"<h2>{esc(app_id)}</h2>"
        "<form method='post' action='/save_mounts'>"
        f"<input type='hidden' name='id' value='{esc(app_id)}'>"
        "<p>Mounted paths (comma-separated, kept across rebuilds):<br>"
        f"<input name='mounts' size='60' value='{esc(', '.join(cfg.get('mounts', [])))}'></p>"
        "<button type='submit'>Save Mounts</button>"
        "</form>"
        f"<p><b>Stored files in</b> <code>{esc(persist_root)}</code>:<br><code>{listing}</code></p>"
    )
    return page("Persistent Mounts", body, msg)


def render_ports(msg=""):
    ports = get_managed_ports()
    rows = []
    for r in ports:
        qid = urllib.parse.quote(r["app_id"])
        rows.append(
            "<tr>"
            f"<td><a href='/app?id={qid}'><b>{esc(r['app_id'])}</b></a> (<a href='/logs?id={qid}&proc={r['proc_idx']}'>#{r['proc_idx']}</a>)</td>"
            f"<td>{esc(r['proto'])}</td>"
            f"<td><code>{esc(r['addr'])}</code></td>"
            f"<td><b>{r['port']}</b></td>"
            f"<td>{r['pid']}</td>"
            f"<td><code>{esc(r['comm'])}</code></td>"
            "</tr>"
        )
    table = (
        "<p><a href='/ports'>Refresh</a></p>"
        "<table border='1' cellpadding='6' cellspacing='0'>"
        "<tr><th>App / Proc</th><th>Proto</th><th>Address</th><th>Port</th><th>PID</th><th>Process</th></tr>"
        + ("".join(rows) if rows else "<tr><td colspan='6'>No listening ports detected for managed processes.</td></tr>")
        + "</table>"
    )
    return page("Ports", table, msg)


def render_files(selected_id="", rel_path="", preview_path="", msg=""):
    apps = load_apps()
    if not apps:
        return page("File Browser", "<p>No apps configured.</p>", msg)
    app_id = selected_id if selected_id in apps else next(iter(apps))
    qid = urllib.parse.quote(app_id)
    app_links = " | ".join(
        f"<a href='/files?id={urllib.parse.quote(k)}'>{esc(k)}</a>" for k in apps
    )

    try:
        target, clean_rel = resolve_mount_path(app_id, rel_path)
    except Exception as e:
        return page("File Browser", f"<p>Apps: {app_links}</p><p>Invalid path: {esc(e)}</p>", msg)

    if not target.exists():
        target.mkdir(parents=True, exist_ok=True)

    crumbs = [f"<a href='/files?id={qid}'>/</a>"]
    if clean_rel:
        acc = []
        for part in clean_rel.split("/"):
            acc.append(part)
            qacc = urllib.parse.quote("/".join(acc))
            crumbs.append(f"<a href='/files?id={qid}&path={qacc}'>{esc(part)}</a>")
    breadcrumb_html = "<p><b>Path:</b> " + " / ".join(crumbs) + "</p>"

    entries = []
    if clean_rel:
        parent_rel = "/".join(clean_rel.split("/")[:-1])
        qparent = urllib.parse.quote(parent_rel)
        entries.append(
            f"<tr><td><a href='/files?id={qid}&path={qparent}'>..</a></td><td>dir</td><td>-</td><td></td></tr>"
        )

    items = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    for item in items:
        item_rel = f"{clean_rel}/{item.name}" if clean_rel else item.name
        qitem = urllib.parse.quote(item_rel)
        qcur = urllib.parse.quote(clean_rel)
        if item.is_dir():
            name_cell = f"<a href='/files?id={qid}&path={qitem}'><b>{esc(item.name)}/</b></a>"
            kind_cell = "dir"
            size_cell = "-"
            actions = ""
        else:
            name_cell = f"<a href='/files?id={qid}&path={qcur}&preview={qitem}'>{esc(item.name)}</a>"
            kind_cell = "file"
            size_cell = str(item.stat().st_size)
            actions = f"<a href='/files_download?id={qid}&path={qitem}'>Download</a> | "

        rename_form = (
            "<form method='post' action='/files_rename' style='display:inline'>"
            f"<input type='hidden' name='id' value='{esc(app_id)}'>"
            f"<input type='hidden' name='path' value='{esc(clean_rel)}'>"
            f"<input type='hidden' name='old_name' value='{esc(item.name)}'>"
            f"<input name='new_name' size='16' placeholder='new name' required> "
            "<button type='submit'>Rename</button></form> "
        )
        delete_form = (
            "<form method='post' action='/files_delete' style='display:inline'>"
            f"<input type='hidden' name='id' value='{esc(app_id)}'>"
            f"<input type='hidden' name='path' value='{esc(clean_rel)}'>"
            f"<input type='hidden' name='name' value='{esc(item.name)}'>"
            "<button type='submit'>Delete</button></form>"
        )
        entries.append(
            f"<tr><td>{name_cell}</td><td>{kind_cell}</td><td>{size_cell}</td><td>{actions}{rename_form}{delete_form}</td></tr>"
        )

    table_html = (
        "<table border='1' cellpadding='6' cellspacing='0'>"
        "<tr><th>Name</th><th>Type</th><th>Size</th><th>Actions</th></tr>"
        + ("".join(entries) if entries else "<tr><td colspan='4'>(empty)</td></tr>")
        + "</table>"
    )

    forms_html = (
        "<hr>"
        "<form method='post' action='/files_mkdir' style='display:inline'>"
        f"<input type='hidden' name='id' value='{esc(app_id)}'>"
        f"<input type='hidden' name='path' value='{esc(clean_rel)}'>"
        "<input name='name' placeholder='new folder name' required> "
        "<button type='submit'>Create Folder</button></form> "
        "<form method='post' action='/files_mkfile' style='display:inline'>"
        f"<input type='hidden' name='id' value='{esc(app_id)}'>"
        f"<input type='hidden' name='path' value='{esc(clean_rel)}'>"
        "<input name='name' placeholder='new file name' required> "
        "<button type='submit'>Create File</button></form>"
        "<br><br>"
        "<form method='post' action='/files_upload' enctype='multipart/form-data'>"
        f"<input type='hidden' name='id' value='{esc(app_id)}'>"
        f"<input type='hidden' name='path' value='{esc(clean_rel)}'>"
        "<input type='file' name='file' required> "
        "<button type='submit'>Upload</button></form>"
    )

    preview_html = ""
    if preview_path:
        try:
            p_target, p_clean = resolve_mount_path(app_id, preview_path)
            if p_target.is_file():
                qp = urllib.parse.quote(p_clean)
                kind, _ = classify_preview(p_target)
                preview_html += f"<hr><h2>Preview: {esc(p_clean)}</h2>"
                if kind == "image":
                    preview_html += f"<img src='/files_raw?id={qid}&path={qp}' alt='{esc(p_target.name)}' style='max-width:100%'>"
                elif kind == "video":
                    preview_html += (
                        f"<video controls src='/files_raw?id={qid}&path={qp}' style='max-width:100%'></video>"
                    )
                elif kind == "audio":
                    preview_html += f"<audio controls src='/files_raw?id={qid}&path={qp}'></audio>"
                elif kind == "text":
                    size = p_target.stat().st_size
                    raw_bytes = p_target.read_bytes()[:MAX_TEXT_PREVIEW_BYTES]
                    text = raw_bytes.decode("utf-8", errors="replace")
                    trunc = (
                        f"<p><small>Showing first {MAX_TEXT_PREVIEW_BYTES} of {size} bytes.</small></p>"
                        if size > MAX_TEXT_PREVIEW_BYTES
                        else ""
                    )
                    preview_html += f"{trunc}<pre>{esc(text)}</pre>"
                else:
                    preview_html += "<p>No Preview Available</p>"
        except Exception as e:
            preview_html += f"<hr><p>Preview error: {esc(e)}</p>"

    body = f"<p>Apps: {app_links}</p>{breadcrumb_html}{table_html}{forms_html}{preview_html}"
    return page(f"File Browser: {app_id}", body, msg)


def render_logs(selected_id="", selected_proc="1", msg=""):
    apps = load_apps()
    links = " | ".join(
        f"<a href='/logs?id={urllib.parse.quote(k)}'>{esc(k)}</a>" for k in apps
    ) or "(none)"
    app_id = selected_id if selected_id in apps else (next(iter(apps)) if apps else "")
    if not app_id:
        return page("Logs", "<p>No apps yet.</p>", msg)

    cfg = apps[app_id]
    commands = cfg.get("commands", [])
    qid = urllib.parse.quote(app_id)

    proc_tabs = [f"<a href='/logs?id={qid}&proc=build'>Build / Git</a>"]
    for idx, entry in enumerate(commands, start=1):
        label = f"#{idx}: {entry.get('cmd', '')}"
        proc_tabs.append(f"<a href='/logs?id={qid}&proc={idx}'>{esc(label)}</a>")

    proc_key = (selected_proc or "").strip()
    if proc_key != "build":
        try:
            pnum = int(proc_key)
            if pnum < 1 or pnum > max(1, len(commands)):
                pnum = 1
        except ValueError:
            pnum = 1
        proc_key = str(pnum)

    is_interactive = proc_key != "build"
    sub_heading = (
        "Build / Git Log (read-only)"
        if not is_interactive
        else f"Process #{proc_key} (interactive PTY)"
    )

    body = (
        f"<p>Apps: {links}</p>"
        f"<p>Target: {' | '.join(proc_tabs)}</p>"
        f"<h2>{esc(app_id)}: {esc(sub_heading)}</h2>"
        "<p><label><input type='checkbox' id='autoscroll' checked> Auto-scroll</label> "
        "<button type='button' id='clear-btn'>Clear view</button> "
        + (
            "<button type='button' id='ctrlc-btn'>Send Ctrl+C</button> "
            "<label>Line ending: <select id='eol-mode'>"
            "<option value='lf'>LF (\\n)</option>"
            "<option value='crlf'>CRLF (\\r\\n)</option>"
            "</select></label>"
            if is_interactive
            else ""
        )
        + "</p>"
        "<div id='log-term'></div>"
        "<script>"
        f"const appId = {json.dumps(app_id)};"
        f"const procKey = {json.dumps(proc_key)};"
        f"const isInteractive = {json.dumps(is_interactive)};"
        "const term = new Terminal({ cursorBlink: isInteractive, disableStdin: !isInteractive, convertEol: false });"
        "const fitAddon = new FitAddon.FitAddon();"
        "term.loadAddon(fitAddon);"
        "term.open(document.getElementById('log-term'));"
        "fitAddon.fit();"
        "const autoScroll = document.getElementById('autoscroll');"
        "const eolSelect = document.getElementById('eol-mode');"
        "let offset = 0;"
        "function appendText(t) {"
        "  if (!t) return;"
        "  term.write(t, () => { if (autoScroll.checked) term.scrollToBottom(); });"
        "}"
        "function connectStream() {"
        "  const url = '/logs_stream?id=' + encodeURIComponent(appId) + '&proc=' + encodeURIComponent(procKey) + '&offset=' + offset;"
        "  const es = new EventSource(url);"
        "  es.onmessage = (ev) => {"
        "    const d = JSON.parse(ev.data);"
        "    offset = d.offset;"
        "    appendText(d.chunk);"
        "  };"
        "  es.onerror = () => { es.close(); setTimeout(connectStream, 1500); };"
        "}"
        "function sendInput(data, raw) {"
        "  if (!isInteractive) return;"
        "  let payload = data;"
        "  if (!raw && eolSelect && eolSelect.value === 'crlf') {"
        "    payload = payload.replace(/\\r?\\n|\\r/g, '\\r\\n');"
        "  }"
        "  fetch('/proc_input', {"
        "    method: 'POST',"
        "    headers: { 'Content-Type': 'application/json' },"
        "    body: JSON.stringify({ id: appId, proc: parseInt(procKey, 10), data: payload })"
        "  });"
        "}"
        "function sendResize() {"
        "  if (!isInteractive) return;"
        "  fetch('/proc_resize', {"
        "    method: 'POST',"
        "    headers: { 'Content-Type': 'application/json' },"
        "    body: JSON.stringify({ id: appId, proc: parseInt(procKey, 10), cols: term.cols, rows: term.rows })"
        "  });"
        "}"
        "if (isInteractive) {"
        "  term.onData((data) => sendInput(data, false));"
        "  term.onResize(sendResize);"
        "  const ctrlC = document.getElementById('ctrlc-btn');"
        "  if (ctrlC) ctrlC.onclick = () => sendInput('\\x03', true);"
        "  sendResize();"
        "}"
        "document.getElementById('clear-btn').onclick = () => { term.clear(); };"
        "window.addEventListener('resize', () => fitAddon.fit());"
        "connectStream();"
        "</script>"
    )
    return page("Logs", body, msg, head_extra=xterm_head())


def render_terminal(msg=""):
    body = (
        "<p>Host bash shell via PTY + WebSocket (<code>xterm.js</code>).</p>"
        "<div id='term'></div>"
        "<script>"
        "const term = new Terminal({ cursorBlink: true });"
        "const fitAddon = new FitAddon.FitAddon();"
        "term.loadAddon(fitAddon);"
        "term.open(document.getElementById('term'));"
        "fitAddon.fit();"
        "const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';"
        "const ws = new WebSocket(`${proto}//${location.host}/ws_term`);"
        "ws.binaryType = 'arraybuffer';"
        "function sendResize() {"
        "  if (ws.readyState === WebSocket.OPEN) {"
        "    ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));"
        "  }"
        "}"
        "ws.onopen = () => { sendResize(); };"
        "ws.onmessage = (ev) => {"
        "  if (ev.data instanceof ArrayBuffer) {"
        "    term.write(new Uint8Array(ev.data));"
        "  } else {"
        "    term.write(ev.data);"
        "  }"
        "};"
        "ws.onclose = () => term.write('\\r\\n[disconnected]\\r\\n');"
        "term.onData((data) => {"
        "  if (ws.readyState === WebSocket.OPEN) ws.send(data);"
        "});"
        "term.onResize(sendResize);"
        "window.addEventListener('resize', () => fitAddon.fit());"
        "</script>"
    )
    return page("Terminal", body, msg, head_extra=xterm_head())


# --- Minimal RFC 6455 WebSocket helpers (stdlib only) ---
def ws_send_frame(conn, payload, opcode=0x1):
    data = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
    length = len(data)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    conn.sendall(header + data)


def ws_recv_frame(conn):
    first = conn.recv(2)
    if len(first) < 2:
        return None, None
    b1, b2 = first[0], first[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        ext = conn.recv(2)
        if len(ext) < 2:
            return None, None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = conn.recv(8)
        if len(ext) < 8:
            return None, None
        length = struct.unpack("!Q", ext)[0]
    mask = conn.recv(4) if masked else b""
    if masked and len(mask) < 4:
        return None, None
    payload = bytearray()
    while len(payload) < length:
        chunk = conn.recv(length - len(payload))
        if not chunk:
            return None, None
        payload.extend(chunk)
    if masked:
        for i in range(length):
            payload[i] ^= mask[i % 4]
    return opcode, bytes(payload)


def handle_pty_websocket(conn, headers):
    key = headers.get("Sec-WebSocket-Key", "").strip()
    if not key:
        conn.close()
        return
    accept = base64.b64encode(
        hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
    ).decode("ascii")
    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    )
    conn.sendall(response.encode("ascii"))

    pid, master_fd = pty.fork()
    if pid == 0:
        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        os.chdir(str(BASE_DIR))
        shell = os.environ.get("SHELL") or "/bin/bash"
        if not os.path.exists(shell):
            shell = "/bin/sh"
        os.execvpe(shell, [shell, "-i"], env)

    stop_event = threading.Event()

    def pty_to_ws():
        try:
            while not stop_event.is_set():
                r, _, _ = select.select([master_fd], [], [], 0.2)
                if master_fd in r:
                    data = os.read(master_fd, 4096)
                    if not data:
                        break
                    ws_send_frame(conn, data, opcode=0x2)
        except Exception:
            pass
        finally:
            stop_event.set()
            try:
                ws_send_frame(conn, b"", opcode=0x8)
            except Exception:
                pass

    reader = threading.Thread(target=pty_to_ws, daemon=True)
    reader.start()

    try:
        while not stop_event.is_set():
            opcode, payload = ws_recv_frame(conn)
            if opcode is None or opcode == 0x8:
                break
            if opcode == 0x9:
                ws_send_frame(conn, payload, opcode=0xA)
                continue
            if opcode in (0x1, 0x2):
                text = payload.decode("utf-8", errors="replace")
                if text.startswith("{"):
                    try:
                        msg = json.loads(text)
                        if msg.get("type") == "resize":
                            rows = max(1, int(msg.get("rows", 24)))
                            cols = max(1, int(msg.get("cols", 80)))
                            winsize = struct.pack("HHHH", rows, cols, 0, 0)
                            fcntl.ioctl(master_fd, termios.TIOCSWINSZ, winsize)
                            continue
                    except Exception:
                        pass
                os.write(master_fd, payload)
    except Exception:
        pass
    finally:
        stop_event.set()
        try:
            os.close(master_fd)
        except Exception:
            pass
        try:
            os.kill(pid, signal.SIGHUP)
            os.waitpid(pid, os.WNOHANG)
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


class PortalHandler(BaseHTTPRequestHandler):
    def is_authenticated(self):
        if not PORTAL_PASSWORD:
            return True
        return verify_cookie_value(get_cookie_from_headers(self.headers))

    def send_html(self, content, status=200, extra_headers=None):
        data = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, status=200):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, location, extra_headers=None):
        self.send_response(303)
        self.send_header("Location", location)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()

    def serve_skin_asset(self, skin_id, kind):
        sid = sanitize_skin_id(skin_id)
        sdir = SKINS_DIR / sid
        if not sid or not sdir.is_dir():
            self.send_response(404)
            self.end_headers()
            return
        meta = dict(DEFAULT_SKIN_META)
        mpath = sdir / "skin.json"
        if mpath.is_file():
            try:
                loaded = json.loads(mpath.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    meta.update({k: v for k, v in loaded.items() if isinstance(v, str)})
            except Exception:
                pass
        if kind == "css":
            asset_path = _safe_skin_rel_asset(sdir, meta.get("css") or "skin.css")
            ctype = "text/css; charset=utf-8"
        elif kind == "js":
            asset_path = _safe_skin_rel_asset(sdir, meta.get("js") or "")
            ctype = "application/javascript; charset=utf-8"
        else:
            self.send_response(400)
            self.end_headers()
            return
        if not asset_path or not asset_path.is_file():
            self.send_response(404)
            self.end_headers()
            return
        data = asset_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def serve_file(self, app_id, rel_path, as_attachment=False):
        try:
            target, _ = resolve_mount_path(app_id, rel_path)
            if not target.is_file():
                self.send_html(page("404", "<p>File not found.</p>"), 404)
                return
        except Exception as e:
            self.send_html(page("400", f"<p>{esc(e)}</p>"), 400)
            return

        mime, _ = mimetypes.guess_type(target.name)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        if as_attachment:
            quoted = urllib.parse.quote(target.name)
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
        self.end_headers()
        self.wfile.write(data)

    def stream_logs(self, app_id, proc_key, start_offset):
        is_build = proc_key == "build"
        if is_build:
            log_path = app_build_log_path(app_id)
        else:
            try:
                pnum = max(1, int(proc_key or "1"))
            except ValueError:
                pnum = 1
            log_path = proc_log_path(app_id, pnum)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        def read_chunk(pos):
            if not log_path.exists():
                return "", pos
            size = log_path.stat().st_size
            if pos > size:
                pos = 0
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(pos)
                chunk = f.read()
                new_pos = f.tell()
            if chunk:
                chunk = LF_TO_CRLF_RE.sub("\r\n", chunk)
            return chunk, new_pos

        pos = start_offset
        initial, pos = read_chunk(pos)
        payload = json.dumps({"chunk": initial, "offset": pos})
        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
        self.wfile.flush()

        try:
            while True:
                time.sleep(0.25)
                if not log_path.exists():
                    continue
                size = log_path.stat().st_size
                if size < pos:
                    pos = 0
                if size > pos:
                    chunk, pos = read_chunk(pos)
                    payload = json.dumps({"chunk": chunk, "offset": pos})
                    self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                    self.wfile.flush()
                else:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        app_id = qs.get("id", [""])[0]
        msg = qs.get("msg", [""])[0]

        if parsed.path == "/login":
            self.send_html(render_login(msg))
            return

        if parsed.path == "/logout":
            raw_cookie = get_cookie_from_headers(self.headers)
            revoke_session_cookie(raw_cookie)
            self.redirect(
                "/login?msg=" + urllib.parse.quote("Logged out."),
                extra_headers={"Set-Cookie": f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"},
            )
            return

        if not self.is_authenticated():
            if parsed.path == "/ws_term":
                self.send_response(401)
                self.end_headers()
                return
            self.redirect("/login")
            return

        if parsed.path == "/ws_term" and self.headers.get("Upgrade", "").lower() == "websocket":
            conn = self.connection
            self.close_connection = True
            handle_pty_websocket(conn, self.headers)
            return

        if parsed.path == "/skin_asset":
            self.serve_skin_asset(qs.get("id", [""])[0], qs.get("kind", ["css"])[0])
        elif parsed.path == "/":
            self.send_html(render_home(msg))
        elif parsed.path == "/new":
            self.send_html(render_form("", msg))
        elif parsed.path == "/edit":
            self.send_html(render_form(app_id, msg))
        elif parsed.path == "/app":
            self.send_html(render_app(app_id, msg))
        elif parsed.path == "/mounts":
            self.send_html(render_mounts(app_id, msg))
        elif parsed.path == "/ports":
            self.send_html(render_ports(msg))
        elif parsed.path == "/skins":
            self.send_html(render_skins(msg))
        elif parsed.path == "/settings":
            self.send_html(render_settings(msg))
        elif parsed.path == "/files":
            rel_path = qs.get("path", [""])[0]
            preview = qs.get("preview", [""])[0]
            self.send_html(render_files(app_id, rel_path, preview, msg))
        elif parsed.path == "/files_raw":
            self.serve_file(app_id, qs.get("path", [""])[0], as_attachment=False)
        elif parsed.path == "/files_download":
            self.serve_file(app_id, qs.get("path", [""])[0], as_attachment=True)
        elif parsed.path == "/logs":
            proc_key = qs.get("proc", ["1"])[0]
            self.send_html(render_logs(app_id, proc_key, msg))
        elif parsed.path == "/logs_stream":
            proc_key = qs.get("proc", ["1"])[0]
            try:
                offset = max(0, int(qs.get("offset", ["0"])[0]))
            except ValueError:
                offset = 0
            self.stream_logs(app_id, proc_key, offset)
        elif parsed.path == "/terminal":
            self.send_html(render_terminal(msg))
        else:
            self.send_html(page("404", "<p>Not found.</p>"), 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length)

        if self.path == "/login":
            raw = raw_body.decode("utf-8", errors="replace")
            form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
            attempt = form.get("password", "")
            if PORTAL_PASSWORD and hmac.compare_digest(attempt, PORTAL_PASSWORD):
                cookie_val = create_session_cookie()
                self.redirect(
                    "/",
                    extra_headers={"Set-Cookie": f"{COOKIE_NAME}={cookie_val}; Path=/; HttpOnly; SameSite=Lax"},
                )
            else:
                self.send_html(render_login("Invalid password."), 401)
            return

        if not self.is_authenticated():
            if self.path in ("/proc_input", "/proc_resize"):
                self.send_json({"ok": False, "error": "unauthorized"}, 401)
                return
            self.redirect("/login")
            return

        if self.path == "/proc_input":
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                app_id = payload.get("id", "")
                proc_idx = int(payload.get("proc", 1))
                data = _normalize_pty_input(payload.get("data", ""))
                item = get_proc_entry(app_id, proc_idx)
                mfd = item.get("master_fd") if item else None
                proc = item.get("proc") if item else None
                if mfd is None or proc is None or proc.poll() is not None:
                    self.send_json({"ok": False, "error": "process not running"}, 409)
                    return
                os.write(mfd, data.encode("utf-8", errors="replace"))
                self.send_json({"ok": True})
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)}, 400)
            return

        if self.path == "/proc_resize":
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                app_id = payload.get("id", "")
                proc_idx = int(payload.get("proc", 1))
                cols = max(1, int(payload.get("cols", 120)))
                rows = max(1, int(payload.get("rows", 32)))
                item = get_proc_entry(app_id, proc_idx)
                mfd = item.get("master_fd") if item else None
                if mfd is not None:
                    winsize = struct.pack("HHHH", rows, cols, 0, 0)
                    fcntl.ioctl(mfd, termios.TIOCSWINSZ, winsize)
                self.send_json({"ok": True})
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)}, 400)
            return

        if self.path == "/skins_install":
            try:
                fields, files = parse_multipart_upload(self.headers, raw_body)
                preferred_id = fields.get("skin_id", "")
                if not files:
                    raise ValueError("No zip archive provided.")
                _, _, zip_bytes = files[0]
                sid = install_skin_from_zip(zip_bytes, preferred_id=preferred_id)
                msg = f"Installed skin '{sid}'."
            except Exception as e:
                msg = f"Skin install failed: {e}"
            self.redirect("/skins?msg=" + urllib.parse.quote(msg))
            return

        if self.path == "/files_upload":
            try:
                fields, files = parse_multipart_upload(self.headers, raw_body)
                app_id = fields.get("id", "")
                rel_path = fields.get("path", "")
                target_dir, clean_rel = resolve_mount_path(app_id, rel_path)
                target_dir.mkdir(parents=True, exist_ok=True)
                uploaded = 0
                for _, filename, content in files:
                    fname = safe_name(filename)
                    (target_dir / fname).write_bytes(content)
                    uploaded += 1
                msg = f"Uploaded {uploaded} file(s)."
            except Exception as e:
                app_id = ""
                clean_rel = ""
                msg = f"Upload failed: {e}"
            self.redirect(
                f"/files?id={urllib.parse.quote(app_id)}&path={urllib.parse.quote(clean_rel)}&msg={urllib.parse.quote(msg)}"
            )
            return

        raw = raw_body.decode("utf-8")
        multi_form = urllib.parse.parse_qs(raw, keep_blank_values=True)
        form = {k: v[0] for k, v in multi_form.items()}

        if self.path == "/settings_save":
            save_settings({
                "update_url": form.get("update_url", DEFAULT_UPDATE_URL),
                "pre_update_cmd": form.get("pre_update_cmd", ""),
                "post_update_cmd": form.get("post_update_cmd", ""),
            })
            self.redirect("/settings?msg=" + urllib.parse.quote("Settings saved."))
            return

        if self.path == "/update_check":
            try:
                res = check_for_updates()
                msg = "Update available." if res["update_available"] else "Server is already up to date."
                self.send_html(render_settings(msg, check_result=res))
            except Exception as e:
                self.send_html(render_settings(f"Check failed: {e}", check_result={"error": str(e)}))
            return

        if self.path == "/update_apply":
            force = form.get("force") == "1"
            try:
                _, msg, _ = apply_server_update(force=force)
            except Exception as e:
                msg = f"Update failed: {e}"
            self.redirect("/settings?msg=" + urllib.parse.quote(msg))
            return

        if self.path == "/update_restart":
            schedule_server_restart()
            self.redirect("/settings?msg=" + urllib.parse.quote("Restarting server..."))
            return

        if self.path == "/skins_activate":
            sid = sanitize_skin_id(form.get("id", ""))
            if sid and (SKINS_DIR / sid).is_dir():
                save_skins_state({"active": sid})
                msg = f"Activated skin '{sid}'."
            else:
                msg = "Unknown skin."
            self.redirect("/skins?msg=" + urllib.parse.quote(msg))
            return

        if self.path == "/skins_delete":
            sid = sanitize_skin_id(form.get("id", ""))
            if sid in BUILTIN_SKINS:
                msg = "Cannot uninstall built-in skins."
            elif sid and (SKINS_DIR / sid).is_dir():
                remove_repo_tree(SKINS_DIR / sid)
                state = load_skins_state()
                if state.get("active") == sid:
                    save_skins_state({"active": "light"})
                msg = f"Uninstalled skin '{sid}'."
            else:
                msg = "Unknown skin."
            self.redirect("/skins?msg=" + urllib.parse.quote(msg))
            return

        if self.path == "/save":
            app_id = "".join(c for c in form.get("id", "") if c.isalnum() or c in "-_")
            if not app_id:
                self.redirect("/new?msg=" + urllib.parse.quote("Invalid app ID."))
                return

            cwds = multi_form.get("cmd_cwd", [])
            execs = multi_form.get("cmd_exec", [])
            delays = multi_form.get("cmd_delay", [])
            commands = []
            for idx, cmd_val in enumerate(execs):
                c = cmd_val.strip()
                if c:
                    w = cwds[idx].strip() if idx < len(cwds) else ""
                    raw_delay = delays[idx] if idx < len(delays) else "0"
                    try:
                        d = max(0.0, float(raw_delay or 0))
                    except (TypeError, ValueError):
                        d = 0.0
                    commands.append({"cwd": w, "cmd": c, "delay": d})

            if not commands:
                self.redirect(
                    f"/{'edit?id=' + urllib.parse.quote(app_id) + '&' if app_id in load_apps() else 'new?'}"
                    "msg=" + urllib.parse.quote("At least one run command is required.")
                )
                return

            apps = load_apps()
            apps[app_id] = {
                "repo_url": form.get("repo_url", "").strip(),
                "branch": form.get("branch", "main").strip() or "main",
                "build_cmd": form.get("build_cmd", "").strip(),
                "commands": commands,
                "mounts": [m.strip() for m in form.get("mounts", "").split(",") if m.strip()],
                "env": form.get("env", ""),
            }
            save_apps(apps)
            if form.get("after") == "deploy":
                try:
                    deploy_app(app_id, rebuild=True)
                    msg = f"Saved and deployed {app_id}."
                except Exception as e:
                    msg = f"Saved {app_id}, deploy failed: {e}"
            else:
                msg = f"Saved {app_id}."
            self.redirect(f"/app?id={urllib.parse.quote(app_id)}&msg={urllib.parse.quote(msg)}")

        elif self.path == "/save_mounts":
            app_id = form.get("id", "")
            apps = load_apps()
            if app_id in apps:
                apps[app_id]["mounts"] = [m.strip() for m in form.get("mounts", "").split(",") if m.strip()]
                save_apps(apps)
                if (REPOS_DIR / app_id).exists():
                    apply_mounts(app_id, apps[app_id])
            self.redirect(f"/mounts?id={urllib.parse.quote(app_id)}&msg=" + urllib.parse.quote("Mounts updated."))

        elif self.path == "/files_mkdir":
            app_id = form.get("id", "")
            rel_path = form.get("path", "")
            try:
                target_dir, clean_rel = resolve_mount_path(app_id, rel_path)
                name = safe_name(form.get("name", ""))
                (target_dir / name).mkdir(parents=True, exist_ok=True)
                msg = f"Created folder {name}."
            except Exception as e:
                clean_rel = rel_path
                msg = f"Create folder failed: {e}"
            self.redirect(f"/files?id={urllib.parse.quote(app_id)}&path={urllib.parse.quote(clean_rel)}&msg={urllib.parse.quote(msg)}")

        elif self.path == "/files_mkfile":
            app_id = form.get("id", "")
            rel_path = form.get("path", "")
            try:
                target_dir, clean_rel = resolve_mount_path(app_id, rel_path)
                name = safe_name(form.get("name", ""))
                file_path = target_dir / name
                if not file_path.exists():
                    file_path.write_bytes(b"")
                msg = f"Created file {name}."
            except Exception as e:
                clean_rel = rel_path
                msg = f"Create file failed: {e}"
            self.redirect(f"/files?id={urllib.parse.quote(app_id)}&path={urllib.parse.quote(clean_rel)}&msg={urllib.parse.quote(msg)}")

        elif self.path == "/files_rename":
            app_id = form.get("id", "")
            rel_path = form.get("path", "")
            try:
                target_dir, clean_rel = resolve_mount_path(app_id, rel_path)
                old_name = safe_name(form.get("old_name", ""))
                new_name = safe_name(form.get("new_name", ""))
                src = target_dir / old_name
                dst = target_dir / new_name
                if not src.exists():
                    raise FileNotFoundError(old_name)
                src.rename(dst)
                msg = f"Renamed {old_name} to {new_name}."
            except Exception as e:
                clean_rel = rel_path
                msg = f"Rename failed: {e}"
            self.redirect(f"/files?id={urllib.parse.quote(app_id)}&path={urllib.parse.quote(clean_rel)}&msg={urllib.parse.quote(msg)}")

        elif self.path == "/files_delete":
            app_id = form.get("id", "")
            rel_path = form.get("path", "")
            try:
                target_dir, clean_rel = resolve_mount_path(app_id, rel_path)
                name = safe_name(form.get("name", ""))
                target = target_dir / name
                if target.is_dir():
                    remove_repo_tree(target)
                elif target.exists():
                    target.unlink()
                msg = f"Deleted {name}."
            except Exception as e:
                clean_rel = rel_path
                msg = f"Delete failed: {e}"
            self.redirect(f"/files?id={urllib.parse.quote(app_id)}&path={urllib.parse.quote(clean_rel)}&msg={urllib.parse.quote(msg)}")

        elif self.path == "/action":
            app_id = form.get("id", "")
            act = form.get("act", "")
            msg = ""
            try:
                if act == "deploy":
                    deploy_app(app_id, rebuild=True)
                    msg = f"Deployed {app_id} (depth 1 clone + mounts preserved)."
                elif act == "start":
                    deploy_app(app_id, rebuild=False)
                    msg = f"Started {app_id}."
                elif act == "stop":
                    stop_app(app_id)
                    msg = f"Stopped {app_id}."
                elif act == "delete":
                    stop_app(app_id)
                    apps = load_apps()
                    cfg = apps.pop(app_id, {})
                    save_apps(apps)
                    remove_repo_tree(REPOS_DIR / app_id, cfg.get("mounts", []))
                    self.redirect("/?msg=" + urllib.parse.quote(f"Deleted {app_id}."))
                    return
            except Exception as e:
                msg = f"{act} failed for {app_id}: {e}"
            self.redirect(f"/app?id={urllib.parse.quote(app_id)}&msg={urllib.parse.quote(msg)}")


if __name__ == "__main__":
    init_workspace()
    threading.Thread(target=autostart_apps, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), PortalHandler)
    print(f"Portal running at http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        for app_id in list(PROCESSES.keys()):
            stop_app(app_id)
        server.server_close()