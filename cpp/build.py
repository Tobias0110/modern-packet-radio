#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Build and test the C++ module (cpp-style-guide.md 9.1: a plain Python script that calls the compilers; no CMake, no build framework).
Replaces cpp/build.sh (task 0081 item B2, deleted after the binaries of both were compared); every action and option of build.sh is carried over:

    python3 cpp/build.py [test]           native debug build, ASan + UBSan, MODULE_DEBUG, then every C++ test is run (the default)
    python3 cpp/build.py build            the same build without running the tests
    python3 cpp/build.py release          native -O3 build (no sanitizer): tests and the tools of cpp/tools/ (the Python-facing build: uninstrumented)
    python3 cpp/build.py tsan             native -O1 ThreadSanitizer build (MODULE_DEBUG; every program built, none run; use an own --build-dir)
    python3 cpp/build.py cross            armhf static -O3 build in the docker image nanopi-spike-cross (Cortex-A7, NEON-VFPv4; the H3)
    python3 cpp/build.py cross-test       cross, then every test program under qemu-arm in the same image
    python3 cpp/build.py cross-a64        AArch64 static -O3 build in the docker image raspi-spike-cross (Cortex-A72, the Raspberry Pi 4)
    python3 cpp/build.py cross-a64-test   cross-a64, then every test program under qemu-aarch64 in the same image
    python3 cpp/build.py coverage         native -O0 gcov build (--coverage, MODULE_DEBUG, no sanitizer; abort() dumps the counters first, so the children of assert_aborts count),
                                          builds only the library and modem_tests (no tools), runs modem_tests (--skip slow: the slow sweeps take hours at -O0); report: tools/cpp_coverage.py
    python3 cpp/build.py clean            removes the build root

Options: --simd vext|neon|scalar (env MODEM_SIMD; default vext native, neon cross)   --jobs N (default 4)   --build-dir DIR (default cpp/build;
         inside the repository for the cross builds)   --fp-contract fast|off (AArch64 only, default fast)   --define NAME[=VALUE] (repeatable,
         -DNAME on every C++ compile; debug aids such as MODULE_STAGE_TIMING: use an own --build-dir)
         --mem-limit-gib N (env MODEM_TEST_MEM_GIB, default 4): every test program runs under this memory limit (task 0096 F2): a cgroup scope
         (systemd-run --user --scope, MemoryMax, no swap; works with ASan) where available, else prlimit --as for builds without a sanitizer;
         the cross builds use docker run --memory. The mechanism is printed; a program killed by the limit is reported by name (tools/memlimit.py).
