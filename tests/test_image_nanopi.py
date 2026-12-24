# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Static checks of the board image tree image/nanopi (task 0062 item 1); no board, no root."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "image" / "nanopi"


def test_scripts_parse():
    for name in ("apply.sh", "verify.sh", "i2s/i2s0-loop.sh", "i2s/i2s0-regs.sh", "i2s/i2s0-rebind.sh"):
        subprocess.run(["bash", "-n", str(ROOT / name)], check=True)


def test_every_file_is_in_the_change_table():
    readme = (ROOT / "README.md").read_text()
    for f in (ROOT / "files").rglob("*"):
        if f.is_file():
            rel = "files/" + str(f.relative_to(ROOT / "files"))
            assert rel in readme, f"{rel} has no row in README.md"


def test_kernel_args_and_packages_are_documented():
    readme = (ROOT / "README.md").read_text()
    args = [l.strip() for l in (ROOT / "kernel-args.txt").read_text().splitlines()
            if l.strip() and not l.startswith("#")]
    assert "rt_group_sched=0" in args
    for a in args:
        assert re.fullmatch(r"[\w.\-]+(=[\w.,\-]+)?", a), a
        assert a in readme, f"kernel argument {a} not in README.md"
    for line in (ROOT / "packages.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, scope = line.split()[:2]
            assert scope in ("image", "test", "i2s"), line
    assert "cpufrequtils " not in (ROOT / "packages.txt").read_text().replace("cpufrequtils)", "")


def test_governor_and_sudoers():
    cf = (ROOT / "files/etc/default/cpufrequtils").read_text()
    assert "GOVERNOR=performance" in cf.splitlines()
    sudo = (ROOT / "files/etc/sudoers.d").iterdir()
    for f in sudo:
        assert "." not in f.name  # sudo skips names with a dot
        assert f.read_text().strip() == "klaus ALL=(ALL) NOPASSWD: /usr/bin/cpupower frequency-set -g performance"


def test_i2s_overlay_marked_not_applied():
    dts = (ROOT / "i2s/sx1255-i2s0.dts").read_text()
    assert "NOT APPLIED YET" in dts
    for key in ("i2s0_pins", "mclk-fs", "dai-tdm-slot-width = <24>", "bitclock-master"):
        assert key in dts


def test_apply_check_refuses_without_board(tmp_path):
    # on the PC there is no nanopineo armbian-release: apply.sh must refuse (exit 2) and change nothing
    r = subprocess.run(["bash", str(ROOT / "apply.sh"), "--check"], capture_output=True, text=True)
    assert r.returncode == 2 and "refused" in r.stderr


def test_kernel_args_two_isolated_cores():
    args = [l.strip() for l in (ROOT / "kernel-args.txt").read_text().splitlines()
            if l.strip() and not l.startswith("#")]
    assert "isolcpus=2-3" in args and "irqaffinity=0-1" in args
    assert not any(a in args for a in ("isolcpus=3", "irqaffinity=0-2"))
    keys = [a.split("=")[0] for a in args]
    assert len(keys) == len(set(keys)), "a kernel-argument key appears twice"
    # apply.sh replaces same-key tokens instead of adding a second one
    assert 'key=${tok%%=*}' in (ROOT / "apply.sh").read_text()


def test_loopback_overlay_h3_master():
    dts = (ROOT / "i2s/sx1255-i2s0-loopback.dts").read_text()
    assert dts.splitlines()[0] == "// H3 master, loopback only, NOT the SX1255 configuration."
    assert "NOT APPLIED YET" in dts
    nocomment = "\n".join(l for l in dts.splitlines() if not l.lstrip().startswith("//"))
    for key in ("i2s0_pins", "simple-audio-card,mclk-fs = <128>", "dai-tdm-slot-width = <32>",
                'compatible = "test-codec"', "bitclock-master = <&loop_cpu_dai>",
                "frame-master = <&loop_cpu_dai>", "loop_cpu_dai: simple-audio-card,cpu"):
        assert key in nocomment, key
    assert "dai-tdm-slot-width = <24>" not in nocomment  # 24-bit slots give LRCK 256 kHz as master


def test_apply_loopback_option_and_exclusivity(tmp_path):
    apply = (ROOT / "apply.sh").read_text()
    assert "--with-i2s-loopback" in apply and "i2s0-loop.sh" in apply
    r = subprocess.run(["bash", str(ROOT / "apply.sh"), "--with-i2s", "--with-i2s-loopback"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "exclusive" in r.stderr
    verify = (ROOT / "verify.sh").read_text()
    assert "--with-i2s-loopback" in verify and "/proc/asound/cards" in verify
    readme = (ROOT / "README.md").read_text()
    assert "apply.sh --with-i2s-loopback" in readme and "H3 master, loopback only" in readme
    assert "isolcpus=2-3" in (ROOT / "jitter-matrix.md").read_text()


def test_loop_helper_parses_and_refuses_without_root():
    helper = ROOT / "i2s/i2s0-loop.sh"
    subprocess.run(["bash", "-n", str(helper)], check=True)
    assert helper.stat().st_mode & 0o111
    r = subprocess.run(["bash", str(helper), "frobnicate"], capture_output=True, text=True)
    assert r.returncode == 2


def test_dma_irq_service_core_parameter():
    """Task 0065 item 1(b): one interrupt service with the core as a parameter (default 2), installed but not enabled by
    apply.sh, ExecStop restores cores 0-1; the core-3 files of task 0064 are obsolete and removed by apply.sh."""
    sh = ROOT / "files/usr/local/sbin/i2s-dma-irq.sh"
    unit = (ROOT / "files/etc/systemd/system/i2s-dma-irq.service").read_text()
    default = (ROOT / "files/etc/default/i2s-dma-irq").read_text()
    subprocess.run(["sh", "-n", str(sh)], check=True)
    assert sh.stat().st_mode & 0o111
    body = sh.read_text()
    assert "1c02000\\.dma-controller" in body and "smp_affinity_list" in body and "/etc/default/i2s-dma-irq" in body
    assert not re.search(r"/proc/irq/30\b", body), "IRQ number must be looked up by name"
    assert "--restore" in body and "echo 0-1" in body and "chrt -o -p 0" in body
    assert "I2S_DMA_IRQ_CPU=2" in default and re.search(r"^I2S_DMA_KSOFTIRQD_FIFO=$", default, re.M)
    assert unit.startswith("# apply.sh: install only")
    assert "ExecStart=/usr/local/sbin/i2s-dma-irq.sh" in unit and "ExecStop=/usr/local/sbin/i2s-dma-irq.sh --restore" in unit
    apply = (ROOT / "apply.sh").read_text()
    assert "^# apply.sh: install only" in apply and "obsolete.txt" in apply and "systemctl disable --now" in apply
    obsolete = (ROOT / "obsolete.txt").read_text()
    assert "/etc/systemd/system/i2s-dma-irq-core3.service" in obsolete and "/usr/local/sbin/i2s-dma-irq-core3.sh" in obsolete
    assert not (ROOT / "files/etc/systemd/system/i2s-dma-irq-core3.service").exists()
    verify = (ROOT / "verify.sh").read_text()
    assert "effective_affinity_list" in verify and "i2s-dma-irq.service" in verify and "obsolete.txt" in verify
    readme = (ROOT / "README.md").read_text()
    assert "systemctl enable --now i2s-dma-irq.service" in readme and "systemctl disable --now i2s-dma-irq.service" in readme
    assert "i2s-dma-irq.service" in (ROOT / "jitter-matrix.md").read_text()


def test_rebind_helper():
    """Task 0065 item 4(a), E6: root only, refuses while a PCM is open, touches only the sun4i-i2s binding of 1c22000.i2s."""
    helper = ROOT / "i2s/i2s0-rebind.sh"
    text = helper.read_text()
    assert helper.stat().st_mode & 0o111
    assert "/sys/bus/platform/drivers/sun4i-i2s" in text and "1c22000.i2s" in text
    assert '"$DRV/unbind"' in text and '"$DRV/bind"' in text and "/dev/snd/pcm*" in text
    assert "devmem" not in text and "/dev/mem" not in text
    if subprocess.run(["id", "-u"], capture_output=True, text=True).stdout.strip() != "0":
        assert subprocess.run(["bash", str(helper)], capture_output=True, text=True).returncode == 2
    assert "i2s0-rebind.sh" in (ROOT / "apply.sh").read_text() and "i2s0-rebind.sh" in (ROOT / "verify.sh").read_text()


def test_regs_helper_read_only():
    """Task 0064 E5: the dump never writes a register and never reads the FIFO data registers."""
    helper = ROOT / "i2s/i2s0-regs.sh"
    text = helper.read_text()
    assert helper.stat().st_mode & 0o111
    assert "O_RDONLY" in text and "PROT_READ" in text
    assert "O_RDWR" not in text and "PROT_WRITE" not in text and "pack_into" not in text
    offsets = {int(x, 16) for x in re.findall(r'", (0x[0-9A-F]{2})\)', text)}
    assert 0x10 not in offsets and 0x20 not in offsets and 0x28 in offsets and 0x2C in offsets
    r = subprocess.run(["bash", str(helper)], capture_output=True, text=True)
    assert r.returncode == 2
    assert "i2s0-regs.sh" in (ROOT / "apply.sh").read_text() and "i2s0-regs.sh" in (ROOT / "verify.sh").read_text()


def test_threadirqs_removed():
    """Task 0064 item 3c: threadirqs does not work on 6.18.60 armhf (removed); verify.sh fails if it is back."""
    args = [l.strip() for l in (ROOT / "kernel-args.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
    assert "threadirqs" not in args
    assert "threadirqs on the kernel command line" in (ROOT / "verify.sh").read_text()
    assert "| 5b (task 0064 item 3c)" in (ROOT / "jitter-matrix.md").read_text()


def test_shipped_memlock_not_applied():
    """Task 0066 item 6: memlock for the future service user lives in shipped/, which apply.sh / verify.sh never read."""
    f = ROOT / "shipped" / "etc" / "security" / "limits.d" / "90-modem-memlock.conf"
    text = f.read_text()
    assert "NOT APPLIED" in text
    lines = [l.split() for l in text.splitlines() if l.strip() and not l.startswith("#")]
    assert sorted(l[1] for l in lines) == ["hard", "soft"]
    for user, _, item, value in lines:
        assert user == "MODEM_SERVICE_USER" and item == "memlock" and int(value) == 65536
    assert not (ROOT / "files" / "etc" / "security" / "limits.d" / "90-modem-memlock.conf").exists()
    assert not list((ROOT / "files").rglob("*memlock*"))
    for script in ("apply.sh", "verify.sh"):
        assert "shipped" not in (ROOT / script).read_text()
    assert "klaus - rtprio 80" in (ROOT / "files/etc/security/limits.d/99-klaus-rtprio.conf").read_text()
    readme = (ROOT / "README.md").read_text()
    assert "shipped/etc/security/limits.d/90-modem-memlock.conf" in readme and "not applied: for the shipped image" in readme


def test_slave32_overlay_and_options(tmp_path):
    """Task 0068 item 4: SX1255 slave overlay, 32-bit slots, 150 kS/s; opt-in only, exclusive, not applied."""
    import shutil
    path = ROOT / "i2s/sx1255-i2s0-slave32.dts"
    dts = path.read_text()
    assert "NOT APPLIED YET" in dts and "waits for a clock that is not there" in dts
    assert "0x12 IISM = 0x22" in dts and "0x13 DIG_BRIDGE = 0x2C" in dts and "38.4 MHz" in dts
    nocomment = "\n".join(l for l in dts.splitlines() if not l.lstrip().startswith("//"))
    for key in ("i2s0_pins", "simple-audio-card,mclk-fs = <128>", "dai-tdm-slot-width = <32>",
                "dai-tdm-slot-num = <2>", 'compatible = "test-codec"',
                "bitclock-master = <&sx1255_dai>", "frame-master = <&sx1255_dai>",
                "sx1255_dai: simple-audio-card,codec"):
        assert key in nocomment, key
    assert "dai-tdm-slot-width = <24>" not in nocomment
    assert "<&i2s0>;\n\t\t\t\t\tdai-tdm" in nocomment and "bitclock-master = <&loop" not in nocomment
    if shutil.which("dtc"):
        r = subprocess.run(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o", str(tmp_path / "o.dtbo"), str(path)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    apply = (ROOT / "apply.sh").read_text()
    verify = (ROOT / "verify.sh").read_text()
    assert "--with-i2s-slave32" in apply and "--with-i2s-slave32" in verify and "sx1255-i2s0-slave32" in verify
    for opts in (["--with-i2s", "--with-i2s-slave32"], ["--with-i2s-loopback", "--with-i2s-slave32"]):
        r = subprocess.run(["bash", str(ROOT / "apply.sh"), *opts], capture_output=True, text=True)
        assert r.returncode == 2 and "exclusive" in r.stderr
    for f in ("apply.sh", "verify.sh"):
        assert subprocess.run(["bash", "-n", str(ROOT / f)]).returncode == 0
    readme = (ROOT / "README.md").read_text()
    row = [l for l in readme.splitlines() if l.startswith("| 2026-11-16 |") and "sx1255-i2s0-slave32" in l]
    assert len(row) == 1 and "**not applied**" in row[0]
