#!/usr/bin/env python3
"""deb2ipa: Convert an iOS .deb (e.g. Kodi) into a sideloadable .ipa.

Replaces the manual 7-Zip steps from
https://kodi.wiki/view/HOW-TO:Install_Kodi_for_iOS (option B).

Usage:
  python deb2ipa.py file.deb [more.deb ...]   -> file.ipa next to each .deb
  python deb2ipa.py --latest [--out DIR]      -> download latest stable Kodi (arm64) and convert
  python deb2ipa.py --latest --pre            -> include beta / rc in stable
  python deb2ipa.py --latest --channel nightly [--branch Piers]
  python deb2ipa.py --resolve [--channel ...]  -> print name/url/tag/prerelease only (no download)

Only the Python standard library is used (3.8+). data.tar.zst needs Python 3.14+.
Nothing is extracted to disk: files are streamed from the .deb straight into the .ipa.
"""
import argparse
import io
import os
import re
import sys
import tarfile
import time
import urllib.request
import zipfile

MIRRORS = {
    "stable": "https://mirrors.kodi.tv/releases/darwin/ios-arm64/",
    "nightly": "https://mirrors.kodi.tv/nightlies/darwin/ios-arm64/",
    "monthly": "https://mirrors.kodi.tv/snapshots/darwin/ios-arm64/",
}


def read_ar_member(deb_path, prefix="data.tar"):
    """Return (name, bytes) of the first ar member whose name starts with prefix."""
    with open(deb_path, "rb") as f:
        if f.read(8) != b"!<arch>\n":
            raise ValueError(f"{deb_path}: not a .deb (ar archive) file")
        while True:
            header = f.read(60)
            if len(header) < 60:
                break
            name = header[0:16].decode("ascii", "replace").strip().rstrip("/")
            size = int(header[48:58].decode("ascii").strip())
            if name.startswith(prefix):
                return name, f.read(size)
            f.seek(size + (size % 2), os.SEEK_CUR)
    raise ValueError(f"{deb_path}: no {prefix}* inside")


def open_data_tar(name, blob):
    if name.endswith(".zst"):
        try:
            from compression import zstd  # Python 3.14+
        except ImportError:
            raise RuntimeError("data.tar.zst needs Python 3.14 or newer")
        blob = zstd.decompress(blob)
        return tarfile.open(fileobj=io.BytesIO(blob), mode="r:")
    # gz / xz / bz2 / plain tar are auto-detected
    return tarfile.open(fileobj=io.BytesIO(blob), mode="r:*")


def convert(deb_path, out_path=None):
    name, blob = read_ar_member(deb_path)
    tar = open_data_tar(name, blob)
    members = tar.getmembers()

    # Find "<...>/Applications/<X>.app" anywhere in the tree
    app_re = re.compile(r"^(?:\./)?(?:.*/)?Applications/([^/]+\.app)(/.*)?$")
    apps = sorted({m.group(1) for m in (app_re.match(x.name) for x in members) if m})
    if not apps:
        raise ValueError(f"{deb_path}: no Applications/*.app found")
    if len(apps) > 1:
        print(f"  note: several apps found {apps}; using {apps[0]}")
    app = apps[0]

    if out_path is None:
        out_path = os.path.splitext(deb_path)[0] + ".ipa"
    tmp = out_path + ".part"

    count = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for m in members:
            mm = app_re.match(m.name)
            if not mm or mm.group(1) != app:
                continue
            rel = (mm.group(2) or "").lstrip("/")
            arc = f"Payload/{app}/{rel}" if rel else f"Payload/{app}/"
            dt = time.localtime(max(m.mtime, 315532800))[:6]  # zip can't go before 1980
            if m.isdir():
                zi = zipfile.ZipInfo(arc.rstrip("/") + "/", dt)
                zi.external_attr = ((0o40000 | (m.mode & 0o7777)) << 16) | 0x10
                z.writestr(zi, b"")
            elif m.issym():
                zi = zipfile.ZipInfo(arc, dt)
                zi.create_system = 3
                zi.external_attr = (0o120777 << 16)
                z.writestr(zi, m.linkname)
            elif m.isfile():
                zi = zipfile.ZipInfo(arc, dt)
                zi.create_system = 3  # keep Unix permissions (executable bit)
                zi.external_attr = (0o100000 | (m.mode & 0o7777)) << 16
                zi.compress_type = zipfile.ZIP_DEFLATED
                with tar.extractfile(m) as src, z.open(zi, "w") as dst:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        dst.write(chunk)
                count += 1
    os.replace(tmp, out_path)
    print(f"  OK: {out_path}  ({count} files, {os.path.getsize(out_path)/1e6:.1f} MB)")
    return out_path


def _version_key(filename):
    """org.xbmc.kodi-ios_22.0~rc2_iphoneos-arm64.deb -> sortable key (Debian-style ~ sorts first)."""
    m = re.search(r"_([0-9][^_]*)_", filename)
    v = m.group(1) if m else filename
    main, _, pre = v.partition("~")
    nums = tuple(int(x) for x in re.findall(r"\d+", main))
    if not pre:
        return nums, (1, ())          # final release sorts after its pre-releases
    order = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "rc": 2}
    tag = re.match(r"[a-z]*", pre).group(0)
    return nums, (0, (order.get(tag, -1), tuple(int(x) for x in re.findall(r"\d+", pre))))