Output: <build-dir>/<target>-<simd>/{obj,bin}: bin/modem_tests the one test program (every suite, the vector files included), bin/framework_selftest the framework's own test, the other programs the tools.
Sources: every cpp/generated/*.cpp and cpp/src/*/*.cpp except *.test.cpp and the kernel variants, chosen by the SIMD option: *_kernel_vext.cpp (vext and neon),
*_kernel_neon.cpp (neon), *_select_<simd>.cpp (one per kernel). PFFFT (cpp/third_party/pffft, unchanged) is compiled with the C compiler and
its own flags. Tests: every cpp/src/*/*.test.cpp and cpp/tests/*.test.cpp is a suite of modem_tests (run from the repository root);
cpp/tests/vectors.test.cpp is the suite that checks every cpp/tests/vectors/*.json (one test per file). The test actions run modem_tests --skip slow (the default
set; the slow-tagged sweeps by an explicit command, task 0086). The cross builds run this script's commands inside the docker image (the images
have no Python, porting guide 9 hint): the command list is written to <out>/commands.sh and run there by one `docker run`.
"""
import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import memlimit  # noqa: E402  (task 0096 F2)

CPP_DIR = Path(__file__).resolve().parent
REPO = CPP_DIR.parent
IMAGES = {"armhf": "nanopi-spike-cross", "aarch64": "raspi-spike-cross"}
SIMD_VALUES = ("vext", "neon", "scalar")
WARN = "-Wall -Wextra -Wpedantic -Wshadow -Werror"
ARM = "-mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard"
SIMD_DEFS = {"scalar": "-DMODEM_SIMD_ID=0", "vext": "-DMODEM_SIMD_ID=1 -DMODEM_HAVE_VEXT", "neon": "-DMODEM_SIMD_ID=2 -DMODEM_HAVE_VEXT -DMODEM_HAVE_NEON"}
PFFFT_DEFS = {"scalar": "-DPFFFT_SIMD_DISABLE", "neon": "-DPFFFT_ENABLE_NEON", "vext": ""}
PY_SOURCE = CPP_DIR / "python" / "modem_native.cpp"
ACTIONS = ("test", "build", "release", "tsan", "coverage", "cross", "cross-test", "cross-a64", "cross-a64-test", "clean")


def die(msg, code=2):
    print(f"build.py: {msg}", file=sys.stderr)
    sys.exit(code)


def parse(argv):
    ap = argparse.ArgumentParser(prog="build.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", nargs="?", default="test", choices=ACTIONS)
    ap.add_argument("--simd", default=os.environ.get("MODEM_SIMD", ""))
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--build-dir", default=str(CPP_DIR / "build"))
    ap.add_argument("--fp-contract", default="fast", choices=("fast", "off"))
    ap.add_argument("--define", action="append", default=[])
    ap.add_argument("--mem-limit-gib", type=float, default=memlimit.default_gib())
    a = ap.parse_args(argv)
    if a.mem_limit_gib <= 0:
        die("--mem-limit-gib must be positive")
    for d in a.define:
        if not re.fullmatch(r"[A-Za-z0-9_=]+", d):
            die("--define takes NAME or NAME=VALUE")
    if a.simd and a.simd not in SIMD_VALUES:
        die(f"--simd must be {', '.join(SIMD_VALUES[:-1])} or {SIMD_VALUES[-1]}")
    a.build_dir = Path(a.build_dir).resolve() if not Path(a.build_dir).is_absolute() else Path(a.build_dir)
    return a


def config(a):
    """target, compilers, flags of the action (the same strings as cpp/build.py)."""
    native_arm = os.uname().machine.startswith("armv7") or os.uname().machine == "armv8l"
    act = a.action.replace("-test", "")
    if act in ("test", "build"):
        c = dict(target="native-asan", cxx=os.environ.get("CXX", "g++"), cc=os.environ.get("CC", "gcc"), ar="ar",
                 flags="-O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -DMODULE_DEBUG", ldflags="-fsanitize=address,undefined")
    elif act == "tsan":
        c = dict(target="native-tsan", cxx=os.environ.get("CXX", "g++"), cc=os.environ.get("CC", "gcc"), ar="ar",
                 flags="-O1 -g -fsanitize=thread -fno-omit-frame-pointer -DMODULE_DEBUG", ldflags="-fsanitize=thread")
    elif act == "coverage":     # task 0086 C: gcov; --wrap=abort lets the shim dump the counters of an aborting child (assert_aborts) before it dies
        c = dict(target="native-cov", cxx=os.environ.get("CXX", "g++"), cc=os.environ.get("CC", "gcc"), ar="ar",
                 flags="-O0 -g --coverage -DMODULE_DEBUG", ldflags="--coverage -Wl,--wrap=abort")
    elif act == "release":
        c = dict(target="native-release", cxx=os.environ.get("CXX", "g++"), cc=os.environ.get("CC", "gcc"), ar="ar", flags="-O3 -fPIC", ldflags="")   # -fPIC: the Python extension links the archive
    elif act == "cross":
        c = dict(target="armhf", cxx="arm-linux-gnueabihf-g++", cc="arm-linux-gnueabihf-gcc", ar="arm-linux-gnueabihf-ar", flags=f"-O3 {ARM}", ldflags="-static",
                 image=IMAGES["armhf"], qemu="qemu-arm")
    else:   # cross-a64: NEON is part of the ISA (no -mfpu); GCC's default -ffp-contract=fast unless --fp-contract off (task 0078 item 1d)
        c = dict(target="aarch64", cxx="aarch64-linux-gnu-g++", cc="aarch64-linux-gnu-gcc", ar="aarch64-linux-gnu-ar",
                 flags=f"-O3 -mcpu=cortex-a72 -ffp-contract={a.fp_contract}", ldflags="-static", image=IMAGES["aarch64"], qemu="qemu-aarch64")
    if native_arm and "image" not in c and act != "cross":
        c["flags"] += f" {ARM}"
    c["docker"] = "image" in c
    c["run_tests"] = a.action in ("test", "coverage", "cross-test", "cross-a64-test")
    return c


def sources(simd, root):
    lib = list(sorted((root / "generated").glob("*.cpp")))     # generated sources (the ErrorCode name table, task 0081 B4)
    for f in sorted((root / "src").glob("*/*.cpp")):
        n = f.name
        if n.endswith(".test.cpp"):
            continue
        if n.endswith("_kernel_vext.cpp"):
            if simd != "scalar":
                lib.append(f)
        elif n.endswith("_kernel_neon.cpp"):
            if simd == "neon":
                lib.append(f)
        elif "_select_" in n:
            if n.endswith(f"_select_{simd}.cpp"):
                lib.append(f)
        else:
            lib.append(f)
    test_lib = [f for f in sorted((root / "tests").glob("*.cpp")) if not f.name.endswith(".test.cpp")]
    all_tests = sorted((root / "src").glob("*/*.test.cpp")) + sorted((root / "tests").glob("*.test.cpp"))
    # task 0081 B5/B6, task 0082: every test file includes the test framework and is a suite of the one test program (modem_tests)
    fw_tests = [f for f in all_tests if '#include "test_framework.h"' in f.read_text()]
    programs = [f for f in all_tests if f not in fw_tests] + sorted((root / "tools").glob("*.cpp"))
    return lib, test_lib, [p for p in programs if p.is_file()], fw_tests


