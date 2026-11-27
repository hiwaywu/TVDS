#!/usr/bin/env python3
"""
fetch-libs.py - the native player's libraries, without Gradle.

The phone app plays HEVC video and Dolby (AC-3 / E-AC-3) audio with Media3 ExoPlayer plus
Jellyfin's prebuilt FFmpeg audio decoder, because the WebView cannot decode them. The build
scripts have no dependency manager, so this script downloads the exact artifacts listed in
libs.lock (Maven coordinates + SHA-256) and unpacks what the APK needs:

    libs/jars/*.jar               classes for javac + d8
    libs/jni/<abi>/*.so           the FFmpeg decoder for arm64-v8a, armeabi-v7a, x86_64

  python fetch-libs.py              # download + unpack from libs.lock (skips what is there)
  python fetch-libs.py --resolve    # re-resolve ROOTS from the Maven POMs and rewrite libs.lock
"""

import argparse
import hashlib
import io
import os
import re
import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = os.path.join(HERE, "libs.lock")
OUT = os.path.join(HERE, "libs")
CACHE = os.path.join(OUT, ".cache")
ABIS = ("arm64-v8a", "armeabi-v7a", "x86_64")

MEDIA3 = "1.9.0"                    # must match the FFmpeg decoder build below
ROOTS = [
    "androidx.media3:media3-exoplayer:" + MEDIA3,
    "androidx.media3:media3-exoplayer-hls:" + MEDIA3,
    "org.jellyfin.media3:media3-ffmpeg-decoder:" + MEDIA3 + "+1",
]
REPOS = ["https://dl.google.com/android/maven2", "https://repo1.maven.org/maven2"]
# compile-time annotations: nothing references them at run time
SKIP = {"com.google.code.findbugs:jsr305", "org.checkerframework:checker-qual",
        "com.google.errorprone:error_prone_annotations", "com.google.j2objc:j2objc-annotations",
        "org.jspecify:jspecify", "com.google.guava:listenablefuture"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "tvds-fetch-libs"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def path_of(g, a, v, ext):
    return "%s/%s/%s/%s-%s.%s" % (g.replace(".", "/"), a, v, a, v, ext)


def fetch_any(g, a, v, ext):
    for repo in REPOS:
        try:
            return repo, get(repo + "/" + path_of(g, a, v, ext))
        except Exception:
            continue
    return None, None


# ---------------------------------------------------------------- resolve (only with --resolve)
NS = "{http://maven.apache.org/POM/4.0.0}"


def _pom(g, a, v, cache={}):
    key = (g, a, v)
    if key not in cache:
        _, raw = fetch_any(g, a, v, "pom")
        cache[key] = ET.fromstring(raw) if raw else None
    return cache[key]


def _props(pom, g, a, v):
    props = {"project.version": v, "project.groupId": g, "version": v}
    parent = pom.find(NS + "parent")
    if parent is not None:
        pg, pa, pv = (parent.findtext(NS + t) for t in ("groupId", "artifactId", "version"))
        pp = _pom(pg, pa, pv)
        if pp is not None:
            props.update(_props(pp, pg, pa, pv))
            for dep in pp.iter(NS + "dependency"):
                pass
        props["project.parent.version"] = pv
    p = pom.find(NS + "properties")
    if p is not None:
        for el in p:
            props[el.tag.replace(NS, "")] = (el.text or "").strip()
    return props


def _managed(pom, g, a, v, props):
    """dependencyManagement versions, own and inherited."""
    out = {}
    parent = pom.find(NS + "parent")
    if parent is not None:
        pg, pa, pv = (parent.findtext(NS + t) for t in ("groupId", "artifactId", "version"))
        pp = _pom(pg, pa, pv)
        if pp is not None:
            out.update(_managed(pp, pg, pa, pv, props))
    dm = pom.find(NS + "dependencyManagement")
    if dm is not None:
        for d in dm.iter(NS + "dependency"):
            dv = _sub(d.findtext(NS + "version") or "", props)
            out[d.findtext(NS + "groupId") + ":" + d.findtext(NS + "artifactId")] = dv
    return out


def _sub(s, props):
    return re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), m.group(0)), s or "")


