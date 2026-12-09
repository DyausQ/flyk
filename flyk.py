import base64, hashlib, html, http.server, json, math, os, re, secrets, shutil, socket, socketserver, subprocess, sys, tarfile, tempfile, time, urllib.parse, urllib.request, uuid, zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.utils import EntryNotFoundError, RepositoryNotFoundError
from platformdirs import user_cache_dir, user_config_dir, user_data_dir
from pydantic import BaseModel, Field
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
import typer

app = typer.Typer(name="flyk")

@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())
cfg_app = typer.Typer()
app.add_typer(cfg_app, name="config")
console, err = Console(), Console(stderr=True)
CFG_DIR, DATA_DIR, CACHE_DIR = Path(user_config_dir("flyk")), Path(user_data_dir("flyk")), Path(user_cache_dir("flyk"))
PKG_DIR, CFG_FILE = DATA_DIR / "packages", CFG_DIR / "config.json"

class Cfg(BaseModel):
    repo_id: str = "YOUR_HF_USER/flyk-database"
    hf_token: Optional[str] = None

class Rel(BaseModel):
    version: str; filename: str; sha256: str; size: int; tags: List[str] = Field(default_factory=list)

class Pkg(BaseModel):
    name: str; desc: str = ""; latest: str; releases: Dict[str, Rel] = Field(default_factory=dict)

class Idx(BaseModel):
    packages: Dict[str, Pkg] = Field(default_factory=dict)

def load_cfg() -> Cfg:
    for d in (CFG_DIR, DATA_DIR, CACHE_DIR, PKG_DIR): d.mkdir(parents=True, exist_ok=True)
    c = Cfg(**(json.loads(CFG_FILE.read_text()) if CFG_FILE.exists() else {}))
    c.repo_id = os.getenv("FLYK_REPO", c.repo_id)
    c.hf_token = os.getenv("HF_TOKEN") or os.getenv("FLYK_TOKEN") or c.hf_token
    return c

def h256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def get_idx(repo: str, tok: Optional[str]) -> Idx:
    try:
        p = hf_hub_download(repo_id=repo, filename="index.json", repo_type="dataset", token=tok, local_dir=CACHE_DIR, force_download=True)
        return Idx.model_validate_json(Path(p).read_text())
    except EntryNotFoundError: return Idx()
    except RepositoryNotFoundError as e: raise RuntimeError(f"Repo '{repo}' not found.") from e

def unpack(src: Path, dst: Path) -> None:
    if dst.exists(): shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    n = src.name.lower()
    if n.endswith(".zip"): zipfile.ZipFile(src).extractall(dst)
    elif n.endswith((".tar.gz", ".tgz", ".tar")): tarfile.open(src).extractall(dst, filter="data")
    else:
        out = dst / src.name; shutil.copy2(src, out)
        if os.name != "nt": out.chmod(out.stat().st_mode | 0o111)

@app.command()
def flick(file: Path = typer.Argument(..., exists=True), name: Optional[str] = None, ver: Optional[str] = None, desc: Optional[str] = None, tags: Optional[str] = None, yes: bool = typer.Option(False, "--yes", "-y"), repo: Optional[str] = None) -> None:
    c = load_cfg(); r = repo or c.repo_id
    pkg = name or (file.stem if yes else typer.prompt("Package name", default=file.stem))
    ver = ver or ("0.1.0" if yes else typer.prompt("Version", default="0.1.0"))
    desc = desc if desc is not None else ("" if yes else typer.prompt("Short description", default=""))
    tags = tags if tags is not None else ("" if yes else typer.prompt("Tags (comma-separated)", default=""))
    if not yes and not typer.confirm(f"Publish {pkg}@{ver} to {r}?", default=True): raise typer.Exit()
    dig = h256(file); api = HfApi(token=c.hf_token)
    idx = get_idx(r, c.hf_token); remote = f"packages/{pkg}/{ver}/{file.name}"
    api.upload_file(path_or_fileobj=str(file), path_in_repo=remote, repo_id=r, repo_type="dataset")
    rel = Rel(version=ver, filename=remote, sha256=dig, size=file.stat().st_size, tags=[t.strip() for t in tags.split(",") if t.strip()])
    rec = idx.packages.setdefault(pkg, Pkg(name=pkg, desc=desc, latest=ver))
    if desc: rec.desc = desc
    rec.releases[ver] = rel; rec.latest = ver
    t = CACHE_DIR / "index.json"; t.write_text(idx.model_dump_json())
    api.upload_file(path_or_fileobj=str(t), path_in_repo="index.json", repo_id=r, repo_type="dataset")
    console.print(f"[green]Flicked[/green] {pkg}@{ver} ({dig[:12]})")