def is_test_code(f):
    """Test code compiles with exceptions (style guide 9.1 / 9.3): the test files, the test utilities, the framework; the library and the tools without."""
    parts = f.parts
    return f.name.endswith(".test.cpp") or "tests" in parts or "test_framework" in parts


def objname(out, f, root):
    rel = str(f.relative_to(root)).replace("/", "__")
    return out / "obj" / f"{rel}.o"


MULTIARCH = {"armhf": "arm-linux-gnueabihf", "aarch64": "aarch64-linux-gnu"}


def have_alsa(a, c):
    """Task 0097 G.1: does this build get the real ALSA table (cpp/src/transceiver/alsa_os_real.cpp, compiled under -DMODEM_HAVE_ALSA)? An explicit
    --define MODEM_HAVE_ALSA says yes (and a missing header then fails the compile, which is the point). The cross images carry libasound2-dev (checked by a read-only
    compile in each image, 2026-12-19; Debian has no libasound.a, so a program that refers to alsa_os_real() is linked dynamically, see plan()). A native build
    probes the compiler for <alsa/asoundlib.h> and the library: without them the build has the fake-only path (the tests run, the real table is not built)."""
    if "MODEM_HAVE_ALSA" in a.define:
        return True
    if c["docker"]:
        return True
    probe = subprocess.run([c["cxx"], "-x", "c++", "-", "-lasound", "-o", os.devnull], input="#include <alsa/asoundlib.h>\nint main(){snd_pcm_t*p=0;return snd_pcm_close(p);}\n",
                           capture_output=True, text=True)
    return probe.returncode == 0


