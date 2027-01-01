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
    if line == "cls -1" or line.startswith("cls -1 "):
        parts = shlex.split(line)
        raw_arg = parts[2] if len(parts) >= 3 else ""
        sub = raw_arg.lstrip("./").rstrip("/")
        if sub and sub == cfg.get("fail_cls_of"):
            print(f"cls: ./{sub}: Fatal error: max-retries exceeded", file=sys.stderr)
            sys.exit(1)
        target_dir = remote_dir / sub if sub else remote_dir
        if not target_dir.is_dir():
            sys.exit(1)
        prefix_mode = cfg.get("cls_subdir_prefix", "")
        for p in sorted(target_dir.iterdir(), key=lambda x: x.name):
            if cfg.get("list_dotfiles") or not p.name.startswith("."):
                item = p.name + ("/" if p.is_dir() else "")
                if sub and prefix_mode == "dot":
                    print(f"./{sub}/{item}")
                elif sub and prefix_mode == "rel":
                    print(f"{sub}/{item}")
                else:
                    print(item)
        return
    if line == "cls -1a" or line.startswith("cls -1a "):
        parts = shlex.split(line)
        sub = parts[2].lstrip("./").rstrip("/") if len(parts) >= 3 else ""
        target_dir = remote_dir / sub if sub else remote_dir
        if not target_dir.is_dir():
            sys.exit(1)
        for p in sorted(target_dir.iterdir(), key=lambda x: x.name):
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
    m_rmdir = re.match(r"^rmdir(?:\\s+-f)?\\s+'\\./([^']+)'$", line)
    if m_rmdir:
        target = remote_dir / m_rmdir.group(1)
        if target.is_dir() and not any(target.iterdir()):
            target.rmdir()
        elif " -f " not in line:
            sys.exit(1)
        return
    m_mkdir = re.match(r"^mkdir(?:\\s+-p)?\\s+'\\./([^']+)'$", line)
    if m_mkdir:
        (remote_dir / m_mkdir.group(1)).mkdir(parents=True, exist_ok=True)
        return
    if line.startswith("mirror "):
        parts = shlex.split(line)
        excludes = []
        do_delete = False
        idx = 1
        positional = []
        while idx < len(parts):
            tok = parts[idx]
            if tok == "--delete":
                do_delete = True
                idx += 1
            elif tok in ("--exclude", "-x"):
                raw_pat = parts[idx + 1]
                if "(?" in raw_pat:
                    raise ValueError(f"Non-POSIX ERE pattern in mirror --exclude: {raw_pat}")
                excludes.append(re.compile(raw_pat))
                idx += 2
            elif tok.startswith("--exclude="):
                raw_pat = tok.split("=", 1)[1]
                if "(?" in raw_pat:
                    raise ValueError(f"Non-POSIX ERE pattern in mirror --exclude: {raw_pat}")
                excludes.append(re.compile(raw_pat))
                idx += 1
            elif tok.startswith("-"):
                idx += 1
            else:
                positional.append(tok)
                idx += 1
        src = Path(positional[-2])
        dst_rel = positional[-1].lstrip("./").rstrip("/")
        dst = remote_dir / dst_rel if dst_rel else remote_dir
        dst.mkdir(parents=True, exist_ok=True)

        def is_excluded(rel_posix):
            return any(rx.search(rel_posix) is not None for rx in excludes)

        def sync_up(cur_src, cur_dst, rel_prefix):
            for entry in sorted(cur_src.iterdir(), key=lambda x: x.name):
                rel = f"{rel_prefix}{entry.name}"
                if entry.is_dir():
                    if is_excluded(rel + "/"):
                        continue
                    sub_dst = cur_dst / entry.name
                    sub_dst.mkdir(parents=True, exist_ok=True)
                    sync_up(entry, sub_dst, rel + "/")
                elif entry.is_file():
                    if is_excluded(rel):
                        continue
                    target = cur_dst / entry.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(entry, target)

        def sync_delete(cur_src, cur_dst, rel_prefix):
            for entry in sorted(list(cur_dst.iterdir()), key=lambda x: x.name):
                rel = f"{rel_prefix}{entry.name}"
                if entry.is_dir():
                    if is_excluded(rel + "/"):
                        continue
                    peer = cur_src / entry.name
                    if not peer.is_dir():
                        shutil.rmtree(entry)
                        print(f"Removing old directory \`{rel}'")
                    else:
                        sync_delete(peer, entry, rel + "/")
                else:
                    if is_excluded(rel):
                        continue
                    peer = cur_src / entry.name
                    if not peer.is_file():
                        entry.unlink()
                        print(f"Removing old file \`{rel}'")

        sync_up(src, dst, "")
        if do_delete:
            sync_delete(src, dst, "")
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
