# flyk

> Pronounced **"flick"** â€” A lightweight, cross-platform package manager backed by **Hugging Face**, **PyPI**, and **GitHub Releases**, packed with **90+ built-in developer micro-tools** in a single binary.

---

## Installation

### Windows (`winget`)
```powershell
winget install flyk.flyk
```

### macOS (`Homebrew`)
```bash
brew install DyausQ/tap/flyk
```

### From Source (Python 3.10+)
```bash
pip install git+https://github.com
```

---

## Quick Start

### 1. Connect Your Hugging Face Registry
Create a public dataset on [Hugging Face](https://huggingface.co) to act as your personal or team package database:
```bash
flyk config set-repo your-org/flyk-database
flyk config set-token hf_your_write_token
```

### 2. Publish & Install Packages
```bash
# Publish a file or archive with automatic SHA-256 tracking
flyk flick ./my-tool.zip --name my-tool --ver 1.0.0 --desc "Fast CLI utility" --tags "cli,tools"

# List or search available packages
flyk list
flyk list cli

# Download, verify SHA-256, and extract
flyk get my-tool@1.0.0

# Ephemeral sandbox: download, verify, run, and auto-wipe after exit
flyk run my-tool --help
```

### 3. Multi-Source Fetching & Lockfiles
```bash
# Install PyPI packages (automatically uses uv if installed)
flyk pip requests rich

# Grab the latest release asset directly from any GitHub repo
flyk gh BurntSushi/ripgrep windows

# Snapshot & restore reproducible environments
flyk lock
flyk sync
```

### 4. Binary Forensics & Local Server
```bash
# Check SHA-256, Shannon entropy (packer/encryption detection), and embedded URLs
flyk audit ./app.exe

# Start an instant local HTTP file server
flyk serve 8080
```

---

## Built-In 90+ Developer Micro-Tools (`flyk x`)

Run `flyk x help` to list every built-in zero-dependency utility:

| Category | Example Commands |
| :--- | :--- |
| **Encoding & Text** | `b64e`, `b64d`, `b32e`, `b85e`, `hexe`, `hexd`, `urle`, `urld`, `htmle`, `rot13`, `slug`, `camel`, `snake`, `kebab` |
| **Crypto, IDs & Tokens** | `uuid`, `uuid1`, `uuid5`, `ulid`, `pass`, `hexkey`, `pin`, `md5`, `sha1`, `sha256`, `sha512`, `blake2`, `jwt`, `epoch`, `iso` |
| **JSON, Files & Math** | `jsonfmt`, `jsonmin`, `jsonkeys`, `calc`, `bin`, `hex`, `prime`, `lines`, `uniq`, `sort`, `grep`, `emails`, `urls`, `ips`, `tree`, `du`, `shred` |
| **Network & System** | `myip`, `localip`, `dns`, `rdns`, `port`, `freeport`, `headers`, `status`, `fetch`, `qr`, `cheat`, `weather`, `sys`, `env`, `which`, `clean` |

### Examples
```bash
flyk x jwt eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyIjoiZmx5ayJ9.sig
flyk x qr "https://github.com"
flyk x myip
flyk x jsonfmt ./data.json
```

---

## License

MIT