def plan(a, c, simd):
    """All commands of the build, with the paths as the compilers see them (inside the container for the cross builds)."""
    root = Path("/work") / "cpp" if c["docker"] else CPP_DIR
    out_host = a.build_dir / f"{c['target']}-{simd}"
    out = Path("/work") / out_host.relative_to(REPO) if c["docker"] else out_host
    pf = root / "third_party" / "pffft"
    alsa = have_alsa(a, c)
    defs = SIMD_DEFS[simd] + "".join(f" -D{d}" for d in a.define) + (" -DMODEM_HAVE_ALSA" if alsa and "MODEM_HAVE_ALSA" not in a.define else "")
    cxxflags = f"-std=c++17 {WARN} -fno-exceptions -fno-rtti -I{root}/src -I{root}/generated -I{root}/tests -I{pf} {c['flags']} {defs}"
    test_cxxflags = f"-std=c++17 {WARN} -I{root}/src -I{root}/generated -I{root}/tests -I{root}/test_framework -I{pf} {c['flags']} {defs}"
    cflags_pffft = f"-std=gnu11 -w {c['flags']} {PFFFT_DEFS[simd]} -I{pf}".replace("  ", " ")
    lib, test_lib, programs, fw_tests = sources(simd, CPP_DIR)
    fw = [CPP_DIR / "test_framework" / "test_framework.cpp", CPP_DIR / "test_framework" / "main.cpp"]
    selftest = [CPP_DIR / "test_framework" / "selftest" / f for f in ("example.test.cpp", "failing.test.cpp", "bad_tag.test.cpp")]
    if c["docker"]:     # the source lists are made on the host; their paths are mapped to /work
        m = lambda f: root / f.relative_to(CPP_DIR)
        lib, test_lib, programs, fw_tests, fw, selftest = ([m(f) for f in x] for x in (lib, test_lib, programs, fw_tests, fw, selftest))
    shim = None
    if a.action == "coverage":      # library, test code and modem_tests only; the gcov abort shim is generated into the build directory
        programs = []
        shim = out_host / "cov_abort_shim.cpp"
        out_host.mkdir(parents=True, exist_ok=True)
        shim.write_text('extern "C" void __gcov_dump(void);\nextern "C" [[noreturn]] void __real_abort(void);\nextern "C" [[noreturn]] void __wrap_abort(void) { __gcov_dump(); __real_abort(); }\n')
    compiles = [f"{c['cxx']} {test_cxxflags if is_test_code(f) else cxxflags} -c {f} -o {objname(out, f, root)}" for f in lib + test_lib + programs + fw_tests + fw + selftest]
    if shim:
        compiles.append(f"{c['cxx']} -std=c++17 -c {shim} -o {out}/obj/cov_abort_shim.o")
    compiles += [f"{c['cc']} {cflags_pffft} -c {pf}/{n} -o {out}/obj/third_party__pffft__{n}.o" for n in ("pffft.c", "pffft_common.c")]
    lib_obj = [objname(out, f, root) for f in lib] + [out / "obj" / "third_party__pffft__pffft.c.o", out / "obj" / "third_party__pffft__pffft_common.c.o"]
    test_obj = [objname(out, f, root) for f in test_lib]
    archives = [f"{c['ar']} rcs {out}/libmodem.a {' '.join(map(str, lib_obj))}", f"{c['ar']} rcs {out}/libmodem_test.a {' '.join(map(str, test_obj))}"]
    links = []
    for f in programs:
        ld, libs = c["ldflags"], ""
        if alsa and "alsa_os_real" in (CPP_DIR / f.relative_to(root)).read_text():   # task 0097 G.1: a program with the real ALSA table links libasound dynamically (libstdc++ and libgcc stay static)
            ld = ld.replace("-static", "-static-libstdc++ -static-libgcc")
            libs = " -lasound" + (f" -L/usr/lib/{MULTIARCH[c['target']]}" if c["docker"] else "")
        links.append(f"{c['cxx']} {ld} {c['flags']} {objname(out, f, root)} {out}/libmodem_test.a {out}/libmodem.a{libs} -o {out}/bin/{f.name[:-4]}".replace("  ", " "))
    # the framework programs: the test objects linked directly, never through an archive (style guide 9.3, traps)
    fw_obj = " ".join(str(objname(out, f, root)) for f in fw)
    xo = f"{out}/obj/cov_abort_shim.o " if shim else ""
    links.append(f"{c['cxx']} {c['ldflags']} {c['flags']} {' '.join(str(objname(out, f, root)) for f in fw_tests)} {fw_obj} {out}/libmodem_test.a {out}/libmodem.a "
                 f"{xo}-pthread -o {out}/bin/modem_tests".replace("  ", " "))
    for f, name in zip(selftest, ("framework_selftest", "framework_failing", "framework_bad_tag")):
        links.append(f"{c['cxx']} {c['ldflags']} {c['flags']} {objname(out, f, root)} {fw_obj} {xo}-pthread -o {out}/bin/{name}".replace("  ", " "))
    links.append(f"{c['cxx']} {c['ldflags']} {c['flags']} {fw_obj} {xo}-pthread -o {out}/bin/framework_empty".replace("  ", " "))
    tests = [f"{out}/bin/{f.name[:-4]}" for f in programs if f.name.endswith(".test.cpp")] + [f"{out}/bin/modem_tests --skip slow", f"{out}/bin/framework_selftest"]
    # task 0086 B.4: every test action runs the default set; the slow-tagged sweeps (exhaustive layout sweep, larger hostile-header set) are run by an
    # explicit command (docs/cpp-port/review-package-0086.md: modem_tests --suite LayoutSweep --suite HeaderSweep --only slow)
    if a.action == "coverage":
        tests = [f"{out}/bin/modem_tests --skip slow"]   # the slow-tagged sweeps are not skipped by default; they need hours at -O0 --coverage:
    if a.action == "release" and PY_SOURCE.is_file():       # task 0096 B: the Python extension modem_native (raw CPython C API), native release only
        import sysconfig
        inc = sysconfig.get_paths()["include"]
        if (Path(inc) / "Python.h").is_file():
            obj = out / "obj" / "python__modem_native.cpp.o"
            compiles.append(f"{c['cxx']} {cxxflags} -Wno-missing-field-initializers -Wno-cast-function-type -isystem {inc} -c {PY_SOURCE} -o {obj}")
            links.append(f"mkdir -p {out}/lib && {c['cxx']} -shared {c['flags']} {obj} {out}/libmodem.a -pthread{' -lasound' if alsa else ''} -o {out}/lib/modem_native{sysconfig.get_config_var('EXT_SUFFIX')}")
        else:
            print(f"build.py: Python.h not found in {inc}: the extension modem_native is not built", file=sys.stderr)
    return dict(out_host=out_host, out=out, cxxflags=cxxflags, cflags_pffft=cflags_pffft, n_lib=len(lib), n_prog=len(programs) + 5, compiles=compiles,
                archives=archives, links=links, tests=tests)