def _date_key(html, d):
    m = re.search(re.escape(d) + r'".*?(\d{4}-\w{3}-\d{2} \d{2}:\d{2}|\d{4}-\d{2}-\d{2} \d{2}:\d{2})', html, re.S)
    if m:
        for fmt in ("%Y-%b-%d %H:%M", "%Y-%m-%d %H:%M"):
            try:
                return time.mktime(time.strptime(m.group(1), fmt))
            except ValueError:
                pass
    return 0


def resolve_latest(channel, pre=False, branch="master"):
    """Return (url, filename) of the newest .deb on the mirror, without downloading it."""
    base = MIRRORS[channel]
    if channel == "nightly":
        base += branch.strip("/") + "/"
    html = urllib.request.urlopen(base, timeout=60).read().decode("utf-8", "replace")
    debs = sorted(set(re.findall(r'href="([^"?/]+\.deb)"', html)))
    if channel == "stable" and not pre:
        debs = [d for d in debs if "~" not in d]  # skip alpha / beta / rc
    if not debs:
        raise RuntimeError(f"no .deb listed at {base}")
    if channel == "stable":
        latest = max(debs, key=_version_key)
    elif channel == "nightly":  # kodi-YYYYMMDD-hash-branch-BUILD-ios64.deb
        latest = max(debs, key=lambda d: tuple(int(x) for x in re.findall(r"-(\d+)-", "-" + d + "-")[:1]) + (_date_key(html, d), d))
    else:  # nightly / monthly: newest upload wins
        latest = max(debs, key=lambda d: (_date_key(html, d), d))
    return base + latest, latest


def release_info(filename, channel):
    """Git tag and prerelease flag for a .deb file name.

    org.xbmc.kodi-ios_21.3_iphoneos-arm64.deb      -> v21.3            (stable)
    org.xbmc.kodi-ios_22.0~rc2_iphoneos-arm64.deb  -> v22.0-rc2        (prerelease)
    kodi-20261227-98a0fe95-master-844-ios64.deb    -> nightly-master-20261227-98a0fe95 (prerelease)
    """
    stem = os.path.splitext(os.path.basename(filename))[0]
    m = re.match(r"kodi-(\d{8})-([0-9a-f]+)-([^-]+)-\d+-ios64$", stem)
    if m:
        return f"nightly-{m.group(3)}-{m.group(1)}-{m.group(2)}", True
    m = re.search(r"_([0-9][^_]*)_", stem)
    if m:
        ver = m.group(1)
        prefix = "monthly-" if channel == "monthly" else "v"
        tag = prefix + ver.replace("~", "-")  # "~" is not allowed in git tags
        return tag, channel != "stable" or "~" in ver
    return re.sub(r"[^A-Za-z0-9._-]+", "-", stem), True


def download_latest(channel, out_dir, pre=False, branch="master"):
    url, latest = resolve_latest(channel, pre, branch)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, latest)
    if os.path.exists(path):
        print(f"  already downloaded: {path}")
        return path
    print(f"  downloading {url}")
    with urllib.request.urlopen(url, timeout=120) as r, open(path + ".part", "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total and sys.stdout.isatty():
                print(f"\r  {done*100//total:3d}%", end="", flush=True)
    print("" if sys.stdout.isatty() else f"  downloaded {done/1e6:.1f} MB")
    os.replace(path + ".part", path)
    return path


def main():
    p = argparse.ArgumentParser(description="Convert iOS .deb to .ipa")
    p.add_argument("debs", nargs="*", help=".deb files")
    p.add_argument("--latest", action="store_true", help="download the latest Kodi build first")
    p.add_argument("--channel", choices=MIRRORS, default="stable")
    p.add_argument("--branch", default="master", help="nightly only: master / Piers / Omega ...")
    p.add_argument("--pre", action="store_true", help="stable channel: also allow beta / rc")
    p.add_argument("--out", default=None, help="output folder (default: next to the .deb)")
    p.add_argument("--resolve", action="store_true",
                   help="only print name/url/tag/prerelease of the latest build (key=value lines)")
    a = p.parse_args()

    if a.resolve:
        if a.debs:  # resolve a given file name / URL instead of the mirror
            src = a.debs[0]
            name = os.path.basename(src.split("?")[0])
            url = src
        else:
            url, name = resolve_latest(a.channel, a.pre, a.branch)
        tag, pre = release_info(name, a.channel)
        print(f"name={name}\nurl={url}\ntag={tag}\nprerelease={'true' if pre else 'false'}")
        return 0

    debs = list(a.debs)
    if a.latest:
        debs.append(download_latest(a.channel, a.out or os.path.dirname(os.path.abspath(__file__)), a.pre, a.branch))
    if not debs:
        p.print_help()
        return 1

    failed = 0
    for d in debs:
        print(f"[{os.path.basename(d)}]")
        try:
            out = None
            if a.out:
                os.makedirs(a.out, exist_ok=True)
                out = os.path.join(a.out, os.path.splitext(os.path.basename(d))[0] + ".ipa")
            convert(d, out)
        except Exception as e:
            failed += 1
            print(f"  ERROR: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
