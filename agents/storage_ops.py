# ==============================================================================
#  Rack Master v7.0 - 跨節點磁碟/USB 自動探測、安全掛載與沙盒檔案橋接核心
#  零外部依賴 (Python 3.6+ 標準庫相容)，共用支援：
#    - Pi 4 主控本機 / Jetson AGX Xavier / Jetson Nano / Pi 4 HA / Kali Pi 4
# ==============================================================================

import os
import re
import json
import shutil
import subprocess
from typing import Dict, Any, List, Optional, Tuple

SAFE_DEV_RE = re.compile(r"^/dev/(sd[a-z]+[0-9]*|nvme[0-9]+n[0-9]+(?:p[0-9]+)?|hd[a-z]+[0-9]*|mmcblk[1-9]+(?:p[0-9]+)?)$")
SAFE_MNT_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")
SAFE_LABEL_RE = re.compile(r"^[a-zA-Z0-9_-]{1,16}$")
ALLOWED_MOUNT_PREFIXES = ("/mnt/", "/media/")


def _run_cmd(args: List[str], timeout: float = 15.0) -> Tuple[int, str, str]:
    try:
        res = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=timeout,
        )
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()
    except Exception as e:
        return -1, "", str(e)


def _sudo_prefix() -> List[str]:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return []
    return ["sudo", "-n"]