# ------------------------------------------------------------------ native: run the commands here
def run_parallel(cmds, jobs):
    def one(cmd):
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        return cmd, r.returncode, r.stdout + r.stderr
    ok = True
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        for cmd, rc, text in ex.map(one, cmds):
            if text:
                sys.stdout.write(text)
            if rc != 0:
                ok = False
    return ok


def native(a, c, simd, p):
    for tool in (c["cxx"], c["cc"]):
        if shutil.which(tool) is None:
            die(f"compiler {tool} not found" + (" (PFFFT is C)" if tool == c["cc"] else ""), 3)
    if simd == "neon":
        probe = subprocess.run([c["cxx"], *shlex.split(c["flags"]), "-x", "c++", "-", "-o", os.devnull], input="#include <arm_neon.h>\nint main(){return vgetq_lane_s16(vdupq_n_s16(0),0);}\n",
                               capture_output=True, text=True)
        if probe.returncode != 0:
            die("MODEM_SIMD=neon needs an ARM compiler with NEON (use: python3 cpp/build.py cross)")
    (p["out_host"] / "obj").mkdir(parents=True, exist_ok=True)
    (p["out_host"] / "bin").mkdir(parents=True, exist_ok=True)
    print(f"== {c['target']} MODEM_SIMD={simd}: {subprocess.run([c['cxx'], '--version'], capture_output=True, text=True).stdout.splitlines()[0]}")
    print(f"   flags: {p['cxxflags']}")
    print("   test code (*.test.cpp, cpp/tests, cpp/test_framework): the same without -fno-exceptions -fno-rtti, plus -I cpp/test_framework")
    print(f"   PFFFT flags: {p['cflags_pffft']}")
    t0 = time.time()
    if not run_parallel(p["compiles"], a.jobs):
        die("compile FAILED", 1)
    for f in ("libmodem.a", "libmodem_test.a"):
        (p["out_host"] / f).unlink(missing_ok=True)
    for cmd in p["archives"]:
        if subprocess.run(cmd, shell=True).returncode != 0:
            die("archive FAILED", 1)
    for cmd in p["links"]:
        if subprocess.run(cmd, shell=True).returncode != 0:
            die(f"link of {cmd.rsplit('/', 1)[-1]} FAILED", 1)
    print(f"   built {p['n_lib']} module sources, {p['n_prog']} programs in {int(time.time() - t0)} s: {p['out_host'] / 'bin'}")
    if not c["run_tests"]:
        return 0
    failed = 0
    sanitizer = "-fsanitize" in c["flags"]
    print(f"   {memlimit.describe(a.mem_limit_gib, sanitizer)}")
    for t in p["tests"]:
        if memlimit.run(t, a.mem_limit_gib, sanitizer, shell=True, cwd=REPO) != 0:
            print(f"FAILED: {t.split()[0].rsplit('/', 1)[-1]}", file=sys.stderr)
            failed += 1
    print(f"== {c['target']} MODEM_SIMD={simd}: {len(p['tests'])} test programs, {failed} failed")
    return 0 if failed == 0 else 1