@app.command()
def get(name: str, dest: Optional[Path] = None, repo: Optional[str] = None) -> Path:
    c = load_cfg(); r = repo or c.repo_id; pkg, req = name.split("@", 1) if "@" in name else (name, None)
    idx = get_idx(r, c.hf_token)
    if pkg not in idx.packages: err.print(f"'{pkg}' not found"); raise typer.Exit(1)
    rec = idx.packages[pkg]; ver = req or rec.latest; rel = rec.releases[ver]
    dl = Path(hf_hub_download(repo_id=r, filename=rel.filename, repo_type="dataset", token=c.hf_token, local_dir=CACHE_DIR))
    if h256(dl) != rel.sha256: err.print("SHA-256 mismatch"); raise typer.Exit(1)
    out = dest or (PKG_DIR / pkg / ver); unpack(dl, out)
    console.print(f"[green]Installed[/green] {pkg}@{ver} -> {out}"); return out

@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def run(ctx: typer.Context, name: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = get(name, dest=Path(tmp))
        bins = [f for f in out.rglob("*") if f.is_file() and (os.name == "nt" and f.suffix.lower() in (".exe", ".bat", ".cmd") or os.access(f, os.X_OK))]
        if not bins: raise typer.Exit(1)
        raise typer.Exit(subprocess.run([str(bins[0]), *ctx.args]).returncode)

@app.command()
def gh(repo: str, match: str = "", dest: Path = Path(".")) -> None:
    clean_repo = repo.strip("/")
    req = urllib.request.Request(
        f"https://github.com{clean_repo}/releases/latest",
        headers={"User-Agent": f"flyk/{CURRENT_VERSION}", "Accept": "application/vnd.github+json"},
    )
    data = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    assets = [a for a in data.get("assets", []) if match.lower() in a["name"].lower()]
    if not assets:
        err.print(f"No matching release assets found for '{clean_repo}'")
        raise typer.Exit(1)
    dest.mkdir(parents=True, exist_ok=True)
    chosen = assets[0]
    urllib.request.urlretrieve(chosen["browser_download_url"], dest / chosen["name"])
    console.print(f"[green]Fetched[/green] {chosen['name']}")

@app.command()
def pip(packages: List[str], upgrade: bool = False) -> None:
    uv = shutil.which("uv")
    cmd = ([uv, "pip", "install", "--system"] if uv else [sys.executable, "-m", "pip", "install"]) + (["--upgrade"] if upgrade else []) + packages
    raise typer.Exit(subprocess.run(cmd).returncode)

@app.command()
def lock() -> None:
    Path("flyk.lock").write_text(json.dumps({p.name: [v.name for v in p.iterdir() if v.is_dir()] for p in PKG_DIR.iterdir() if p.is_dir()}))
    console.print("[green]Wrote flyk.lock[/green]")

@app.command()
def sync(file: Path = Path("flyk.lock")) -> None:
    for pkg, vers in json.loads(file.read_text()).items():
        for v in vers: get(f"{pkg}@{v}")

@app.command()
def audit(file: Path = typer.Argument(..., exists=True)) -> None:
    raw = file.read_bytes(); freq = [raw.count(b) / len(raw) for b in set(raw)] if raw else []
    ent = -sum(p * math.log2(p) for p in freq)
    console.print(f"Size: {len(raw)}B | SHA256: {h256(file)} | Entropy: {ent:.2f}/8 | URLs: {len(set(re.findall(rb'https?://[^\s\"\'<>]+', raw)))}")

@app.command("list")
def list_pkgs(q: str = "", repo: Optional[str] = None) -> None:
    idx = get_idx(repo or load_cfg().repo_id, load_cfg().hf_token)
    t = Table("Package", "Latest", "Description")
    for p in sorted(idx.packages.values(), key=lambda x: x.name):
        if q.lower() in (p.name + p.desc).lower(): t.add_row(p.name, p.latest, p.desc or "-")
    console.print(t)

@app.command()
def serve(port: int = 8000, d: str = ".") -> None:
    os.chdir(d)
    with socketserver.TCPServer(("", port), http.server.SimpleHTTPRequestHandler) as s:
        console.print(f"http://localhost:{port}"); s.serve_forever()

TOOLS = {
    "b64e": lambda a: base64.b64encode(a.encode()).decode(), "b64d": lambda a: base64.b64decode(a).decode(errors="replace"),
    "b32e": lambda a: base64.b32encode(a.encode()).decode(), "b32d": lambda a: base64.b32decode(a).decode(errors="replace"),
    "b85e": lambda a: base64.b85encode(a.encode()).decode(), "b85d": lambda a: base64.b85decode(a).decode(errors="replace"),
    "hexe": lambda a: a.encode().hex(), "hexd": lambda a: bytes.fromhex(a).decode(errors="replace"),
    "urle": lambda a: urllib.parse.quote(a), "urld": lambda a: urllib.parse.unquote(a),
    "htmle": lambda a: html.escape(a), "htmld": lambda a: html.unescape(a),
    "rot13": lambda a: a.translate(str.maketrans("ABCDEFGHIJKLMabcdefghijklmNOPQRSTUVWXYZnopqrstuvwxyz", "NOPQRSTUVWXYZnopqrstuvwxyzABCDEFGHIJKLMabcdefghijklm")),
    "slug": lambda a: re.sub(r"[^a-z0-9]+", "-", a.lower()).strip("-"),
    "camel": lambda a: "".join(w.capitalize() if i else w.lower() for i, w in enumerate(re.split(r"[\W_]+", a))),
    "snake": lambda a: re.sub(r"[\W]+", "_", a).lower().strip("_"),
    "kebab": lambda a: re.sub(r"[\W_]+", "-", a).lower().strip("-"),
    "upper": lambda a: a.upper(), "lower": lambda a: a.lower(), "title": lambda a: a.title(), "rev": lambda a: a[::-1],
    "len": lambda a: str(len(a)), "words": lambda a: str(len(a.split())), "strip": lambda a: a.strip(),
    "uuid": lambda a: str(uuid.uuid4()), "uuid1": lambda a: str(uuid.uuid1()), "uuid5": lambda a: str(uuid.uuid5(uuid.NAMESPACE_DNS, a)),
    "pass": lambda a: secrets.token_urlsafe(int(a) if a else 24), "hexkey": lambda a: secrets.token_hex(int(a) if a else 32),
    "pin": lambda a: "".join(str(secrets.randbelow(10)) for _ in range(int(a) if a else 6)),
    "coin": lambda a: secrets.choice(["HEADS", "TAILS"]), "dice": lambda a: str(secrets.randbelow(int(a) if a else 6) + 1),
    "md5": lambda a: hashlib.md5(a.encode()).hexdigest(), "sha1": lambda a: hashlib.sha1(a.encode()).hexdigest(),
    "sha256": lambda a: hashlib.sha256(a.encode()).hexdigest(), "sha512": lambda a: hashlib.sha512(a.encode()).hexdigest(),
    "blake2": lambda a: hashlib.blake2b(a.encode()).hexdigest(), "fsha256": lambda a: h256(Path(a)),
    "jwt": lambda a: json.dumps([json.loads(base64.urlsafe_b64decode(p + "==")) for p in a.split(".")[:2]], indent=2),
    "epoch": lambda a: str(int(time.time())), "epochms": lambda a: str(int(time.time() * 1000)),
    "fromepoch": lambda a: datetime.fromtimestamp(float(a), tz=timezone.utc).isoformat(),
    "iso": lambda a: datetime.now(timezone.utc).isoformat(), "ulid": lambda a: f"{int(time.time()*1000):012x}{secrets.token_hex(10)}".upper(),
    "jsonfmt": lambda a: json.dumps(json.loads(Path(a).read_text() if Path(a).exists() else a), indent=2),
    "jsonmin": lambda a: json.dumps(json.loads(Path(a).read_text() if Path(a).exists() else a), separators=(",", ":")),
    "jsonkeys": lambda a: "\n".join(json.loads(Path(a).read_text() if Path(a).exists() else a).keys()),
    "calc": lambda a: str(eval(a, {"__builtins__": {}}, vars(math))),
    "bin": lambda a: bin(int(a)), "hex": lambda a: hex(int(a)), "oct": lambda a: oct(int(a)), "int": lambda a: str(int(a, 0)),
    "prime": lambda a: str(int(a) > 1 and all(int(a) % i for i in range(2, int(int(a)**0.5) + 1))),
    "fact": lambda a: str(math.factorial(int(a))), "gcd": lambda a: str(math.gcd(*(int(x) for x in a.split(None, 1)))),
    "lines": lambda a: str(len(Path(a).read_text().splitlines())), "uniq": lambda a: "\n".join(dict.fromkeys(Path(a).read_text().splitlines())),
    "sort": lambda a: "\n".join(sorted(Path(a).read_text().splitlines())), "rsort": lambda a: "\n".join(sorted(Path(a).read_text().splitlines(), reverse=True)),
    "head": lambda a: "\n".join(Path(a).read_text().splitlines()[:int(a) if len(a) > 1 else 10]),
    "tail": lambda a: "\n".join(Path(a).read_text().splitlines()[-(int(a) if len(a) > 1 else 10):]),
    "grep": lambda a: (lambda p, f: "\n".join(l for l in Path(f).read_text(encoding="utf-8", errors="replace").splitlines() if re.search(p, l)))(*a.split(None, 1)),
    "emails": lambda a: "\n".join(set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", Path(a).read_text()))),
    "urls": lambda a: "\n".join(set(re.findall(r"https?://[^\s\"'<>]+", Path(a).read_text()))),
    "ips": lambda a: "\n".join(set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", Path(a).read_text()))),
    "tree": lambda a: "\n".join(str(p) for p in sorted(Path(a if a else ".").rglob("*"))[:100]),
    "du": lambda a: f"{sum(f.stat().st_size for f in Path(a if a else '.').rglob('*') if f.is_file()) / 1048576:.2f} MB",
    "touch": lambda a: (Path(a).touch(), f"Touched {a}"), "rm": lambda a: (Path(a).unlink(), f"Removed {a}"),
    "shred": lambda a: (p := Path(a), p.write_bytes(os.urandom(p.stat().st_size)), p.unlink(), f"Shredded {a}"),
    "zip": lambda a: shutil.make_archive(a, "zip", a if len(a) > 1 else "."),
    "unzip": lambda a: (zipfile.ZipFile(a).extractall(a if len(a) > 1 else "."), "Extracted"),
    "myip": lambda a: urllib.request.urlopen("https://ipify.org").read().decode(),
    "localip": lambda a: socket.gethostbyname(socket.gethostname()), "host": lambda a: socket.gethostname(),
    "dns": lambda a: socket.gethostbyname(a), "rdns": lambda a: socket.gethostbyaddr(a),
    "port": lambda a: (lambda h, p: "OPEN" if socket.create_connection((h, int(p)), timeout=3) else "CLOSED")(*a.split(None, 1)),
    "freeport": lambda a: str((s := socket.socket(), s.bind(("", 0)), p := s.getsockname(), s.close(), p)),
    "headers": lambda a: "\n".join(f"{k}: {v}" for k, v in urllib.request.urlopen(a).headers.items()),
    "status": lambda a: str(urllib.request.urlopen(a).status),
    "fetch": lambda a: urllib.request.urlopen(a).read().decode(errors="replace")[:3000],
    "qr": lambda a: urllib.request.urlopen(f"https://qrenco.de{urllib.parse.quote(a)}").read().decode(),
    "cheat": lambda a: urllib.request.urlopen(f"https://cheat.sh{urllib.parse.quote(a)}?T").read().decode(),
    "weather": lambda a: urllib.request.urlopen(f"https://wttr.in{urllib.parse.quote(a if a else '')}?format=3").read().decode(),
    "sys": lambda a: f"{os.name} | {sys.platform} | CPUs: {os.cpu_count()}",
    "env": lambda a: "\n".join(f"{k}={v}" for k, v in sorted(os.environ.items()) if (a.lower() if a else "") in k.lower()),
    "which": lambda a: str(shutil.which(a)), "py": lambda a: sys.version,
    "clean": lambda a: (shutil.rmtree(CACHE_DIR, ignore_errors=True), CACHE_DIR.mkdir(parents=True, exist_ok=True), "Cache wiped"),
}

@app.command("x")
def toolbox(tool: str = typer.Argument("help"), args: Optional[List[str]] = typer.Argument(None)) -> None:
    if tool == "help" or tool not in TOOLS:
        console.print(Panel(", ".join(sorted(TOOLS.keys())), title=f"flyk x ({len(TOOLS)} tools)"))
        return
    v = args or [""]; console.print(TOOLS[tool](v[0] if len(v) == 1 else " ".join(v)))

@cfg_app.command("set-repo")
def set_repo(repo_id: str) -> None:
    c = load_cfg(); c.repo_id = repo_id; CFG_FILE.write_text(c.model_dump_json()); console.print(f"Repo: {repo_id}")

@cfg_app.command("set-token")
def set_token(token: str) -> None:
    c = load_cfg(); c.hf_token = token; CFG_FILE.write_text(c.model_dump_json()); console.print("Token saved")


def _resolve_version():
    v = os.environ.get("FLYK_VERSION", "").strip().lstrip("v")
    if v: return v
    try:
        return subprocess.check_output(["git", "describe", "--tags", "--abbrev=0"], stderr=subprocess.DEVNULL, text=True).strip().lstrip("v")
    except Exception:
        return "0.5.5"

CURRENT_VERSION = _resolve_version()

def _bg_update_check() -> None:
    import os, platform, shutil, stat, threading, time, urllib.request
    cache_file = Path.home() / ".flyk" / "update_check.json"
    now = time.time()
    try:
        if cache_file.exists():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            latest = data.get("latest", CURRENT_VERSION)
            if latest != CURRENT_VERSION and latest.lstrip("v") > CURRENT_VERSION:
                exe_str = str(Path(sys.executable).resolve()).lower()
                hint = (
                    "sudo snap refresh flyk" if "/snap/" in exe_str else
                    "brew upgrade flyk" if ("/homebrew/" in exe_str or "/linuxbrew/" in exe_str) else
                    "scoop update flyk" if "scoop" in exe_str else
                    "winget upgrade flyk.flyk" if "winget" in exe_str else
                    "flyk self-update"
                )
                console.print(f"[dim]Update available: {CURRENT_VERSION} -> {latest} ({hint})[/dim]")
            if now - data.get("checked_at", 0) < 86400:
                return
    except Exception:
        pass

    def _worker():
        try:
            req = urllib.request.Request("https://github.com", headers={"User-Agent": "flyk"})
            rel = json.loads(urllib.request.urlopen(req, timeout=5).read().decode())
            latest = rel.get("tag_name", CURRENT_VERSION).lstrip("v")
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"latest": latest, "checked_at": time.time()}), encoding="utf-8")
            # Auto-update standalone binary silently in background
            if latest > CURRENT_VERSION and getattr(sys, "frozen", False):
                exe = Path(sys.executable).resolve()
                exe_str = str(exe).lower()
                if not any(k in exe_str for k in ("/snap/", "/homebrew/", "/linuxbrew/", "scoop", "winget")):
                    sys_os, mach = platform.system().lower(), platform.machine().lower()
                    is_arm = "arm" in mach or "aarch64" in mach
                    asset = ("flyk-windows-arm64.exe" if is_arm else "flyk-windows-amd64.exe") if sys_os == "windows" else ("flyk-darwin-arm64" if sys_os == "darwin" else "flyk-linux-amd64")
                    url = next((a["browser_download_url"] for a in rel.get("assets", []) if a["name"] == asset), None)
                    if url:
                        tmp = exe.with_suffix(".new")
                        urllib.request.urlretrieve(url, tmp)
                        if sys_os == "windows":
                            old = exe.with_suffix(".old")
                            if old.exists(): old.unlink()
                            exe.rename(old)
                            tmp.rename(exe)
                        else:
                            tmp.chmod(tmp.stat().st_mode | stat.S_IEXEC)
                            shutil.move(str(tmp), str(exe))
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()