def _parse_fstab_entries() -> Tuple[set, set]:
    uuids = set()
    mounts = set()
    try:
        with open("/etc/fstab", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                parts = s.split()
                if len(parts) < 2:
                    continue
                src, mp = parts[0], parts[1]
                mounts.add(mp)
                if src.upper().startswith("UUID="):
                    uuids.add(src.split("=", 1)[1].strip('"').strip("'").lower())
                elif "/by-uuid/" in src:
                    uuids.add(src.rsplit("/", 1)[-1].lower())
    except Exception:
        pass
    return uuids, mounts


def _statvfs_gb(path: str) -> Dict[str, Any]:
    try:
        st = os.statvfs(path)
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = max(0, total - st.f_bfree * st.f_frsize)
        pct = round((used / total) * 100.0, 1) if total > 0 else 0.0
        return {
            "total_gb": round(total / (1024 ** 3), 2),
            "used_gb": round(used / (1024 ** 3), 2),
            "free_gb": round(free / (1024 ** 3), 2),
            "use_pct": pct,
        }
    except Exception:
        return {}


def _probe_smart(disk_kname: str) -> Dict[str, Any]:
    out = {"smart_healthy": True, "temp_c": None}
    if os.name == "nt":
        return out
    rc, stdout, _ = _run_cmd(_sudo_prefix() + ["smartctl", "-j", "-H", "-A", f"/dev/{disk_kname}"], timeout=2.0)
    if stdout:
        try:
            d = json.loads(stdout)
            passed = (d.get("smart_status") or {}).get("passed")
            if isinstance(passed, bool):
                out["smart_healthy"] = passed
            temp = (d.get("temperature") or {}).get("current")
            if isinstance(temp, (int, float)) and 0 < temp < 120:
                out["temp_c"] = float(temp)
        except Exception:
            pass
    return out


def list_block_devices(include_smart: bool = False) -> Dict[str, Any]:
    """掃描本節點所有 USB / PCIe NVMe / SATA 磁碟與分割區，辨識系統碟與掛載狀態"""
    if os.name == "nt":
        return {"ok": True, "platform": "windows", "devices": []}

    rc, stdout, stderr = _run_cmd(
        ["lsblk", "-J", "-b", "-o", "NAME,KNAME,PKNAME,TYPE,SIZE,FSTYPE,TRAN,MODEL,SERIAL,UUID,LABEL,MOUNTPOINT,RM,HOTPLUG,ROTA"],
        timeout=6.0,
    )
    if rc != 0 or not stdout:
        return {"ok": False, "error": stderr or "lsblk failed", "devices": []}

    try:
        raw = json.loads(stdout)
    except Exception as e:
        return {"ok": False, "error": str(e), "devices": []}

    fstab_uuids, fstab_mounts = _parse_fstab_entries()
    items: List[Dict[str, Any]] = []

    def _has_system_mount(node: Dict[str, Any]) -> bool:
        mp = (node.get("mountpoint") or "").strip()
        if mp in ("/", "/boot", "/boot/firmware", "/boot/efi", "/usr", "/var"):
            return True
        for ch in node.get("children") or []:
            if _has_system_mount(ch):
                return True
        return False

    for disk in raw.get("blockdevices") or []:
        kname = str(disk.get("kname") or disk.get("name") or "")
        dtype = str(disk.get("type") or "")
        if not kname or dtype in ("loop", "rom") or kname.startswith(("loop", "zram", "ram")):
            continue

        disk_is_sys = _has_system_mount(disk) or kname.startswith("mmcblk0")
        tran = str(disk.get("tran") or "").lower()
        model = str(disk.get("model") or "").strip() or kname
        serial = str(disk.get("serial") or "").strip()
        rm = bool(disk.get("rm"))
        hotplug = bool(disk.get("hotplug"))
        is_usb = (not disk_is_sys) and (not kname.startswith("mmcblk0")) and (
            (tran == "usb") or (rm and not kname.startswith("nvme")) or (hotplug and tran != "nvme")
        )
        is_nvme = (tran == "nvme") or kname.startswith("nvme")
        is_sd = kname.startswith("mmcblk") or tran == "mmc"
        rota_raw = disk.get("rota")
        rotational = bool(int(rota_raw)) if isinstance(rota_raw, (int, str)) and str(rota_raw).isdigit() else bool(rota_raw)
        if is_sd:
            media_type = "SD"
        elif rotational and not is_nvme:
            media_type = "HDD"
        else:
            media_type = "SSD"
        smart = _probe_smart(kname) if (include_smart and not disk_is_sys) else {"smart_healthy": True, "temp_c": None}

        children = disk.get("children") or []
        candidates = children if children else [disk]

        for node in candidates:
            nk = str(node.get("kname") or node.get("name") or "")
            ntype = str(node.get("type") or "")
            size_b = int(node.get("size") or 0)
            fstype = str(node.get("fstype") or "").strip()
            uuid = str(node.get("uuid") or "").strip()
            label = str(node.get("label") or "").strip()
            mp = str(node.get("mountpoint") or "").strip()

            # 忽略極小保留分割區 (例如 Windows 16MB MSR) 或 swap
            if fstype.lower() == "swap" or size_b < 64 * 1024 * 1024:
                continue

            in_fstab = (uuid.lower() in fstab_uuids if uuid else False) or (mp in fstab_mounts if mp else False)
            usage = _statvfs_gb(mp) if mp else {}
            is_mounted = bool(mp)
            can_mount = (not disk_is_sys) and (not is_mounted) and bool(fstype) and bool(SAFE_DEV_RE.match(f"/dev/{nk}"))
            can_unmount = (not disk_is_sys) and is_mounted and mp.startswith(ALLOWED_MOUNT_PREFIXES)
            can_format = (not disk_is_sys) and (not is_mounted) and bool(SAFE_DEV_RE.match(f"/dev/{nk}"))

            items.append({
                "device": f"/dev/{nk}",
                "kname": nk,
                "parent_disk": f"/dev/{kname}",
                "type": ntype,
                "tran": tran or ("nvme" if is_nvme else ("usb" if is_usb else "block")),
                "model": model,
                "serial": serial,
                "label": label,
                "fstype": fstype,
                "uuid": uuid,
                "size_bytes": size_b,
                "size_gb": round(size_b / (1024 ** 3), 2),
                "mountpoint": mp,
                "mounted": is_mounted,
                "auto_mount": in_fstab,
                "is_system_disk": disk_is_sys,
                "is_usb": is_usb,
                "is_nvme": is_nvme,
                "is_sd": is_sd,
                "rotational": rotational,
                "media_type": media_type,
                "can_mount": can_mount,
                "can_unmount": can_unmount,
                "can_format": can_format,
                "smart_healthy": smart["smart_healthy"],
                "temp_c": smart["temp_c"],
                **usage,
            })

    return {"ok": True, "devices": items}


def _update_fstab(uuid: str, mountpoint: str, fstype: str, options: str, remove_only: bool = False):
    """安全更新 /etc/fstab (先建立 .rackbak 備份，嚴格使用 UUID + nofail)"""
    try:
        with open("/etc/fstab", "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
    except Exception:
        lines = []

    new_lines: List[str] = []
    for ln in lines:
        s = ln.strip()
        if s and not s.startswith("#"):
            cols = s.split()
            if len(cols) >= 2:
                if cols[1] == mountpoint:
                    continue
                if uuid and (f"UUID={uuid}".lower() in cols[0].lower() or f"/by-uuid/{uuid}".lower() in cols[0].lower()):
                    continue
        new_lines.append(ln)

    if not remove_only and uuid:
        fs_col = "ntfs-3g" if fstype.lower() == "ntfs" else (fstype or "auto")
        entry = f"UUID={uuid} {mountpoint} {fs_col} {options} 0 0 # rack-nas-auto\n"
        new_lines.append(entry)

    tmp_path = "/tmp/.rack_fstab.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)

    _run_cmd(_sudo_prefix() + ["cp", "-n", "/etc/fstab", "/etc/fstab.rackbak"], timeout=6.0)
    rc, _, err = _run_cmd(_sudo_prefix() + ["mv", tmp_path, "/etc/fstab"], timeout=6.0)
    if rc != 0:
        raise RuntimeError(f"更新 /etc/fstab 失敗：{err}")
    _run_cmd(_sudo_prefix() + ["chmod", "644", "/etc/fstab"], timeout=6.0)


def mount_device(device: str, mount_name: str, auto_mount: bool = True, read_only: bool = False) -> Dict[str, Any]:
    """安全掛載 USB / PCIe NVMe / SATA 磁碟至 /mnt/rack_nas/<mount_name>"""
    dev = (device or "").strip()
    mname = (mount_name or "").strip()
    if not SAFE_DEV_RE.match(dev):
        raise ValueError(f"不支援或不安全的裝置路徑：{dev}")
    if not SAFE_MNT_NAME_RE.match(mname):
        raise ValueError("掛載名稱僅限 1-40 字元之英數字、底線 (_) 與連字號 (-)")

    scan = list_block_devices(include_smart=False)
    info = next((d for d in scan.get("devices") or [] if d["device"] == dev), None)
    if not info:
        raise ValueError(f"找不到裝置 {dev}，請重新整理磁碟清單")
    if info["is_system_disk"]:
        raise ValueError("禁止對系統磁碟執行手動掛載操作")
    if info["mounted"]:
        return {"ok": True, "already_mounted": True, "device": dev, "mountpoint": info["mountpoint"], "auto_mount": info["auto_mount"]}

    fstype = (info.get("fstype") or "").lower()
    if not fstype:
        raise ValueError("此磁碟尚未格式化（無檔案系統），請先格式化後再掛載")

    target = f"/mnt/rack_nas/{mname}"
    rc_mk, _, err_mk = _run_cmd(_sudo_prefix() + ["mkdir", "-p", target], timeout=6.0)
    if rc_mk != 0:
        raise RuntimeError(f"建立掛載點失敗：{err_mk}")

    uid = os.getuid() if hasattr(os, "getuid") else 1000
    gid = os.getgid() if hasattr(os, "getgid") else 1000
    ro_flag = "ro," if read_only else ""

    if fstype == "ntfs":
        opts = f"{ro_flag}uid={uid},gid={gid},umask=0002,big_writes"
        mount_cmd = _sudo_prefix() + ["mount", "-t", "ntfs-3g", "-o", opts, dev, target]
        fstab_opts = f"{opts},nofail,x-systemd.device-timeout=8"
    elif fstype in ("exfat", "vfat", "fat32"):
        opts = f"{ro_flag}uid={uid},gid={gid},umask=0002"
        mount_cmd = _sudo_prefix() + ["mount", "-o", opts, dev, target]
        fstab_opts = f"{opts},nofail,x-systemd.device-timeout=8"
    else:
        opts = f"{ro_flag}defaults,noatime"
        mount_cmd = _sudo_prefix() + ["mount", "-o", opts, dev, target]
        fstab_opts = f"{opts},nofail,x-systemd.device-timeout=8"

    rc_m, _, err_m = _run_cmd(mount_cmd, timeout=20.0)
    if rc_m != 0:
        raise RuntimeError(f"掛載失敗 ({dev} -> {target})：{err_m}")

    if fstype not in ("ntfs", "exfat", "vfat", "fat32") and not read_only:
        _run_cmd(_sudo_prefix() + ["chown", f"{uid}:{gid}", target], timeout=5.0)

    uuid = info.get("uuid") or ""
    if auto_mount and uuid:
        _update_fstab(uuid, target, fstype, fstab_opts, remove_only=False)

    return {
        "ok": True,
        "device": dev,
        "mountpoint": target,
        "fstype": fstype,
        "uuid": uuid,
        "auto_mount": bool(auto_mount and uuid),
        **_statvfs_gb(target),
    }


def unmount_device(mountpoint: str, remove_fstab: bool = True) -> Dict[str, Any]:
    """安全同步並卸載 /mnt/* 或 /media/* 掛載點"""
    mp = os.path.normpath((mountpoint or "").strip())
    if not mp.startswith(ALLOWED_MOUNT_PREFIXES) or ".." in mp.split("/"):
        raise ValueError("僅允許安全卸載 /mnt/ 或 /media/ 底下之資料磁碟")

    _run_cmd(["sync"], timeout=15.0)
    rc, _, err = _run_cmd(_sudo_prefix() + ["umount", mp], timeout=20.0)
    if rc != 0:
        raise RuntimeError(f"卸載失敗（可能有檔案正在存取中）：{err}")

    if remove_fstab:
        try:
            _update_fstab("", mp, "", "", remove_only=True)
        except Exception:
            pass

    return {"ok": True, "mountpoint": mp, "unmounted": True, "removed_fstab": bool(remove_fstab)}


def format_device(device: str, fstype: str = "ext4", label: str = "RACK_NAS", confirm_name: str = "") -> Dict[str, Any]:
    """三層安全鎖定格式化（僅限非系統、未掛載磁碟，且需二度輸入裝置名稱確認）"""
    dev = (device or "").strip()
    fs = (fstype or "ext4").strip().lower()
    lbl = (label or "RACK_NAS").strip()
    if not SAFE_DEV_RE.match(dev):
        raise ValueError(f"無效的裝置路徑：{dev}")
    if os.path.basename(dev) != (confirm_name or "").strip():
        raise ValueError(f"二次確認失敗：請精確輸入裝置代號 {os.path.basename(dev)}")
    if fs not in ("ext4", "exfat"):
        raise ValueError("僅支援格式化為 ext4 或 exfat")
    if not SAFE_LABEL_RE.match(lbl):
        lbl = "RACK_NAS"

    scan = list_block_devices(include_smart=False)
    info = next((d for d in scan.get("devices") or [] if d["device"] == dev), None)
    if not info:
        raise ValueError(f"找不到裝置 {dev}")
    if info["is_system_disk"]:
        raise ValueError("安全防護：嚴禁格式化系統磁碟！")
    if info["mounted"]:
        raise ValueError("安全防護：請先安全卸載該磁碟後再格式化！")

    if fs == "ext4":
        cmd = _sudo_prefix() + ["mkfs.ext4", "-F", "-m", "1", "-L", lbl, dev]
    else:
        cmd = _sudo_prefix() + ["mkfs.exfat", "-n", lbl, dev]

    rc, out, err = _run_cmd(cmd, timeout=180.0)
    if rc != 0:
        raise RuntimeError(f"格式化失敗：{err or out}")
    return {"ok": True, "device": dev, "fstype": fs, "label": lbl}


# ------------------------------------------------------------------------------
# 嚴格 Path-Jail 沙盒檔案系統操作（供 Pi 4 NAS 網頁跨節點存取任何掛載硬碟）
# ------------------------------------------------------------------------------
def _safe_fs_resolve(root_path: str, rel_path: str = "") -> Tuple[str, str]:
    rp = os.path.realpath((root_path or "").strip())
    if not rp.startswith(ALLOWED_MOUNT_PREFIXES):
        raise ValueError("根目錄必須位於 /mnt/ 或 /media/ 允許範圍內")
    if not os.path.isdir(rp):
        raise FileNotFoundError(f"掛載目錄不存在或尚未掛載：{rp}")
    clean = (rel_path or "").strip().lstrip("/\\")
    if ".." in clean.replace("\\", "/").split("/"):
        raise ValueError("禁止使用上層路徑穿越字元 (..)")
    target = os.path.realpath(os.path.join(rp, clean))
    if target != rp and not target.startswith(rp + os.sep):
        raise ValueError("存取路徑超出掛載磁碟安全邊界")
    return rp, target


def fs_list(root_path: str, rel_path: str = "") -> Dict[str, Any]:
    rp, target = _safe_fs_resolve(root_path, rel_path)
    if not os.path.isdir(target):
        raise FileNotFoundError("目錄不存在")
    entries = []
    for name in sorted(os.listdir(target), key=lambda x: (not os.path.isdir(os.path.join(target, x)), x.lower())):
        if name in ("$RECYCLE.BIN", "System Volume Information", "lost+found"):
            continue
        full = os.path.join(target, name)
        try:
            st = os.stat(full)
            is_dir = os.path.isdir(full)
            entries.append({
                "name": name,
                "path": os.path.relpath(full, rp).replace("\\", "/"),
                "is_dir": is_dir,
                "size_bytes": 0 if is_dir else st.st_size,
                "mtime": st.st_mtime,
            })
        except Exception:
            continue
    cur_rel = "" if target == rp else os.path.relpath(target, rp).replace("\\", "/")
    return {"ok": True, "root_path": rp, "current_path": cur_rel, "entries": entries, "usage": _statvfs_gb(rp)}


def fs_stat(root_path: str, rel_path: str) -> Dict[str, Any]:
    rp, target = _safe_fs_resolve(root_path, rel_path)
    if not os.path.exists(target):
        raise FileNotFoundError("找不到檔案或目錄")
    st = os.stat(target)
    return {
        "ok": True,
        "path": "" if target == rp else os.path.relpath(target, rp).replace("\\", "/"),
        "name": os.path.basename(target),
        "is_dir": os.path.isdir(target),
        "size_bytes": 0 if os.path.isdir(target) else st.st_size,
        "mtime": st.st_mtime,
    }


def fs_mkdir(root_path: str, rel_path: str) -> Dict[str, Any]:
    rp, target = _safe_fs_resolve(root_path, rel_path)
    if target == rp:
        raise ValueError("請指定有效的資料夾名稱")
    os.makedirs(target, exist_ok=True)
    return {"ok": True, "path": os.path.relpath(target, rp).replace("\\", "/")}


def fs_rename(root_path: str, old_rel: str, new_rel: str) -> Dict[str, Any]:
    rp, src = _safe_fs_resolve(root_path, old_rel)
    _, dst = _safe_fs_resolve(root_path, new_rel)
    if src == rp or dst == rp:
        raise ValueError("禁止重新命名掛載根目錄")
    if not os.path.exists(src):
        raise FileNotFoundError("來源檔案或目錄不存在")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    return {"ok": True, "old_path": old_rel, "new_path": os.path.relpath(dst, rp).replace("\\", "/")}


def fs_delete(root_path: str, rel_path: str) -> Dict[str, Any]:
    rp, target = _safe_fs_resolve(root_path, rel_path)
    if target == rp:
        raise ValueError("禁止刪除掛載根目錄")
    if not os.path.exists(target):
        raise FileNotFoundError("找不到檔案或目錄")
    if os.path.isdir(target):
        shutil.rmtree(target)
    else:
        os.remove(target)
    return {"ok": True, "deleted": rel_path}


def fs_write_chunk(root_path: str, rel_path: str, data: bytes, offset: int = 0, truncate: bool = False) -> Dict[str, Any]:
    rp, target = _safe_fs_resolve(root_path, rel_path)
    if target == rp:
        raise ValueError("請指定有效的檔案名稱")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    mode = "wb" if (truncate or offset == 0 or not os.path.exists(target)) else "r+b"
    with open(target, mode) as wf:
        if offset > 0 and mode == "r+b":
            wf.seek(offset)
        wf.write(data)
    st = os.stat(target)
    return {"ok": True, "path": os.path.relpath(target, rp).replace("\\", "/"), "size_bytes": st.st_size}


def fs_read_range(root_path: str, rel_path: str, start: int = 0, end: Optional[int] = None) -> Tuple[bytes, int, int, int]:
    _, target = _safe_fs_resolve(root_path, rel_path)
    if not os.path.isfile(target):
        raise FileNotFoundError("找不到檔案")
    total = os.path.getsize(target)
    s = max(0, min(start, total))
    e = total - 1 if (end is None or end >= total) else max(s, end)
    length = max(0, e - s + 1) if total > 0 else 0
    with open(target, "rb") as rf:
        rf.seek(s)
        chunk = rf.read(length)
    return chunk, s, e, total


def fs_usage(root_path: str, rel_path: str = "") -> Dict[str, Any]:
    """計算指定掛載目錄或子資料夾實際已使用位元組數（用於共享資料夾容量配額控制）"""
    rp, target = _safe_fs_resolve(root_path, rel_path)
    if not os.path.exists(target):
        return {"ok": True, "used_bytes": 0, "disk": _statvfs_gb(rp)}
    used = 0
    if os.path.isfile(target):
        used = os.path.getsize(target)
    else:
        for r, _, files in os.walk(target):
            for fn in files:
                try:
                    used += os.path.getsize(os.path.join(r, fn))
                except Exception:
                    pass
    return {"ok": True, "used_bytes": used, "disk": _statvfs_gb(rp)}
