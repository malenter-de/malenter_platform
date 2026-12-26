// A stand-in for lftp that acts on a real folder and fails where it is told to.

import { chmod, mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

export async function createStatefulFakeLftp(binDir, remoteDir, stateFile) {
	await mkdir(binDir, { recursive: true });
	const fakeLftp = `#!/usr/bin/env bash
set -euo pipefail
python3 - "${remoteDir}" "${stateFile}" "$@" <<'PY'
import json, os, re, shlex, shutil, sys
from pathlib import Path

remote_dir, state_file = Path(sys.argv[1]), Path(sys.argv[2])
argv = sys.argv[3:]
cfg = json.loads(state_file.read_text(encoding="utf-8"))
cmd_arg = argv[argv.index("-e") + 1] if "-e" in argv else ""

def run_cmd(line):
    line = line.strip()
    if not line or line.startswith("#") or line.startswith("set ") or line == "bye":
        return
    if line.startswith("echo "):
        print(line[5:])
        return
    if line == "cls -1":
        for p in sorted(remote_dir.iterdir(), key=lambda x: x.name):
            if cfg.get("list_dotfiles") or not p.name.startswith("."):
                print(p.name + ("/" if p.is_dir() else ""))
        return
    if line == "cls -1a":
        for p in sorted(remote_dir.iterdir(), key=lambda x: x.name):
            print(p.name + ("/" if p.is_dir() else ""))
        return
    m_get = re.match(r"^get\\s+\\./([^\\s']+)\\s+-o\\s+'([^']+)'$", line)
    if m_get:
        name, out_path = m_get.group(1), Path(m_get.group(2))
        if name == ".portal-id" and cfg.get("fail_portal_id_get"):
            print("get: Access failed: 421 Timeout", file=sys.stderr)
            sys.exit(1)
        src = remote_dir / name
        if not src.is_file():
            sys.exit(1)
        shutil.copy2(src, out_path)
        return
    m_put = re.match(r"^put\\s+'([^']+)'\\s+-o\\s+'\\./([^']+)'$", line)
    if m_put:
        src, dst = Path(m_put.group(1)), remote_dir / m_put.group(2)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return
    m_rm = re.match(r"^rm(?:\\s+-f)?\\s+'\\./([^']+)'$", line)
    if m_rm:
        target = remote_dir / m_rm.group(1)
        if target.exists():
            target.unlink()
        elif " -f " not in line:
            sys.exit(1)
        return
    m_mkdir = re.match(r"^mkdir(?:\\s+-p)?\\s+'\\./([^']+)'$", line)
    if m_mkdir:
        (remote_dir / m_mkdir.group(1)).mkdir(parents=True, exist_ok=True)
        return
    if line.startswith("mirror "):
        parts = shlex.split(line)
        src = Path(parts[-2])
        dst_rel = parts[-1].lstrip("./").rstrip("/")
        dst = remote_dir / dst_rel if dst_rel else remote_dir
        dst.mkdir(parents=True, exist_ok=True)
        if "--delete" in parts and not dst_rel:
            keep = set(os.listdir(src)) | {"_astro", ".deploy-manifest.json"}
            for p in list(dst.iterdir()):
                if p.name not in keep:
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
        for root, _, files in os.walk(src):
            rel_root = Path(root).relative_to(src)
            for fname in files:
                rel_file = rel_root / fname
                if not dst_rel and (rel_file.parts[0] == "_astro" or str(rel_file) == ".htaccess"):
                    continue
                target = dst / rel_file
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(Path(root) / fname, target)
        if cfg.get("abort_after_astro") and dst_rel == "_astro":
            print("mirror: connection dropped after _astro", file=sys.stderr)
            sys.exit(1)
        return
    m_src = re.match(r"^source\\s+'([^']+)'$", line)
    if m_src:
        if cfg.get("abort_before_plan"):
            print("connect: timed out", file=sys.stderr)
            sys.exit(1)
        for script_line in Path(m_src.group(1)).read_text(encoding="utf-8").splitlines():
            run_cmd(script_line)
        return

for segment in cmd_arg.split(";"):
    run_cmd(segment)
PY
`;
	const fakeGetent = `#!/usr/bin/env bash
printf '127.0.0.1 %s\\n' "$2"
`;
	await writeFile(path.join(binDir, "lftp"), fakeLftp, "utf8");
	await writeFile(path.join(binDir, "getent"), fakeGetent, "utf8");
	await chmod(path.join(binDir, "lftp"), 0o755);
	await chmod(path.join(binDir, "getent"), 0o755);
}