# ------------------------------------------------------------------ cross: the same commands in one container
def cross(a, c, simd, p):
    if shutil.which("docker") is None:
        die(f"docker not found (cross build needs the image {c['image']})", 3)
    try:
        a.build_dir.relative_to(REPO)
    except ValueError:
        die("--build-dir must be inside the repository for the cross build")
    (p["out_host"] / "obj").mkdir(parents=True, exist_ok=True)
    (p["out_host"] / "bin").mkdir(parents=True, exist_ok=True)
    out = p["out"]
    lines = ["set -u", f'echo "== {c["target"]} MODEM_SIMD={simd}: $({c["cxx"]} --version | head -1)"', f"echo {shlex.quote('   flags: ' + p['cxxflags'])}",
             f"echo {shlex.quote('   PFFFT flags: ' + p['cflags_pffft'])}"]
    if simd == "neon":
        lines.append(f"echo '#include <arm_neon.h>\nint main(){{return vgetq_lane_s16(vdupq_n_s16(0),0);}}' | {c['cxx']} {c['flags']} -x c++ - -o /dev/null "
                     "|| { echo 'build.py: MODEM_SIMD=neon needs an ARM compiler with NEON' >&2; exit 2; }")
    (p["out_host"] / "compile.list").write_text("\n".join(p["compiles"]) + "\n")
    lines += ["t0=$(date +%s)", f"xargs -P {a.jobs} -I{{}} bash -c '{{}} || exit 255' < {out}/compile.list || {{ echo 'build.py: compile FAILED' >&2; exit 1; }}",
              f"rm -f {out}/libmodem.a {out}/libmodem_test.a"]
    lines += [f"{cmd} || exit 1" for cmd in p["archives"]]
    lines += [f"{cmd} || {{ echo 'build.py: link FAILED' >&2; exit 1; }}" for cmd in p["links"]]
    lines.append(f'echo "   built {p["n_lib"]} module sources, {p["n_prog"]} programs in $(( $(date +%s) - t0 )) s: {out}/bin"')
    if c["run_tests"]:
        lines += ["failed=0"] + [f"{c['qemu']} {t} || {{ echo 'FAILED: {t.rsplit('/', 1)[-1]}' >&2; failed=$((failed + 1)); }}" for t in p["tests"]]
        lines += [f'echo "== {c["target"]} MODEM_SIMD={simd}: {len(p["tests"])} test programs, $failed failed"', '[ "$failed" = 0 ]']
    script = p["out_host"] / "commands.sh"
    script.write_text("\n".join(lines) + "\n")
    cmd = ["docker", "run", "--rm", "-v", f"{REPO}:/work", "-w", "/work", "-u", f"{os.getuid()}:{os.getgid()}", *memlimit.docker_args(a.mem_limit_gib), c["image"], "bash", f"{out}/commands.sh"]
    return subprocess.run(cmd).returncode


def main(argv=None):
    a = parse(sys.argv[1:] if argv is None else argv)
    if a.action == "clean":
        shutil.rmtree(a.build_dir, ignore_errors=True)
        return 0
    c = config(a)
    simd = a.simd or ("neon" if c["docker"] else "vext")
    p = plan(a, c, simd)
    return cross(a, c, simd, p) if c["docker"] else native(a, c, simd, p)


if __name__ == "__main__":
    sys.exit(main())