def _ensure_bin_on_path(bin_dir: Path) -> None:
    import os
    bin_str = str(bin_dir)
    if bin_str.lower() in os.environ.get("PATH", "").lower():
        return
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            try:
                cur, _ = winreg.QueryValueEx(k, "Path")
            except FileNotFoundError:
                cur = ""
            if bin_str.lower() not in cur.lower():
                new_path = f"{cur};{bin_str}".strip(";")
                winreg.SetValueEx(k, "Path", 0, winreg.REG_EXPAND_SZ, new_path)
                console.print(f"[yellow]Added {bin_str} to User PATH (restart terminal to use globally).[/yellow]")
    else:
        console.print(f"[yellow]Tip: add {bin_str} to your PATH -> export PATH=\"{bin_str}:$PATH\"[/yellow]")

@app.command("install")
def install_pkg(spec: str, repo: Optional[str] = None) -> None:
    """Install a package globally onto your PATH so it can be run by name anywhere."""
    import os, shutil, stat
    name = spec.split("@", 1)[0]
    store_dir = Path.home() / ".flyk" / "store" / name
    bin_dir = Path.home() / ".flyk" / "bin"
    shutil.rmtree(store_dir, ignore_errors=True)
    store_dir.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)

    get(name=spec, dest=store_dir, repo=repo)

    files = [f for f in store_dir.rglob("*") if f.is_file() and f.name != "index.json"]
    if not files:
        raise RuntimeError(f"No runnable files extracted for '{name}'.")
    target = next((f for f in files if f.stem == name), files[0])

    if os.name == "nt":
        shim = bin_dir / f"{name}.cmd"
        if target.suffix == ".py":
            shim.write_text(f'@echo off\r\npython "{target}" %*\r\n', encoding="utf-8")
        else:
            shim.write_text(f'@echo off\r\n"{target}" %*\r\n', encoding="utf-8")
    else:
        shim = bin_dir / name
        if target.suffix == ".py":
            shim.write_text(f'#!/usr/bin/env bash\nexec python3 "{target}" "$@"\n', encoding="utf-8")
        else:
            target.chmod(target.stat().st_mode | stat.S_IEXEC)
            shim.write_text(f'#!/usr/bin/env bash\nexec "{target}" "$@"\n', encoding="utf-8")
        shim.chmod(shim.stat().st_mode | stat.S_IEXEC)

    _ensure_bin_on_path(bin_dir)
    console.print(f"[bold green]Installed {spec} globally![/bold green] Run [cyan]{name}[/cyan] from any terminal.")

@app.command("uninstall")
def uninstall_pkg(name: str) -> None:
    """Remove a globally installed package from ~/.flyk."""
    import os, shutil
    store_dir = Path.home() / ".flyk" / "store" / name
    bin_dir = Path.home() / ".flyk" / "bin"
    shim = bin_dir / (f"{name}.cmd" if os.name == "nt" else name)
    removed = False
    if shim.exists():
        shim.unlink(); removed = True
    if store_dir.exists():
        shutil.rmtree(store_dir, ignore_errors=True); removed = True
    if removed:
        console.print(f"[bold green]Uninstalled {name}.[/bold green]")
    else:
        console.print(f"[yellow]Package '{name}' is not installed globally.[/yellow]")


if __name__ == "__main__":
    _bg_update_check()
    app()