def _ver(spec):
    return spec.strip("[]()").split(",")[0].strip()


def _vkey(v):
    return [int(x) if x.isdigit() else x for x in re.split(r"[.\-+]", v)]


def resolve():
    chosen, queue = {}, list(ROOTS)
    while queue:
        g, a, v = queue.pop(0).split(":")
        ga = g + ":" + a
        if ga in SKIP:
            continue
        if ga in chosen and _vkey(chosen[ga]) >= _vkey(v):
            continue
        chosen[ga] = v
        pom = _pom(g, a, v)
        if pom is None:
            print("  no POM for", ga, v)
            continue
        props = _props(pom, g, a, v)
        managed = _managed(pom, g, a, v, props)
        deps = pom.find(NS + "dependencies")
        for d in (deps if deps is not None else []):
            scope = (d.findtext(NS + "scope") or "compile").strip()
            if scope not in ("compile", "runtime") or (d.findtext(NS + "optional") or "").strip() == "true":
                continue
            dg, da = _sub(d.findtext(NS + "groupId"), props), _sub(d.findtext(NS + "artifactId"), props)
            dv = _sub(d.findtext(NS + "version") or managed.get(dg + ":" + da, ""), props)
            if dv:
                queue.append("%s:%s:%s" % (dg, da, _ver(dv)))
    lines = []
    for ga, v in sorted(chosen.items()):
        g, a = ga.split(":")
        for ext in ("aar", "jar"):
            repo, raw = fetch_any(g, a, v, ext)
            if raw:
                lines.append("%s:%s:%s@%s %s %s" % (g, a, v, ext, hashlib.sha256(raw).hexdigest(), repo))
                break
        else:
            print("  no aar/jar for", ga, v)
    with open(LOCK, "w", newline="\n") as fh:
        fh.write("# generated by fetch-libs.py --resolve - coordinates, sha256, repository\n")
        fh.write("\n".join(lines) + "\n")
    print("libs.lock: %d artifacts" % len(lines))


# ---------------------------------------------------------------- fetch + unpack
def unpack():
    os.makedirs(CACHE, exist_ok=True)
    jars = os.path.join(OUT, "jars")
    shutil.rmtree(jars, ignore_errors=True)
    shutil.rmtree(os.path.join(OUT, "jni"), ignore_errors=True)
    os.makedirs(jars)
    for line in open(LOCK):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        coord, sha, repo = line.split()
        gav, ext = coord.split("@")
        g, a, v = gav.split(":")
        cached = os.path.join(CACHE, "%s-%s.%s" % (a, v, ext))
        if not (os.path.exists(cached) and hashlib.sha256(open(cached, "rb").read()).hexdigest() == sha):
            raw = get(repo + "/" + path_of(g, a, v, ext))
            if hashlib.sha256(raw).hexdigest() != sha:
                sys.exit("checksum mismatch for " + coord)
            with open(cached, "wb") as fh:
                fh.write(raw)
        raw = open(cached, "rb").read()
        if ext == "jar":
            shutil.copy(cached, os.path.join(jars, "%s-%s.jar" % (a, v)))
            continue
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for n in z.namelist():
                if n == "classes.jar":
                    open(os.path.join(jars, "%s-%s.jar" % (a, v)), "wb").write(z.read(n))
                elif n.startswith("libs/") and n.endswith(".jar"):
                    open(os.path.join(jars, "%s-%s-%s" % (a, v, os.path.basename(n))), "wb").write(z.read(n))
                elif n.startswith("jni/") and n.endswith(".so") and n.split("/")[1] in ABIS:
                    dst = os.path.join(OUT, n)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    open(dst, "wb").write(z.read(n))
                elif n.startswith("res/") and not n.endswith("/"):
                    print("  note: %s ships resources (%s) - not linked" % (a, n))
    print("libs: %d jars, native: %s" % (len(os.listdir(jars)),
          ", ".join(sorted(os.listdir(os.path.join(OUT, "jni")))) if os.path.isdir(os.path.join(OUT, "jni")) else "none"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--resolve", action="store_true")
    args = ap.parse_args()
    if args.resolve or not os.path.exists(LOCK):
        resolve()
    unpack()
