#!/usr/bin/env python3
"""Host-side regression tests for Redmi AX3000 performance, NSS parity, and memory optimizations.

Exercises real scripts, Make evaluation, kconfig merging, patch application, and
compiled C behavior with ASan/UBSan. No router access is performed.
"""

from pathlib import Path
import os
import re
import subprocess
import tempfile
import textwrap


ROOT = Path(__file__).resolve().parents[2]


def test_ecm_256m_profile_makefile():
    makefile = (ROOT / "package/kernel/qca-nss-ecm/Makefile").read_text()
    match = re.search(r"ECM_256M_PROFILE=(\$\([^\n]+)", makefile)
    assert match, "ECM_256M_PROFILE assignment missing from qca-nss-ecm/Makefile"
    expr = match.group(1)
    assert "CONFIG_ATH11K_MEM_PROFILE_256M" not in makefile, (
        "Dead CONFIG_ATH11K_MEM_PROFILE_256M symbol still referenced in qca-nss-ecm/Makefile"
    )
    assert "CONFIG_NSS_MEM_PROFILE_LOW" in makefile
    assert "CONFIG_ATH11K_NSS_MEM_PROFILE_256M" in makefile

    cases = [
        ({}, "n"),
        ({"CONFIG_NSS_MEM_PROFILE_LOW": "y"}, "y"),
        ({"CONFIG_ATH11K_NSS_MEM_PROFILE_256M": "y"}, "y"),
        ({"CONFIG_NSS_MEM_PROFILE_LOW": "y", "CONFIG_ATH11K_NSS_MEM_PROFILE_256M": "y"}, "y"),
    ]
    with tempfile.TemporaryDirectory(prefix="ecm-mk-test-") as tmp:
        mk = Path(tmp) / "eval.mk"
        mk.write_text(f"VAL:={expr}\nall:\n\t@printf '%s' '$(VAL)'\n")
        for vars_map, expected in cases:
            cmd = ["make", "-s", "-f", str(mk)] + [f"{k}={v}" for k, v in vars_map.items()]
            res = subprocess.run(cmd, text=True, capture_output=True, check=True)
            assert res.stdout == expected, (vars_map, res.stdout, expected)
    print("PASS ECM Makefile: ECM_256M_PROFILE resolves y/n via live 256M symbols")


def test_profile_and_kconfig_merge():
    profile = (ROOT / "configs/redmi-ax3000-nss-wifi.config").read_text()
    assert "CONFIG_ATH11K_MEM_PROFILE_256M=" not in profile, "Dead symbol left in profile"
    assert "CONFIG_NSS_MEM_PROFILE_LOW=y" in profile
    assert "CONFIG_ATH11K_NSS_MEM_PROFILE_256M=y" in profile
    assert "CONFIG_KERNEL_ZRAM_BACKEND_LZO=y" in profile
    assert "CONFIG_KERNEL_ZRAM_BACKEND_ZSTD=y" in profile
    assert "CONFIG_KERNEL_ZRAM_DEF_COMP_ZSTD=y" in profile
    assert "CONFIG_KERNEL_CGROUPS=y" in profile
    assert "CONFIG_KERNEL_CGROUP_BPF=y" in profile
    assert "# CONFIG_KERNEL_MEMCG is not set" in profile
    assert "# CONFIG_KERNEL_CGROUP_SCHED is not set" in profile
    assert "# CONFIG_KERNEL_BLK_CGROUP is not set" in profile
    assert "# CONFIG_KERNEL_KEYS is not set" in profile
    assert "# CONFIG_KERNEL_MPTCP is not set" in profile
    assert "# CONFIG_KERNEL_NF_CONNTRACK_TIMEOUT is not set" in profile
    assert "CONFIG_KERNEL_SQUASHFS_FRAGMENT_CACHE_SIZE=2" in profile
    assert "# CONFIG_KERNEL_PREEMPT_NONE is not set" in profile
    assert "# CONFIG_KERNEL_PREEMPT_VOLUNTARY is not set" in profile
    assert "CONFIG_KERNEL_PREEMPT=y" in profile
    assert "CONFIG_TARGET_SQUASHFS_BLOCK_SIZE=64" in profile
    assert "# CONFIG_KERNEL_KALLSYMS is not set" in profile
    assert "# CONFIG_KERNEL_DEVMEM is not set" in profile
    assert "# CONFIG_NSS_DRV_LSO_RX_ENABLE is not set" in profile
    assert "CONFIG_NSS_DRV_LSO_RX_ENABLE=y" not in profile
    assert "# CONFIG_NSS_DRV_MIRROR_ENABLE is not set" in profile
    assert "# CONFIG_PACKAGE_kmod-qca-nss-drv-mirror is not set" in profile
    assert "CONFIG_PACKAGE_tc-tiny=y" in profile
    assert "# CONFIG_PACKAGE_tc-full is not set" in profile
    assert "# CONFIG_PACKAGE_MAC80211_DEBUGFS is not set" in profile
    assert "# CONFIG_PACKAGE_MAC80211_MESH is not set" in profile
    assert "CONFIG_PACKAGE_wpad-basic-mbedtls=y" in profile
    assert "# CONFIG_PACKAGE_wpad-openssl is not set" in profile
    assert "CONFIG_PACKAGE_apk-mbedtls=y" in profile
    assert "# CONFIG_PACKAGE_apk-openssl is not set" in profile
    assert "CONFIG_PACKAGE_libustream-mbedtls=y" in profile
    assert "# CONFIG_PACKAGE_libustream-openssl is not set" in profile
    assert "CONFIG_PACKAGE_luci-lib-nixio_notls=y" in profile
    assert "# CONFIG_PACKAGE_luci-lib-nixio_openssl is not set" in profile
    assert "CONFIG_PACKAGE_luci-ssl=y" in profile
    assert "CONFIG_PACKAGE_dnsmasq_full_dhcpv6=y" in profile
    assert "# CONFIG_PACKAGE_dnsmasq_full_dnssec is not set" in profile
    assert "CONFIG_PACKAGE_dnsmasq_full_nftset=y" in profile
    assert "CONFIG_PACKAGE_kmod-nf-conntrack-netlink=y" in profile
    assert "CONFIG_USE_GC_SECTIONS=y" in profile
    assert "CONFIG_USE_LTO=y" not in profile
    assert 'CONFIG_TARGET_OPTIMIZATION="-Os -pipe -mcpu=cortex-a53+crc"' in profile
    assert 'CONFIG_KERNEL_CFLAGS="-mtune=cortex-a53"' in profile
    assert "CONFIG_DROPBEAR_DEFAULT_RECV_WINDOW=65536" in profile
    assert "# CONFIG_PACKAGE_urngd is not set" not in profile
    assert "# CONFIG_DROPBEAR_REEXEC is not set" not in profile
    assert "# CONFIG_PACKAGE_cpufreq is not set" in profile

    # 1. Run OpenWrt's actual scripts/config/conf (--olddefconfig) against Config-kernel.in + zram config.
    with tempfile.TemporaryDirectory(prefix="openwrt-kconf-test-") as tmp:
        t = Path(tmp)
        srcs = [
            "conf.c", "confdata.c", "expr.c", "lexer.lex.c", "menu.c",
            "parser.tab.c", "preprocess.c", "symbol.c", "util.c",
        ]
        subprocess.run(
            ["cc", "-O2", "-I", str(ROOT / "scripts/config")]
            + [str(ROOT / "scripts/config" / s) for s in srcs]
            + ["-o", str(t / "conf")],
            check=True,
        )
        other = (ROOT / "package/kernel/linux/modules/other.mk").read_text()
        zstart = other.index("define KernelPackage/zram/config")
        zend = other.index("endef", zstart)
        zram_kconf = "\n".join(other[zstart:zend].splitlines()[1:])

        kconfig = t / "Kconfig"
        kconfig.write_text(
            'mainmenu "OpenWrt Kernel Config Test"\n'
            "config aarch64\n\tdef_bool y\n"
            "config IPV6\n\tdef_bool y\n"
            "config PACKAGE_kmod-zram\n\tdef_bool y\n"
            + "".join(
                f"config {sym}\n\tdef_bool n\n"
                for sym in (
                    "x86_64", "arm", "arm_v7", "armeb", "i386", "riscv64",
                    "SMALL_FLASH", "LOW_MEMORY_FOOTPRINT", "BUILDBOT", "HOST_OS_MACOS",
                    "TARGET_x86", "TARGET_x86_64", "TARGET_armsr", "TARGET_armsr_armv8",
                    "TARGET_pistachio", "TARGET_bcm27xx", "TARGET_bcm27xx_bcm2709",
                    "TARGET_bcm27xx_bcm2710", "TARGET_bcm27xx_bcm2711", "TARGET_bcm27xx_bcm2712",
                    "TARGET_bcm53xx", "TARGET_ipq806x_chromium", "TARGET_mediatek_filogic",
                    "TARGET_mvebu_cortexa53", "TARGET_mvebu_cortexa72", "TARGET_rockchip",
                    "TARGET_sunxi_cortexa53", "TARGET_microchipsw", "TARGET_uml",
                )
            )
            + "config DWARVES\n\tbool\n"
            + f'source "{ROOT / "config/Config-kernel.in"}"\n'
            + zram_kconf
            + "\n"
        )
        cfg = t / ".config"
        cfg.write_text(profile)
        res = subprocess.run([str(t / "conf"), "--olddefconfig", str(kconfig)], cwd=t, text=True, capture_output=True)
        assert res.returncode == 0 and res.stderr == "", (res.returncode, res.stderr)
        resolved = set(cfg.read_text().splitlines())

        must_have_openwrt = {
            "CONFIG_KERNEL_CGROUPS=y",
            "CONFIG_KERNEL_CGROUP_BPF=y",
            "# CONFIG_KERNEL_CGROUP_PIDS is not set",
            "# CONFIG_KERNEL_CGROUP_RDMA is not set",
            "# CONFIG_KERNEL_CPUSETS is not set",
            "# CONFIG_KERNEL_CGROUP_CPUACCT is not set",
            "# CONFIG_KERNEL_MEMCG is not set",
            "# CONFIG_KERNEL_CGROUP_SCHED is not set",
            "# CONFIG_KERNEL_BLK_CGROUP is not set",
            "# CONFIG_KERNEL_ELF_CORE is not set",
            "# CONFIG_KERNEL_FANOTIFY is not set",
            "# CONFIG_KERNEL_FHANDLE is not set",
            "# CONFIG_KERNEL_KALLSYMS is not set",
            "# CONFIG_KERNEL_DEVMEM is not set",
            "# CONFIG_KERNEL_KEYS is not set",
            "# CONFIG_KERNEL_POSIX_MQUEUE is not set",
            "# CONFIG_KERNEL_IPV6_SEG6_LWTUNNEL is not set",
            "# CONFIG_KERNEL_NET_L3_MASTER_DEV is not set",
            "# CONFIG_KERNEL_MPTCP is not set",
            "# CONFIG_KERNEL_NF_CONNTRACK_TIMEOUT is not set",
            "# CONFIG_USE_FS_ACL_ATTR is not set",
            "# CONFIG_KERNEL_FS_POSIX_ACL is not set",
            "# CONFIG_KERNEL_UBIFS_FS_SECURITY is not set",
            "CONFIG_KERNEL_SQUASHFS_FRAGMENT_CACHE_SIZE=2",
            "CONFIG_KERNEL_ZRAM_BACKEND_LZO=y",
            "CONFIG_KERNEL_ZRAM_BACKEND_ZSTD=y",
            "CONFIG_KERNEL_ZRAM_DEF_COMP_ZSTD=y",
            "# CONFIG_KERNEL_ZRAM_DEF_COMP_LZORLE is not set",
            # Runtime essentials verified against live router / procd / ujail / c123 / NSS multicast:
            "CONFIG_KERNEL_IO_URING=y",
            "CONFIG_KERNEL_AIO=y",
            "CONFIG_KERNEL_NAMESPACES=y",
            "CONFIG_KERNEL_IPC_NS=y",
            "CONFIG_KERNEL_SECCOMP=y",
            "CONFIG_KERNEL_IP_MROUTE=y",
            "CONFIG_KERNEL_IPV6_MROUTE=y",
            "CONFIG_KERNEL_CC_OPTIMIZE_FOR_PERFORMANCE=y",
            "# CONFIG_KERNEL_PREEMPT_NONE is not set",
            "# CONFIG_KERNEL_PREEMPT_VOLUNTARY is not set",
            "CONFIG_KERNEL_PREEMPT=y",
        }
        missing_ow = must_have_openwrt - resolved
        assert not missing_ow, f"Resolved OpenWrt Kconfig missing expected lines: {sorted(missing_ow)}"
        assert "CONFIG_KERNEL_PREEMPT_RT=y" not in resolved, "PREEMPT_RT must not be enabled"
        assert "CONFIG_KERNEL_MEMCG=y" not in resolved, "MEMCG must not be enabled"
        enabled_cg = [line for line in resolved if line.startswith("CONFIG_KERNEL_CGROUP_") and line.endswith("=y")]
        assert enabled_cg == ["CONFIG_KERNEL_CGROUP_BPF=y"], f"Only CGROUP_BPF should be enabled, got: {enabled_cg}"

        # 2. Simulate include/kernel-defaults.mk target merge + CONFIG_KERNEL_* override append.
        target_cfg = subprocess.run(
            [
                str(ROOT / "scripts/kconfig.pl"),
                "+",
                "+",
                str(ROOT / "target/linux/generic/config-6.18"),
                str(ROOT / "target/linux/qualcommax/config-6.18"),
                str(ROOT / "target/linux/qualcommax/ipq50xx/config-default"),
            ],
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        translated = subprocess.run(
            ["awk", r'/^(#[[:space:]]+)?CONFIG_KERNEL/{sub("CONFIG_KERNEL_","CONFIG_");print}', str(cfg)],
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        (t / "ktarget").write_text(target_cfg)
        (t / "kover").write_text(translated)
        merged = subprocess.run(
            [str(ROOT / "scripts/kconfig.pl"), "+", str(t / "ktarget"), str(t / "kover")],
            text=True,
            capture_output=True,
            check=True,
        ).stdout

    lines = set(merged.splitlines())
    expected_present = {
        "CONFIG_NR_CPUS=2",
        "CONFIG_LOG_BUF_SHIFT=16",
        "CONFIG_HZ=1000",
        "# CONFIG_HZ_100 is not set",
        "# CONFIG_HZ_250 is not set",
        "CONFIG_HZ_1000=y",
        "# CONFIG_PREEMPT_NONE is not set",
        "# CONFIG_PREEMPT_NONE_BUILD is not set",
        "CONFIG_PREEMPT=y",
        "CONFIG_PREEMPT_BUILD=y",
        "CONFIG_PREEMPT_COUNT=y",
        "CONFIG_PREEMPTION=y",
        "CONFIG_PREEMPT_RCU=y",
        "# CONFIG_PREEMPT_VOLUNTARY is not set",
        "# CONFIG_PREEMPT_VOLUNTARY_BUILD is not set",
        "# CONFIG_ARM_PSCI_CPUIDLE is not set",
        "# CONFIG_CPU_IDLE is not set",
        "# CONFIG_CPU_IDLE_GOV_MENU is not set",
        "# CONFIG_CPU_IDLE_GOV_TEO is not set",
        "# CONFIG_CPU_IDLE_MULTIPLE_DRIVERS is not set",
        "# CONFIG_HARDENED_USERCOPY is not set",
        "# CONFIG_HARDENED_USERCOPY_DEFAULT_ON is not set",
        "# CONFIG_LIST_HARDENED is not set",
        "# CONFIG_RANDOMIZE_KSTACK_OFFSET is not set",
        "# CONFIG_WQ_POWER_EFFICIENT_DEFAULT is not set",
        "# CONFIG_ALLOW_DEV_COREDUMP is not set",
        "# CONFIG_ARM64_CNP is not set",
        "# CONFIG_ARM64_PAN is not set",
        "# CONFIG_ARM64_PTR_AUTH is not set",
        "# CONFIG_ARM64_PTR_AUTH_KERNEL is not set",
        "# CONFIG_ARM64_SVE is not set",
        "# CONFIG_ARM64_SW_TTBR0_PAN is not set",
        "# CONFIG_BLK_DEV_LOOP is not set",
        "CONFIG_BPF_JIT_ALWAYS_ON=y",
        "CONFIG_ETHTOOL_NETLINK=y",
        "CONFIG_SYSVIPC=y",
        "CONFIG_SYSVIPC_SYSCTL=y",
        "CONFIG_IPC_NS=y",
        "# CONFIG_UNMAP_KERNEL_AT_EL0 is not set",
        "# CONFIG_COREDUMP is not set",
        "# CONFIG_DEVMEM is not set",
        "# CONFIG_JFFS2_FS is not set",
        "# CONFIG_KALLSYMS is not set",
        "# CONFIG_MTD_CFI is not set",
        "CONFIG_NET_DSA_QCA8K_LEDS_SUPPORT=y",
        "# CONFIG_PINCTRL_SINGLE is not set",
        "# CONFIG_PPS is not set",
        "# CONFIG_PTP_1588_CLOCK is not set",
        "# CONFIG_SQUASHFS_COMPILE_DECOMP_MULTI_PERCPU is not set",
        "CONFIG_SQUASHFS_COMPILE_DECOMP_SINGLE=y",
        "CONFIG_CGROUPS=y",
        "CONFIG_CGROUP_BPF=y",
        "# CONFIG_MEMCG is not set",
        "# CONFIG_CGROUP_SCHED is not set",
        "# CONFIG_BLK_CGROUP is not set",
        "# CONFIG_KEYS is not set",
        "# CONFIG_MPTCP is not set",
        "# CONFIG_NF_CONNTRACK_TIMEOUT is not set",
        "CONFIG_SCHED_MC=y",
        "# CONFIG_SCHED_SMT is not set",
        "# CONFIG_IIO is not set",
        "# CONFIG_MIKROTIK is not set",
        "# CONFIG_MIKROTIK_RB_SYSFS is not set",
        "# CONFIG_MIKROTIK_WLAN_DECOMPRESS_LZ77 is not set",
        "# CONFIG_MTD_NAND_ECC_SW_HAMMING is not set",
        "# CONFIG_MTD_NAND_QCOM is not set",
        "# CONFIG_MTD_RAW_NAND is not set",
        "# CONFIG_MTD_ROUTERBOOT_PARTS is not set",
        "# CONFIG_NVMEM_LAYOUT_MIKROTIK is not set",
        "# CONFIG_LEDS_TLC591XX is not set",
        "# CONFIG_PHY_QCOM_QMP is not set",
        "# CONFIG_PHY_QCOM_QMP_COMBO is not set",
        "# CONFIG_PHY_QCOM_QMP_PCIE is not set",
        "# CONFIG_PHY_QCOM_QMP_PCIE_8996 is not set",
        "# CONFIG_PHY_QCOM_QMP_UFS is not set",
        "# CONFIG_PHY_QCOM_QMP_USB is not set",
        "# CONFIG_PINCTRL_AW9523 is not set",
        "# CONFIG_POWER_SUPPLY is not set",
        "# CONFIG_QCA807X_PHY is not set",
        "# CONFIG_RPMSG_QCOM_GLINK_RPM is not set",
        "# CONFIG_BLK_DEV_SD is not set",
        "# CONFIG_DEBUG_BUGVERBOSE is not set",
        "# CONFIG_I2C is not set",
        "# CONFIG_I2C_BOARDINFO is not set",
        "# CONFIG_I2C_CHARDEV is not set",
        "# CONFIG_I2C_HELPER_AUTO is not set",
        "# CONFIG_I2C_QUP is not set",
        "# CONFIG_PCIEAER is not set",
        "# CONFIG_PCIE_PME is not set",
        "# CONFIG_RAS is not set",
        "# CONFIG_REGMAP_I2C is not set",
        "# CONFIG_REMOTEPROC_CDEV is not set",
        "# CONFIG_RPMSG_CHAR is not set",
        "# CONFIG_RPMSG_QCOM_SMD is not set",
        "# CONFIG_RTC_CLASS is not set",
        "# CONFIG_RTC_I2C_AND_SPI is not set",
        "# CONFIG_SCSI is not set",
        "# CONFIG_SCSI_COMMON is not set",
        "# CONFIG_SERIAL_8250 is not set",
        "# CONFIG_SERIAL_8250_16550A_VARIANTS is not set",
        "# CONFIG_SERIAL_8250_CONSOLE is not set",
        "# CONFIG_SERIAL_8250_DMA is not set",
        "# CONFIG_SERIAL_8250_FSL is not set",
        "CONFIG_ZRAM_BACKEND_LZO=y",
        "CONFIG_ZRAM_BACKEND_ZSTD=y",
        "CONFIG_ZRAM_DEF_COMP_ZSTD=y",
        "# CONFIG_ZRAM_MULTI_COMP is not set",
        "CONFIG_IO_URING=y",
        "CONFIG_SQUASHFS_FRAGMENT_CACHE_SIZE=2",
        # Redmi AX3000 specialized trim (AHB/hybrid-bus Wi-Fi, SPI-NAND only, no PCIe/USB/MMC/SPI-NOR):
        "# CONFIG_PCI is not set",
        "# CONFIG_MMC is not set",
        "# CONFIG_USB is not set",
        "# CONFIG_USB_SUPPORT is not set",
        "# CONFIG_PHY_QCOM_M31_USB is not set",
        "# CONFIG_PHY_QCOM_QUSB2 is not set",
        "# CONFIG_PHY_QCOM_UNIPHY_PCIE_USB3_28LP is not set",
        "# CONFIG_MTD_SPI_NOR is not set",
        "# CONFIG_NETFILTER_FAMILY_ARP is not set",
        "# CONFIG_NF_TABLES_ARP is not set",
        "# CONFIG_PPP_FILTER is not set",
        "# CONFIG_PPP_MULTILINK is not set",
        # Balanced hardening safety guardrails kept active (STACKPROTECTOR/_PER_TASK default y in kernel Kconfig):
        "CONFIG_FORTIFY_SOURCE=y",
        "CONFIG_SLAB_FREELIST_HARDENED=y",
        "CONFIG_SLAB_FREELIST_RANDOM=y",
        # IPQ5018 / Redmi AX3000 hardware essentials kept active:
        "CONFIG_MTD_NAND_CORE=y",
        "CONFIG_MTD_NAND_ECC=y",
        "CONFIG_MTD_SPI_NAND=y",
        "CONFIG_SPI_QPIC_SNAND=y",
        "CONFIG_QCOM_APM=y",
        "CONFIG_AT803X_PHY=y",
        "CONFIG_QCA808X_PHY=y",
        "CONFIG_DWMAC_IPQ5018=y",
        "CONFIG_NET_DSA_QCA8K=y",
        "CONFIG_CRYPTO_ZSTD=y",
        "CONFIG_SERIAL_MSM=y",
        "CONFIG_SERIAL_MSM_CONSOLE=y",
        "CONFIG_RPMSG_QCOM_GLINK_SMEM=y",
        "CONFIG_HWMON=y",
        "CONFIG_ARM_GIC=y",
        "CONFIG_ARM_GIC_V2M=y",
    }
    missing = expected_present - lines
    assert not missing, f"Unexpected ipq50xx merged kconfig lines missing: {sorted(missing)}"
    assert "CONFIG_BLK_DEV_LOOP=y" not in lines
    assert "CONFIG_SYSVIPC=y" in lines
    assert "CONFIG_IPC_NS=y" in lines
    assert "CONFIG_HZ_100=y" not in lines
    assert "CONFIG_HZ_250=y" not in lines
    assert "CONFIG_PREEMPT_NONE=y" not in lines
    assert "CONFIG_PREEMPT_VOLUNTARY=y" not in lines
    assert "CONFIG_ZRAM_MULTI_COMP=y" not in lines

    ipq50xx_kcfg = (ROOT / "target/linux/qualcommax/ipq50xx/config-default").read_text()
    ipq50xx_lines = set(ipq50xx_kcfg.splitlines())
    assert "# CONFIG_STACKPROTECTOR is not set" not in ipq50xx_lines
    assert "# CONFIG_STACKPROTECTOR_PER_TASK is not set" not in ipq50xx_lines
    assert "# CONFIG_FORTIFY_SOURCE is not set" not in ipq50xx_lines
    assert "# CONFIG_SLAB_FREELIST_HARDENED is not set" not in ipq50xx_lines
    assert "# CONFIG_SLAB_FREELIST_RANDOM is not set" not in ipq50xx_lines
    assert "CONFIG_NET_DSA_QCA8K_LEDS_SUPPORT=y" in ipq50xx_lines
    assert "CONFIG_BPF_JIT_ALWAYS_ON=y" in ipq50xx_lines
    assert "# CONFIG_SCHED_MC is not set" not in ipq50xx_lines
    assert "# CONFIG_SCHED_SMT is not set" in ipq50xx_lines
    assert "# CONFIG_BLK_DEV_LOOP is not set" in ipq50xx_lines
    assert "# CONFIG_SYSVIPC is not set" not in ipq50xx_lines
    assert "# CONFIG_SYSVIPC_SYSCTL is not set" not in ipq50xx_lines
    assert "# CONFIG_IPC_NS is not set" not in ipq50xx_lines
    assert "# CONFIG_ETHTOOL_NETLINK is not set" not in ipq50xx_lines
    assert "CONFIG_ZRAM_MULTI_COMP=y" not in ipq50xx_lines
    assert {
        "CONFIG_HZ=1000",
        "# CONFIG_HZ_100 is not set",
        "# CONFIG_HZ_250 is not set",
        "CONFIG_HZ_1000=y",
        "# CONFIG_PREEMPT_NONE is not set",
        "# CONFIG_PREEMPT_NONE_BUILD is not set",
        "CONFIG_PREEMPT=y",
        "CONFIG_PREEMPT_BUILD=y",
        "CONFIG_PREEMPT_COUNT=y",
        "CONFIG_PREEMPTION=y",
        "CONFIG_PREEMPT_RCU=y",
        "# CONFIG_PREEMPT_VOLUNTARY is not set",
        "# CONFIG_PREEMPT_VOLUNTARY_BUILD is not set",
        "# CONFIG_ARM_PSCI_CPUIDLE is not set",
        "# CONFIG_CPU_IDLE is not set",
        "# CONFIG_CPU_IDLE_GOV_MENU is not set",
        "# CONFIG_CPU_IDLE_GOV_TEO is not set",
        "# CONFIG_CPU_IDLE_MULTIPLE_DRIVERS is not set",
        "# CONFIG_PCI is not set",
        "# CONFIG_MMC is not set",
        "# CONFIG_USB is not set",
        "# CONFIG_USB_SUPPORT is not set",
        "# CONFIG_MTD_SPI_NOR is not set",
        "# CONFIG_HARDENED_USERCOPY is not set",
        "# CONFIG_HARDENED_USERCOPY_DEFAULT_ON is not set",
        "# CONFIG_LIST_HARDENED is not set",
        "# CONFIG_RANDOMIZE_KSTACK_OFFSET is not set",
        "# CONFIG_WQ_POWER_EFFICIENT_DEFAULT is not set",
    } <= ipq50xx_lines, ipq50xx_kcfg

    ipq50xx_mk = (ROOT / "target/linux/qualcommax/image/ipq50xx.mk").read_text()
    dev_start = ipq50xx_mk.index("define Device/redmi_ax3000\n")
    dev_block = ipq50xx_mk[dev_start:ipq50xx_mk.index("endef", dev_start)]
    dev_tokens = set(dev_block.split())
    assert {"apk-mbedtls", "-apk-openssl", "-cpufreq"} <= dev_tokens, dev_block
    assert "-urngd" not in dev_tokens, dev_block

    dts = (ROOT / "target/linux/qualcommax/dts/ipq5000-ax3000.dts").read_text()
    assert re.search(r'bootargs-append\s*=\s*"[^"]*\bslub_max_order=1\b[^"]*"', dts), (
        "slub_max_order=1 missing from ipq5000-ax3000.dts bootargs-append"
    )
    assert "swiotlb=64" not in dts, "Zero-benefit swiotlb=64 must not be present in ipq5000-ax3000.dts"
    assert dts.count("eee-broken-1000t;") >= 6, "eee-broken-1000t missing on ge_phy / qca8337_0..4"
    wifi0_m = re.search(r"&wifi\s*\{([^}]*)\}", dts, re.S)
    wifi1_m = re.search(r"&wifi1\s*\{([^}]*)\}", dts, re.S)
    assert wifi0_m and "nss-radio-priority = <1>;" in wifi0_m.group(1), dts
    assert wifi1_m and "nss-radio-priority" not in wifi1_m.group(1), wifi1_m.group(1)
    wan_port_m = re.search(r"ethernet-port@4\s*\{([^}]*)\}", dts, re.S)
    assert wan_port_m, "ethernet-port@4 missing from ipq5000-ax3000.dts"
    wan_port = wan_port_m.group(1)
    assert 'label = "wan";' in wan_port, wan_port
    assert "nvmem-cells = <&hw_mac_addr 0>;" in wan_port, wan_port
    assert 'nvmem-cell-names = "mac-address";' in wan_port, wan_port
    print("PASS profile/kconfig/DTS: real conf --olddefconfig + kernel-defaults merge (lightweight CGROUPS+CGROUP_BPF without MEMCG/SCHED/BLK, no ARM64_SW_TTBR0_PAN/KALLSYMS/DEVMEM/DEV_COREDUMP/OpenSSL, mbedTLS unified, ipq50xx sibling-safe, wan nvmem-cells, no swiotlb=64, eee-broken-1000t)")


def test_ax3000_irq_affinity():
    script_path = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/init.d/ax3000-irq-affinity"
    subprocess.run(["sh", "-n", str(script_path)], check=True)
    raw_script = script_path.read_text()
    assert "-s " not in raw_script or "cmdline" not in raw_script.split("-s ", 1)[1].splitlines()[0], (
        "Must read procfs cmdline content rather than relying on st_size (-s is always false on /proc)"
    )

    sample_interrupts = (
        "           CPU0       CPU1\n"
        " 15:          0          0 GIC-0 239 Level     bam_dma\n"
        " 17:    1312705          0 GIC-0 178 Level     bam_dma\n"
        " 45:    1178797          0 GIC-0 434 Edge      nss_empty_buf_sos\n"
        " 46:     892231          0 GIC-0 433 Edge      nss_empty_buf_queue\n"
        " 48:   79475951          0 GIC-0 431 Edge      nss_queue0\n"
        " 49:          0     246652 GIC-0 430 Edge      nss_queue1\n"
        " 54:          3          0 GIC-0 324 Edge      ce0\n"
        " 55:    2186448          0 GIC-0 325 Edge      ce1\n"
        " 56:    8930354          0 GIC-0 326 Edge      ce2\n"
        " 57:     123202          0 GIC-0 327 Edge      ce3\n"
        " 58:          0          0 GIC-0 329 Edge      ce5\n"
        " 59:    9150705          0 GIC-0 363 Edge      rxdma2host-destination-ring-mac1\n"
        " 60:         33          0 GIC-0 366 Edge      reo2host-status\n"
        " 61:    9494961          0 GIC-0 354 Edge      ppdu-end-interrupts-mac1\n"
        " 62:          1          0 GIC-0 357 Edge      rxdma2host-monitor-status-ring-mac1\n"
        " 63:          3          0 GIC-0 448 Edge      ce0\n"
        " 64:    1961855          0 GIC-0 449 Edge      ce1\n"
        " 65:    1538966          0 GIC-0 450 Edge      ce2\n"
        " 66:       2541          0 GIC-0 451 Edge      ce3\n"
        " 67:          0          0 GIC-0 452 Edge      ce5\n"
        " 71:      45639          0 GIC-0 456 Edge      DP_EXT_IRQ\n"
        " 88:         12          0 GIC-0 460 Edge      ce10\n"
        " 89:         12          0 GIC-0 461 Edge      my_ce0\n"
        "IPI1:    998254   17543688       Function call interrupts\n"
    )
    ce_irqs = (54, 55, 56, 57, 58, 63, 64, 65, 66, 67)
    cpu0_irqs = (15, 17, 45, 46)
    cpu1_irqs = (59, 60, 61, 62, 71)
    untouched_irqs = (48, 49, 88, 89)

    kthread_pids = {
        2384: ("napi/ath11k_ahb0:0-0\n", b""),
        2388: ("napi/ath11k_ahb0:4-0\n", b""),
        2493: ("napi/ath11k_pci0:3-0\n", b""),
    }
    decoy_pids = {
        14: ("ksoftirqd/0\n", b""),
        9999: ("napi/ath11k_ahb0:user\n", b"/usr/bin/fake\0"),
    }

    for case in ("dual-cpu", "cpu1-offline", "other-board", "missing-board"):
        with tempfile.TemporaryDirectory(prefix="ax3000-irq-test-") as tmp:
            base = Path(tmp)
            proc = base / "proc"
            sys_cpu1 = base / "sys/devices/system/cpu/cpu1"
            sysinfo = base / "tmp/sysinfo"
            stub_bin = base / "bin"
            taskset_log = base / "taskset.log"
            proc.mkdir(parents=True)
            sys_cpu1.mkdir(parents=True)
            sysinfo.mkdir(parents=True)
            stub_bin.mkdir(parents=True)

            taskset_stub = stub_bin / "taskset"
            taskset_stub.write_text(f"#!/bin/sh\necho \"$*\" >> '{taskset_log}'\n")
            taskset_stub.chmod(0o755)
            env = dict(os.environ, PATH=f"{stub_bin}:{os.environ.get('PATH', '')}")

            if case == "dual-cpu":
                (sysinfo / "board_name").write_text("redmi,ax3000\n")
                (sys_cpu1 / "online").write_text("1\n")
            elif case == "cpu1-offline":
                (sysinfo / "board_name").write_text("redmi,ax3000\n")
                (sys_cpu1 / "online").write_text("0\n")
            elif case == "other-board":
                (sysinfo / "board_name").write_text("xiaomi,ax6000\n")
                (sys_cpu1 / "online").write_text("1\n")
            else:
                (sys_cpu1 / "online").write_text("1\n")

            (proc / "interrupts").write_text(sample_interrupts)
            for irq in ce_irqs + cpu0_irqs + cpu1_irqs + untouched_irqs:
                d = proc / "irq" / str(irq)
                d.mkdir(parents=True)
                initial = "0\n" if irq == 48 else "1\n" if irq == 49 else "0-1\n"
                (d / "smp_affinity_list").write_text(initial)
            for pid, (comm, cmdline) in {**kthread_pids, **decoy_pids}.items():
                pdir = proc / str(pid)
                pdir.mkdir(parents=True)
                (pdir / "comm").write_text(comm)
                (pdir / "cmdline").write_bytes(cmdline)

            script = raw_script.replace("/tmp/sysinfo", str(sysinfo))
            script = script.replace("/proc/", "@PROC@")
            script = script.replace("/sys/", str(base / "sys") + "/")
            script = script.replace("@PROC@", str(proc) + "/")

            res = subprocess.run(["sh"], input="logger() { :; }\n" + script + "\nstart\n", text=True, capture_output=True, env=env)
            assert res.returncode == 0 and res.stderr == "", (case, res.returncode, res.stderr)

            # nss_queue0, nss_queue1, and near-match IRQ names must never be overwritten.
            assert (proc / "irq/48/smp_affinity_list").read_text().strip() == "0", case
            assert (proc / "irq/49/smp_affinity_list").read_text().strip() == "1", case
            assert (proc / "irq/88/smp_affinity_list").read_text().strip() == "0-1", case
            assert (proc / "irq/89/smp_affinity_list").read_text().strip() == "0-1", case

            start_calls = taskset_log.read_text().splitlines() if taskset_log.exists() else []
            if case == "dual-cpu":
                for irq in ce_irqs + cpu0_irqs:
                    assert (proc / f"irq/{irq}/smp_affinity_list").read_text().strip() == "0", (case, irq)
                for irq in cpu1_irqs:
                    assert (proc / f"irq/{irq}/smp_affinity_list").read_text().strip() == "1", (case, irq)
                assert sorted(start_calls) == sorted(f"-pc 1 {pid}" for pid in kthread_pids), (case, start_calls)
            elif case == "cpu1-offline":
                for irq in ce_irqs + cpu0_irqs + cpu1_irqs:
                    assert (proc / f"irq/{irq}/smp_affinity_list").read_text().strip() == "0", (case, irq)
                assert sorted(start_calls) == sorted(f"-pc 0 {pid}" for pid in kthread_pids), (case, start_calls)
            else:
                for irq in ce_irqs + cpu0_irqs + cpu1_irqs:
                    assert (proc / f"irq/{irq}/smp_affinity_list").read_text().strip() == "0-1", (case, irq)
                assert start_calls == [], (case, start_calls)

            if taskset_log.exists():
                taskset_log.unlink()
            res_stop = subprocess.run(["sh"], input="logger() { :; }\n" + script + "\nstop\n", text=True, capture_output=True, env=env)
            assert res_stop.returncode == 0 and res_stop.stderr == "", (case, res_stop.stderr)
            expected_stop = "0" if case == "cpu1-offline" else "0-1"
            for irq in cpu0_irqs + cpu1_irqs:
                assert (proc / f"irq/{irq}/smp_affinity_list").read_text().strip() == expected_stop, (case, irq)
            # Q6 CE IRQs must stay pinned to CPU0 on redmi,ax3000 even after stop().
            expected_ce_stop = "0" if case in ("dual-cpu", "cpu1-offline") else "0-1"
            for irq in ce_irqs:
                assert (proc / f"irq/{irq}/smp_affinity_list").read_text().strip() == expected_ce_stop, (case, irq)
            assert (proc / "irq/48/smp_affinity_list").read_text().strip() == "0", case
            assert (proc / "irq/49/smp_affinity_list").read_text().strip() == "1", case
            stop_calls = taskset_log.read_text().splitlines() if taskset_log.exists() else []
            if case in ("dual-cpu", "cpu1-offline"):
                assert sorted(stop_calls) == sorted(f"-pc {expected_stop} {pid}" for pid in kthread_pids), (case, stop_calls)
            else:
                assert stop_calls == [], (case, stop_calls)

    # Verify missing taskset degrades cleanly with a warning log instead of failing.
    with tempfile.TemporaryDirectory(prefix="ax3000-irq-notaskset-") as tmp:
        base = Path(tmp)
        proc = base / "proc"
        sys_cpu1 = base / "sys/devices/system/cpu/cpu1"
        sysinfo = base / "tmp/sysinfo"
        min_bin = base / "bin"
        log_file = base / "log"
        proc.mkdir(parents=True)
        sys_cpu1.mkdir(parents=True)
        sysinfo.mkdir(parents=True)
        min_bin.mkdir(parents=True)
        for tool in ("awk", "cat"):
            for d in os.environ.get("PATH", "").split(":"):
                cand = Path(d) / tool
                if cand.is_file():
                    (min_bin / tool).symlink_to(cand)
                    break
        (sysinfo / "board_name").write_text("redmi,ax3000\n")
        (sys_cpu1 / "online").write_text("1\n")
        (proc / "interrupts").write_text(sample_interrupts)
        for irq in ce_irqs + cpu0_irqs + cpu1_irqs:
            d = proc / "irq" / str(irq)
            d.mkdir(parents=True)
            (d / "smp_affinity_list").write_text("0-1\n")
        script = raw_script.replace("/tmp/sysinfo", str(sysinfo))
        script = script.replace("/proc/", "@PROC@")
        script = script.replace("/sys/", str(base / "sys") + "/")
        script = script.replace("@PROC@", str(proc) + "/")
        harness = f"logger() {{ echo \"$*\" >> '{log_file}'; }}\n"
        res = subprocess.run(
            ["/bin/sh"],
            input=harness + script + "\nstart\n",
            text=True,
            capture_output=True,
            env={"PATH": str(min_bin)},
        )
        assert res.returncode == 0 and res.stderr == "", (res.returncode, res.stderr)
        assert "taskset not found" in log_file.read_text(), log_file.read_text()

    print("PASS ax3000-irq-affinity: CPU0 CE/NSS + CPU1 Wi-Fi DP & napi/ath11k_* kthreads, CE stays CPU0 on stop, decoy/missing-taskset/offline/board guards")


def test_zram_uci_defaults():
    script_path = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-zram"
    subprocess.run(["sh", "-n", str(script_path)], check=True)
    raw_script = script_path.read_text()

    cases = [
        ("zstd-active", "redmi,ax3000", "lzo-rle lzo [zstd]\n", "zstd"),
        ("zstd-available", "redmi,ax3000", "[lzo-rle] lzo zstd\n", "zstd"),
        ("lzo-only", "redmi,ax3000", "[lzo-rle] lzo\n", "lzo-rle"),
        ("false-substring", "redmi,ax3000", "[lzo-rle] notzstd zstd2\n", "lzo-rle"),
        ("missing-sysfs", "redmi,ax3000", None, "lzo-rle"),
        ("other-board", "xiaomi,ax6000", "[zstd]\n", None),
        ("missing-board", None, "[zstd]\n", None),
    ]
    for name, board, comp_text, expected in cases:
        with tempfile.TemporaryDirectory(prefix="ax3000-zram-test-") as tmp:
            base = Path(tmp)
            sysinfo = base / "tmp/sysinfo"
            sysinfo.mkdir(parents=True)
            if board is not None:
                (sysinfo / "board_name").write_text(board + "\n")
            if comp_text is not None:
                zram_dir = base / "sys/block/zram0"
                zram_dir.mkdir(parents=True)
                (zram_dir / "comp_algorithm").write_text(comp_text)
            calls = base / "uci-calls"
            script = raw_script.replace("/tmp/sysinfo", str(sysinfo))
            script = script.replace("/sys/", str(base / "sys") + "/")
            harness = f'uci() {{ echo "$*" >> "{calls}"; }}\n'
            res = subprocess.run(["sh"], input=harness + script, text=True, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (name, res.returncode, res.stderr)
            if expected is None:
                assert not calls.exists(), (name, calls.read_text())
            else:
                out = calls.read_text().splitlines()
                assert out == [f"-q set system.@system[0].zram_comp_algo={expected}", "-q commit system"], (name, out)
    print("PASS 99-redmi-ax3000-zram: zstd auto-select, lzo-rle fallback, substring/missing/board guards")


def test_nss_wifi_rps_and_ecm_ipv6_defaults():
    nss_cfg = (ROOT / "package/network/services/nss-wifi/files/nss-wifi.config").read_text()
    assert "option rps_hash_bitmap '3'" in nss_cfg
    assert "option rps_pri_map '1 1 2 1 3 1'" in nss_cfg
    assert "option n2h_gro_flush_timeout '0'" in nss_cfg
    assert "option n2h_napi_defer_hard_irqs '0'" in nss_cfg
    assert "option n2h_mitigation_core0 '0'" in nss_cfg
    assert "option dhcp_arp_guard '1'" in nss_cfg
    ecm_cfg = (ROOT / "package/kernel/qca-nss-ecm/files/ecm.config").read_text()
    assert "option ipv6_enabled 'auto'" in ecm_cfg
    assert "option dscp_classifier '1'" in ecm_cfg

    nss_init_path = ROOT / "package/network/services/nss-wifi/files/nss-wifi.init"
    ecm_init_path = ROOT / "package/kernel/qca-nss-ecm/files/qca-nss-ecm.init"
    subprocess.run(["sh", "-n", str(nss_init_path)], check=True)
    subprocess.run(["sh", "-n", str(ecm_init_path)], check=True)

    # Verify setup_rx_queues default, explicit override, and invalid bitmap fallback.
    raw_nss = nss_init_path.read_text()
    for arg, expected in (("", "3"), ("1", "1"), ("2", "2"), ("3", "3"), ("99", "3"), ("bad", "3")):
        with tempfile.TemporaryDirectory(prefix="nss-rps-bitmap-") as tmp:
            base = Path(tmp)
            cpu = base / "sys/devices/system/cpu/cpu1"
            cpu.mkdir(parents=True)
            (cpu / "online").write_text("1\n")
            proc = base / "proc"
            rps = proc / "sys/dev/nss/rps"
            rps.mkdir(parents=True)
            (rps / "enable").write_text("0\n")
            (rps / "hash_bitmap").write_text("0\n")
            for irq in (48, 49):
                d = proc / "irq" / str(irq)
                d.mkdir(parents=True)
                (d / "smp_affinity_list").write_text("0-1\n")
            (proc / "interrupts").write_text(" 48: 0 0 GIC nss_queue0\n 49: 0 0 GIC nss_queue1\n")
            script = raw_nss.replace(". /lib/functions.sh", ":")
            script = script.replace("/proc/", "@PROC@")
            script = script.replace("/sys/", str(base / "sys") + "/")
            script = script.replace("@PROC@", str(proc) + "/")
            res = subprocess.run(
                ["sh"],
                input=f"logger() {{ :; }}\n{script}\nsetup_rx_queues '{arg}'\n",
                text=True,
                capture_output=True,
            )
            assert res.returncode == 0, (arg, res.stderr)
            assert (rps / "hash_bitmap").read_text().strip() == expected, (arg, expected)
            assert (rps / "enable").read_text().strip() == "1", arg

    # Verify configure_n2h_mitigation (0 writes 0 on redmi,ax3000; 1 leaves boot default untouched; sibling skipped)
    # and configure_rps_pri_map ('3 0' writes '3 0', '3 1' skips offline cpu1).
    for board, mit_arg, cpu1_online, pri_arg, exp_mit, exp_pri in (
        ("redmi,ax3000", "0", "1", "3 0", "0", "3 0"),
        ("redmi,ax3000", "1", "1", "3 1", "1", "3 1"),
        ("redmi,ax3000", "0", "0", "3 1", "0", "unchanged"),
        ("xiaomi,ax6000", "0", "1", "3 0", "1", "3 0"),
    ):
        with tempfile.TemporaryDirectory(prefix="nss-mit-pri-") as tmp:
            base = Path(tmp)
            sysinfo = base / "tmp/sysinfo"
            sysinfo.mkdir(parents=True)
            (sysinfo / "board_name").write_text(board + "\n")
            cpu = base / "sys/devices/system/cpu/cpu1"
            cpu.mkdir(parents=True)
            (cpu / "online").write_text(cpu1_online + "\n")
            proc = base / "proc"
            n2h = proc / "sys/dev/nss/n2hcfg"
            rps = proc / "sys/dev/nss/rps"
            n2h.mkdir(parents=True)
            rps.mkdir(parents=True)
            (n2h / "mitigation_core0").write_text("1\n")
            (rps / "pri_map").write_text("unchanged\n")
            script = raw_nss.replace(". /lib/functions.sh", ":")
            script = script.replace("/tmp/sysinfo", str(sysinfo))
            script = script.replace("/proc/", "@PROC@")
            script = script.replace("/sys/", str(base / "sys") + "/")
            script = script.replace("@PROC@", str(proc) + "/")
            res = subprocess.run(
                ["sh"],
                input=f"logger() {{ :; }}\n{script}\nconfigure_n2h_mitigation '{mit_arg}'\nconfigure_rps_pri_map '{pri_arg}'\n",
                text=True,
                capture_output=True,
            )
            assert res.returncode == 0, (board, mit_arg, pri_arg, res.stderr)
            assert (n2h / "mitigation_core0").read_text().strip() == exp_mit, (board, mit_arg)
            assert (rps / "pri_map").read_text().strip() == exp_pri, (board, cpu1_online, pri_arg)

    # Verify ECM honors ipv6_enabled default=auto (off on IPv4-only, on with global IPv6) and explicit 0/1 overrides.
    raw_ecm = ecm_init_path.read_text()
    for uci_ipv6, has_v6, expected_v6_stop in (
        (None, False, "1"),
        ("auto", False, "1"),
        ("auto", True, "0"),
        ("1", False, "0"),
        ("0", True, "1"),
    ):
        with tempfile.TemporaryDirectory(prefix="ecm-v6-test-") as tmp:
            base = Path(tmp)
            sys_dir = base / "sys"
            proc_nf = base / "proc/sys/net/netfilter"
            proc_nf.mkdir(parents=True)
            (proc_nf / "nf_conntrack_events").write_text("2\n")
            for mod, param, val in (
                ("qca_nss_drv", "core0_ready", "1"),
                ("ath11k", "nss_offload", "1"),
            ):
                p = sys_dir / "module" / mod / "parameters"
                p.mkdir(parents=True)
                (p / param).write_text(val)
            (sys_dir / "module/qca_nss_bridge_mgr").mkdir()
            dbg = sys_dir / "kernel/debug/ecm"
            (dbg / "ecm_classifier_default").mkdir(parents=True)
            (dbg / "ecm_db").mkdir()
            for f in ("front_end_ipv4_stop", "front_end_ipv6_stop", "ecm_db/defunct_all",
                      "ecm_classifier_default/accel_delay_pkts"):
                (dbg / f).write_text("1\n")
            text = raw_ecm.replace(". /lib/functions.sh", ":").replace("/proc/sys/", "@PROC_SYS@/")
            text = text.replace("/sys/", str(sys_dir) + "/").replace("@PROC_SYS@/", str(base / "proc/sys") + "/")
            text = text.replace("/var/run/ecm", str(base / "state"))
            prelude = r'''
config_load() { :; }
config_get_bool() { eval "$1=\"\$4\""; }
config_get() {
    local var="$1" opt="$3" def="$4" val=""
    if [ "$opt" = ipv6_enabled ] && [ -n "$UCI_IPV6" ]; then
        val="$UCI_IPV6"
    else
        val="$def"
    fi
    eval "$var=\"\$val\""
}
ip() {
    if [ "$HAS_V6" = 1 ]; then
        echo "default via fe80::1 dev wan"
    fi
}
logger() { :; }
uci() { echo 0; }
modprobe() { :; }
insmod() { mkdir -p "$SYS/module/ecm"; }
rmmod() { rm -rf "$SYS/module/ecm"; }
'''
            env = dict(
                os.environ,
                SYS=str(sys_dir),
                UCI_IPV6="" if uci_ipv6 is None else uci_ipv6,
                HAS_V6="1" if has_v6 else "0",
            )
            res = subprocess.run(["sh"], input=prelude + text + "\nstart_service\n", text=True, env=env, capture_output=True)
            assert res.returncode == 0, (uci_ipv6, has_v6, res.stderr)
            assert (dbg / "front_end_ipv4_stop").read_text().strip() == "0", (uci_ipv6, has_v6)
            assert (dbg / "front_end_ipv6_stop").read_text().strip() == expected_v6_stop, (uci_ipv6, has_v6)
    print("PASS nss-wifi RPS bitmap=3 & ECM IPv6 auto/0/1 (with UCI override and invalid-input guards)")


def test_ath11k_skip_empty_threaded_napi_patch():
    p_base = ROOT / "package/kernel/mac80211/patches/nss/ath11k/999-800-ath11k-Add-threaded-napi.patch"
    p_fix = ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9983-ath11k-skip-threaded-napi-for-empty-irq-groups.patch"
    assert p_base.exists() and p_fix.exists()

    # Build a synthetic tree containing the exact post-999-800 functions, apply 999-9983
    # with `patch --fuzz=0 -p1`, then compile and execute both functions under ASan/UBSan.
    ahb_post_800 = (
        "static void ath11k_ahb_ext_irq_enable(struct ath11k_base *ab)\n"
        "{\n"
        "\tint i;\n"
        "\n"
        "\tfor (i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {\n"
        "\t\tstruct ath11k_ext_irq_grp *irq_grp = &ab->ext_irq_grp[i];\n"
        "\n"
        "\t\tif (!irq_grp->napi_enabled) {\n"
        "\t\t\tdev_set_threaded(irq_grp->napi_ndev, NETDEV_NAPI_THREADED_ENABLED);\n"
        "\t\t\tnapi_enable(&irq_grp->napi);\n"
        "\t\t\tirq_grp->napi_enabled = true;\n"
        "\t\t}\n"
        "\t}\n"
        "}\n"
    )
    pcic_post_800 = (
        "void ath11k_pcic_ext_irq_enable(struct ath11k_base *ab)\n"
        "{\n"
        "\tint i;\n"
        "\n"
        "\tfor (i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {\n"
        "\t\tstruct ath11k_ext_irq_grp *irq_grp = &ab->ext_irq_grp[i];\n"
        "\n"
        "\t\tif (!irq_grp->napi_enabled) {\n"
        "\t\t\tdev_set_threaded(irq_grp->napi_ndev, NETDEV_NAPI_THREADED_ENABLED);\n"
        "\t\t\tnapi_enable(&irq_grp->napi);\n"
        "\t\t\tirq_grp->napi_enabled = true;\n"
        "\t\t}\n"
        "\t}\n"
        "}\n"
    )
    with tempfile.TemporaryDirectory(prefix="ath11k-napi-patch-test-") as tmp:
        tree = Path(tmp)
        ath = tree / "drivers/net/wireless/ath/ath11k"
        ath.mkdir(parents=True)
        (ath / "ahb.c").write_text("\n" * 385 + ahb_post_800)
        (ath / "pcic.c").write_text("\n" * 500 + pcic_post_800)

        res = subprocess.run(
            ["patch", "-p1", "--fuzz=0", "-i", str(p_fix)],
            cwd=tree,
            text=True,
            capture_output=True,
        )
        assert res.returncode == 0, (res.stdout, res.stderr)

        patched_ahb = (ath / "ahb.c").read_text().strip()
        patched_pcic = (ath / "pcic.c").read_text().strip()
        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define ATH11K_EXT_IRQ_GRP_NUM_MAX 11
#define NETDEV_NAPI_THREADED_ENABLED 1
struct net_device { int threaded_calls; };
struct napi_struct { int enable_calls; };
struct ath11k_ext_irq_grp {
    uint32_t num_irq;
    bool napi_enabled;
    struct net_device *napi_ndev;
    struct napi_struct napi;
};
struct ath11k_base { struct ath11k_ext_irq_grp ext_irq_grp[ATH11K_EXT_IRQ_GRP_NUM_MAX]; };
static void dev_set_threaded(struct net_device *d, int mode) {
    assert(mode == NETDEV_NAPI_THREADED_ENABLED);
    d->threaded_calls++;
}
static void napi_enable(struct napi_struct *n) { n->enable_calls++; }
'''
        main = r'''
int main(void) {
    struct net_device ndev_ahb[ATH11K_EXT_IRQ_GRP_NUM_MAX] = {0};
    struct net_device ndev_pci[ATH11K_EXT_IRQ_GRP_NUM_MAX] = {0};
    struct ath11k_base ahb_ab = {0}, pci_ab = {0};
    for (int i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {
        ahb_ab.ext_irq_grp[i].napi_ndev = &ndev_ahb[i];
        pci_ab.ext_irq_grp[i].napi_ndev = &ndev_pci[i];
    }
    /* Match live IPQ5018 AHB (groups 3, 4 active: 3 IRQs after 999-9987 skips rxdma2host group 0)
     * and QCN6122 PCIC (group 3 active: 1 IRQ).
     */
    ahb_ab.ext_irq_grp[3].num_irq = 1;
    ahb_ab.ext_irq_grp[4].num_irq = 2;
    pci_ab.ext_irq_grp[3].num_irq = 1;

    ath11k_ahb_ext_irq_enable(&ahb_ab);
    ath11k_pcic_ext_irq_enable(&pci_ab);
    /* Second enable call must be idempotent while napi_enabled is true. */
    ath11k_ahb_ext_irq_enable(&ahb_ab);
    ath11k_pcic_ext_irq_enable(&pci_ab);

    int ahb_threads = 0, pci_threads = 0;
    for (int i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {
        assert(ahb_ab.ext_irq_grp[i].napi_enabled);
        assert(ahb_ab.ext_irq_grp[i].napi.enable_calls == 1);
        assert(ndev_ahb[i].threaded_calls == (ahb_ab.ext_irq_grp[i].num_irq ? 1 : 0));
        ahb_threads += ndev_ahb[i].threaded_calls;

        assert(pci_ab.ext_irq_grp[i].napi_enabled);
        assert(pci_ab.ext_irq_grp[i].napi.enable_calls == 1);
        assert(ndev_pci[i].threaded_calls == (pci_ab.ext_irq_grp[i].num_irq ? 1 : 0));
        pci_threads += ndev_pci[i].threaded_calls;
    }
    assert(ahb_threads == 2 && pci_threads == 1);

    /* Simulate crash recovery disable + re-enable cycle: empty groups must still skip dev_set_threaded(). */
    for (int i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {
        ahb_ab.ext_irq_grp[i].napi_enabled = false;
        pci_ab.ext_irq_grp[i].napi_enabled = false;
    }
    ath11k_ahb_ext_irq_enable(&ahb_ab);
    ath11k_pcic_ext_irq_enable(&pci_ab);
    for (int i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {
        assert(ndev_ahb[i].threaded_calls == (ahb_ab.ext_irq_grp[i].num_irq ? 2 : 0));
        assert(ndev_pci[i].threaded_calls == (pci_ab.ext_irq_grp[i].num_irq ? 2 : 0));
    }

    /* Host-mode (nss_offload=0): all 11 groups have IRQs and must still get threaded NAPI. */
    struct net_device ndev_host[ATH11K_EXT_IRQ_GRP_NUM_MAX] = {0};
    struct ath11k_base host_ab = {0};
    for (int i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {
        host_ab.ext_irq_grp[i].napi_ndev = &ndev_host[i];
        host_ab.ext_irq_grp[i].num_irq = 1;
    }
    ath11k_ahb_ext_irq_enable(&host_ab);
    for (int i = 0; i < ATH11K_EXT_IRQ_GRP_NUM_MAX; i++) {
        assert(ndev_host[i].threaded_calls == 1);
    }
    return 0;
}
'''
        src = tree / "test.c"
        exe = tree / "test"
        src.write_text(harness + patched_ahb + "\n" + patched_pcic + "\n" + main)
        subprocess.run(
            ["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(src), "-o", str(exe)],
            check=True,
        )
        subprocess.run([str(exe)], check=True)

    # Verify 999-9987 (!nss_offload guard on rxdma2host in ahb.c) applies with --fuzz=0
    # and skips rxdma2host only when nss_offload is true.
    p9987 = ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9987-ath11k-ahb-skip-rxdma2host-irq-when-nss-offload.patch"
    p9988 = ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9988-ath11k-tighten-default-mon-status-filter-to-data.patch"
    assert p9987.exists() and p9988.exists()

    ahb_rxdma_orig = (
        "\t\t\t\tirq_grp->irqs[num_irq++] = reo2host_status;\n"
        "\n"
        "\t\t\tif (j < ab->hw_params.max_radios) {\n"
        "\t\t\t\tif (ab->hw_params.ring_mask->rxdma2host[i] & BIT(j)) {\n"
        "\t\t\t\t\tirq_grp->irqs[num_irq++] =\n"
        "\t\t\t\t\t\trxdma2host_destination_ring_mac1 -\n"
        "\t\t\t\t\t\tath11k_hw_get_mac_from_pdev_id(hw, j);\n"
    )
    mac_filter_orig = (
        "const struct htt_rx_ring_tlv_filter ath11k_mac_mon_status_filter_default = {\n"
        "\t.rx_filter = HTT_RX_FILTER_TLV_FLAGS_MPDU_START |\n"
        "\t\t     HTT_RX_FILTER_TLV_FLAGS_PPDU_END_USER_STATS |\n"
        "\t\t     HTT_RX_FILTER_TLV_FLAGS_PPDU_END |\n"
        "\t\t     HTT_RX_FILTER_TLV_FLAGS_PPDU_END_STATUS_DONE,\n"
        "\t.pkt_filter_flags0 = HTT_RX_FP_MGMT_FILTER_FLAGS0,\n"
        "\t.pkt_filter_flags1 = HTT_RX_FP_MGMT_FILTER_FLAGS1,\n"
        "\t.pkt_filter_flags2 = HTT_RX_FP_CTRL_FILTER_FLASG2,\n"
        "\t.pkt_filter_flags3 = HTT_RX_FP_DATA_FILTER_FLASG3 |\n"
        "\t\t\t     HTT_RX_FP_CTRL_FILTER_FLASG3\n"
        "};\n"
        "\n"
        "#define ATH11K_MAC_FIRST_OFDM_RATE_IDX 4\n"
    )
    with tempfile.TemporaryDirectory(prefix="ath11k-9987-9988-test-") as tmp:
        tree = Path(tmp)
        ath = tree / "drivers/net/wireless/ath/ath11k"
        ath.mkdir(parents=True)
        (ath / "ahb.c").write_text("\n" * 623 + ahb_rxdma_orig)
        (ath / "mac.c").write_text("\n" * 232 + mac_filter_orig)
        r1 = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(p9987)], cwd=tree, text=True, capture_output=True)
        assert r1.returncode == 0, (r1.stdout, r1.stderr)
        r2 = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(p9988)], cwd=tree, text=True, capture_output=True)
        assert r2.returncode == 0, (r2.stdout, r2.stderr)
        patched_rxdma = (ath / "ahb.c").read_text().strip()
        assert "if (!nss_offload && ab->hw_params.ring_mask->rxdma2host[i] & BIT(j)) {" in patched_rxdma
        patched_mac = (ath / "mac.c").read_text().strip()
        assert ".pkt_filter_flags0 = 0," in patched_mac
        assert ".pkt_filter_flags1 = 0," in patched_mac
        assert ".pkt_filter_flags2 = 0," in patched_mac
        assert ".pkt_filter_flags3 = HTT_RX_FP_DATA_FILTER_FLASG3\n" in patched_mac
        assert "HTT_RX_FILTER_TLV_FLAGS_PPDU_END_USER_STATS" in patched_mac
        assert "HTT_RX_FP_CTRL_FILTER_FLASG3" not in patched_mac

        # Execute the patched rxdma2host selection logic under ASan/UBSan for both nss_offload=1 and 0.
        rxdma_body = "\n".join(patched_rxdma.splitlines()[2:]) + "\t\t\t\t}\n\t\t\t}\n"
        csrc = tree / "rxdma_test.c"
        cexe = tree / "rxdma_test"
        csrc.write_text(
            r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define BIT(n) (1U << (n))
enum { rxdma2host_destination_ring_mac1 = 14 };
struct ring_mask { uint8_t rxdma2host[11]; };
struct ath11k_hw_params { int max_radios; struct ring_mask *ring_mask; };
struct ath11k_ext_irq_grp { int irqs[4]; };
struct ath11k_base { struct ath11k_hw_params hw_params; };
static int ath11k_hw_get_mac_from_pdev_id(struct ath11k_hw_params *hw, int j) { (void)hw; return j; }
static int count_rxdma_irqs(bool nss_offload) {
    struct ring_mask rm = { .rxdma2host = { 1 } };
    struct ath11k_base ab_s = { .hw_params = { .max_radios = 1, .ring_mask = &rm } };
    struct ath11k_base *ab = &ab_s;
    struct ath11k_hw_params *hw = &ab->hw_params;
    struct ath11k_ext_irq_grp grp = {0}, *irq_grp = &grp;
    int i = 0, j = 0, num_irq = 0;
'''
            + rxdma_body
            + r'''
    return num_irq;
}
int main(void) {
    assert(count_rxdma_irqs(true) == 0);
    assert(count_rxdma_irqs(false) == 1);
    return 0;
}
'''
        )
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)
    print("PASS 999-9983/999-9987/999-9988 ath11k patches: fuzz=0 apply + 3/22 threaded NAPIs (19 dead threads eliminated), rxdma2host !nss_offload guard, data-only mon_status filter under ASan/UBSan")


def test_sysctl_conf_syntax():
    conf = (ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/sysctl.d/99-redmi-ax3000-net.conf").read_text()
    values = {}
    for line in conf.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    assert values["vm.vfs_cache_pressure"] == "200"
    assert values["vm.watermark_boost_factor"] == "0"
    assert values["vm.compaction_proactiveness"] == "0"
    assert values["vm.stat_interval"] == "30"
    assert values["net.core.rmem_default"] == "262144"
    assert values["net.core.wmem_default"] == "262144"
    assert values["net.ipv4.tcp_rmem"] == "4096 131072 1048576"
    assert values["net.ipv4.tcp_notsent_lowat"] == "65536"
    assert values["net.ipv4.tcp_fastopen"] == "3"
    assert values["net.ipv4.tcp_max_tw_buckets"] == "4096"
    assert values["net.ipv4.tcp_autocorking"] == "0"
    assert values["net.ipv4.tcp_comp_sack_delay_ns"] == "0"
    assert values["net.ipv4.udp_mem"] == "2048 3072 4096"
    assert values["kernel.timer_migration"] == "0"
    assert values["net.core.netdev_budget"] == "300"
    assert values["net.core.netdev_budget_usecs"] == "2000"
    assert values["net.core.dev_weight"] == "64"
    assert values["net.core.skb_defer_max"] == "128"
    # Verify netdev_budget_usecs respects Linux 6.18 floor (2 * USEC_PER_SEC / CONFIG_HZ)
    # so BusyBox sysctl -e -p never aborts on -EINVAL before applying trailing conntrack keys.
    kcfg = (ROOT / "target/linux/qualcommax/ipq50xx/config-default").read_text()
    hz_match = re.search(r"^CONFIG_HZ=(\d+)$", kcfg, re.M)
    assert hz_match, "CONFIG_HZ missing from target/linux/qualcommax/ipq50xx/config-default"
    min_budget_usecs = (2 * 1_000_000) // int(hz_match.group(1))
    assert int(values["net.core.netdev_budget_usecs"]) >= min_budget_usecs, (
        values["net.core.netdev_budget_usecs"],
        min_budget_usecs,
    )
    assert values["net.netfilter.nf_conntrack_acct"] == "0"
    assert values["net.netfilter.nf_conntrack_buckets"] == "2048"
    assert int(values["net.netfilter.nf_conntrack_buckets"]) % 512 == 0
    assert values["net.netfilter.nf_conntrack_tcp_be_liberal"] == "1"
    assert values["net.netfilter.nf_conntrack_tcp_timeout_established"] == "1800"
    assert values["net.netfilter.nf_conntrack_tcp_timeout_syn_sent"] == "30"
    assert values["net.netfilter.nf_conntrack_udp_timeout"] == "30"
    assert values["net.netfilter.nf_conntrack_udp_timeout_stream"] == "60"
    assert int(values["net.core.rmem_default"]) <= int(values["net.core.rmem_max"])
    assert int(values["net.core.wmem_default"]) <= int(values["net.core.wmem_max"])
    rmem_parts = [int(x) for x in values["net.ipv4.tcp_rmem"].split()]
    assert len(rmem_parts) == 3 and rmem_parts[0] <= rmem_parts[1] <= rmem_parts[2]
    udp_parts = [int(x) for x in values["net.ipv4.udp_mem"].split()]
    assert len(udp_parts) == 3 and udp_parts[0] <= udp_parts[1] <= udp_parts[2]

    # Verify ax3000-vm-tune sets MGLRU min_ttl_ms=1000 on redmi,ax3000 without touching enabled,
    # resets to 0 on stop, skips sibling boards, and handles missing sysfs cleanly.
    vm_init = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/init.d/ax3000-vm-tune"
    assert vm_init.exists()
    subprocess.run(["sh", "-n", str(vm_init)], check=True)
    vm_raw = vm_init.read_text()
    assert "lru_gen/enabled" not in vm_raw, "ax3000-vm-tune must never overwrite lru_gen/enabled"
    assert "/etc/init.d/ax3000-vm-tune enable" in (ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-net-tune").read_text()
    for board, has_node, exp_start, exp_stop in (
        ("redmi,ax3000", True, "1000", "0"),
        ("redmi,ax3000", False, None, None),
        ("xiaomi,ax6000", True, "0", "0"),
    ):
        with tempfile.TemporaryDirectory(prefix="ax3000-vm-tune-") as tmp:
            t = Path(tmp)
            (t / "tmp/sysinfo").mkdir(parents=True)
            (t / "tmp/sysinfo/board_name").write_text(board + "\n")
            min_ttl = t / "sys/kernel/mm/lru_gen/min_ttl_ms"
            enabled_f = t / "sys/kernel/mm/lru_gen/enabled"
            if has_node:
                min_ttl.parent.mkdir(parents=True)
                min_ttl.write_text("0\n")
                enabled_f.write_text("0x0001\n")
            script = (
                "\n".join(vm_raw.splitlines()[1:])
                .replace("/tmp/sysinfo", str(t / "tmp/sysinfo"))
                .replace("/sys/", str(t / "sys") + "/")
            )
            r_start = subprocess.run(["sh"], input=script + "\nstart\n", text=True, capture_output=True)
            assert r_start.returncode == 0 and r_start.stderr == "", (board, has_node, r_start.stderr)
            if has_node:
                assert min_ttl.read_text().strip() == exp_start, (board, exp_start)
                assert enabled_f.read_text().strip() == "0x0001"
            r_stop = subprocess.run(["sh"], input=script + "\nstop\n", text=True, capture_output=True)
            assert r_stop.returncode == 0 and r_stop.stderr == "", (board, has_node, r_stop.stderr)
            if has_node:
                assert min_ttl.read_text().strip() == exp_stop, (board, exp_stop)
    print("PASS 99-redmi-ax3000-net.conf & ax3000-vm-tune: sysctl syntax/invariants + MGLRU min_ttl_ms=1000 boot tuning")


def test_ath11k_nss_rx_buffer_2048():
    p998 = (ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-998-ath11k-pick-the-memory-profile-at-run-time.patch").read_text()
    p9980 = (ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9980-ath11k-256m-trim-tx-comp-mon-status-and-wbm-link-pools.patch").read_text()
    sizes = [int(m.group(1)) for m in re.finditer(r"^\+\s*\.rxdma_nss_refill_ring_size\s*=\s*(\d+),", p998, re.M)]
    assert sizes == [2048, 2048, 2048], f"Expected 2048 across 1G/512M/256M profiles, got {sizes}"
    assert "1816" not in p9980, "Stale 1816 context left in 999-9980"
    assert ".rxdma_nss_refill_ring_size = 2048," in p9980

    # Verify 999-9980 core.c hunk applies with --fuzz=0 onto the post-999-998 256M block.
    block_match = re.search(
        r"(\+\t\[ATH11K_MEM_PROFILE_256M\] = \{.*?\n\+\t\},)",
        p998,
        re.S,
    )
    assert block_match
    core_post_998 = "\n" * 105 + "\n".join(line[1:] for line in block_match.group(1).splitlines()) + "\n"
    core_hunk = p9980[: p9980.index("--- a/drivers/net/wireless/ath/ath11k/dp.c")]
    with tempfile.TemporaryDirectory(prefix="ath11k-9980-test-") as tmp:
        tree = Path(tmp)
        ath = tree / "drivers/net/wireless/ath/ath11k"
        ath.mkdir(parents=True)
        (ath / "core.c").write_text(core_post_998)
        patch_file = tree / "core.patch"
        patch_file.write_text(core_hunk)
        res = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(patch_file)], cwd=tree, text=True, capture_output=True)
        assert res.returncode == 0, (res.stdout, res.stderr)
        patched = (ath / "core.c").read_text()
        assert ".tx_comp_ring_size = 2048," in patched
        assert ".rxdma_nss_refill_ring_size = 2048," in patched
        assert ".rxdma_mon_status_ring_size = 256," in patched
    print("PASS ath11k NSS RX buffer length: 2048 across 1G/512M/256M profiles + 999-9980 fuzz=0 apply")


def test_sqm_and_module_trim():
    sqm_mk = (ROOT / "package/network/services/sqm-scripts/Makefile").read_text()
    nss_sqm_mk = (ROOT / "package/network/services/sqm-scripts-nss/Makefile").read_text()
    sqm_deps = re.search(r"(?m)^\s*DEPENDS:=(.+)$", sqm_mk).group(1).strip()
    nss_deps = re.search(r"(?m)^\s*DEPENDS:=(.+)$", nss_sqm_mk).group(1).strip()
    assert "CONFIG_PACKAGE_kmod-qca-nss-drv-qdisc" in sqm_mk, "PKG_CONFIG_DEPENDS missing in sqm-scripts/Makefile"

    # Run real scripts/package-metadata.pl config + scripts/config/conf --olddefconfig.
    with tempfile.TemporaryDirectory(prefix="sqm-kconf-test-") as tmp:
        t = Path(tmp)
        srcs = ["conf.c", "confdata.c", "expr.c", "lexer.lex.c", "menu.c",
                "parser.tab.c", "preprocess.c", "symbol.c", "util.c"]
        subprocess.run(
            ["cc", "-O2", "-I", str(ROOT / "scripts/config")]
            + [str(ROOT / "scripts/config" / s) for s in srcs]
            + ["-o", str(t / "conf")],
            check=True,
        )
        pkginfo = t / "pkginfo"
        pkginfo.write_text(
            f"Source-Makefile: package/network/services/sqm-scripts/Makefile\n"
            f"Package: sqm-scripts\nSubmenu: Base system\nVersion: 1.7.2-r5\nDepends: {sqm_deps}\n"
            f"Section: net\nCategory: Base system\nTitle: SQM\nDescription: SQM\n@@\n"
            f"Source-Makefile: package/network/services/sqm-scripts-nss/Makefile\n"
            f"Package: sqm-scripts-nss\nSubmenu: Base system\nVersion: 20261012-r6\nDepends: {nss_deps}\n"
            f"Section: net\nCategory: Base system\nTitle: NSS SQM\nDescription: NSS SQM\n@@\n"
            + "".join(
                f"Source-Makefile: package/dummy/{p}/Makefile\nPackage: {p}\nVersion: 1\nDepends:\n"
                f"Section: net\nCategory: Base system\nTitle: {p}\nDescription: {p}\n@@\n"
                for p in (
                    "tc", "tc-tiny", "tc-full", "ip", "nftables-json", "kmod-ifb", "kmod-sched-cake",
                    "iptables", "iptables-mod-ipopt", "kmod-qca-nss-drv-qdisc", "kmod-qca-nss-drv-igs",
                    "ucode", "ucode-mod-fs", "ucode-mod-uci", "ucode-mod-ubus", "ucode-mod-uloop", "ucode-mod-rtnl",
                )
            )
        )
        gen = subprocess.run(
            ["perl", str(ROOT / "scripts/package-metadata.pl"), "config", str(pkginfo)],
            text=True, capture_output=True, check=True,
        )
        gen_kconf = "\n".join(l for l in gen.stdout.splitlines() if "image-config.in" not in l)
        kconf = t / "Kconfig"
        kconf.write_text(
            'mainmenu "SQM Dep Test"\n'
            "config MODULES\n\tmodules\n\tbool\n\tdefault y\n"
            "config TARGET_qualcommax_ipq50xx\n\tdef_bool y\n"
            "config ALL\n\tdef_bool n\nconfig ALL_NONSHARED\n\tdef_bool n\nconfig ALL_KMODS\n\tdef_bool n\n"
            + gen_kconf + "\n"
        )
        # NSS SQM mode: drops iptables, iptables-mod-ipopt, kmod-sched-cake; keeps sqm-scripts + kmod-ifb.
        (t / ".config").write_text("CONFIG_PACKAGE_sqm-scripts-nss=y\n")
        r1 = subprocess.run([str(t / "conf"), "--olddefconfig", str(kconf)], cwd=t, text=True, capture_output=True)
        assert r1.returncode == 0 and r1.stderr == "", (r1.returncode, r1.stderr)
        c1 = set((t / ".config").read_text().splitlines())
        assert {"CONFIG_PACKAGE_sqm-scripts=y", "CONFIG_PACKAGE_kmod-qca-nss-drv-qdisc=y", "CONFIG_PACKAGE_kmod-ifb=y", "CONFIG_PACKAGE_tc-tiny=y"} <= c1
        assert {
            "# CONFIG_PACKAGE_kmod-sched-cake is not set",
            "# CONFIG_PACKAGE_iptables is not set",
            "# CONFIG_PACKAGE_iptables-mod-ipopt is not set",
            "# CONFIG_PACKAGE_tc-full is not set",
        } <= c1

        # Generic non-NSS SQM mode: retains kmod-sched-cake, iptables, iptables-mod-ipopt.
        (t / ".config").write_text("CONFIG_PACKAGE_sqm-scripts=y\n")
        r2 = subprocess.run([str(t / "conf"), "--olddefconfig", str(kconf)], cwd=t, text=True, capture_output=True)
        assert r2.returncode == 0 and r2.stderr == "", (r2.returncode, r2.stderr)
        c2 = set((t / ".config").read_text().splitlines())
        assert {
            "CONFIG_PACKAGE_kmod-sched-cake=y",
            "CONFIG_PACKAGE_iptables=y",
            "CONFIG_PACKAGE_iptables-mod-ipopt=y",
            "CONFIG_PACKAGE_kmod-ifb=y",
        } <= c2

        # Evaluate include/package-pack.mk's exact filter_deps macro (apk/ipk runtime Depends:).
        pack_mk = (ROOT / "include/package-pack.mk").read_text()
        dep_lines = []
        for line in pack_mk.splitlines():
            if line.startswith(("PARENL", "PARENR", "dep_", "strip_deps", "filter_deps")):
                dep_lines.append(line)
        assert len(dep_lines) >= 10, "Failed to extract dep_* helpers from include/package-pack.mk"
        eval_mk = t / "pack_deps.mk"
        eval_mk.write_text(
            "comma := ,\nempty :=\nspace := $(empty) $(empty)\n"
            + "\n".join(dep_lines)
            + f"\nSQM_DEPS := {sqm_deps}\n"
            + "all:\n\t@printf '%s' '$(strip $(call filter_deps,$(SQM_DEPS)))'\n"
        )
        r_nss = subprocess.run(
            ["make", "-s", "-f", str(eval_mk), "CONFIG_PACKAGE_kmod-qca-nss-drv-qdisc=y"],
            text=True, capture_output=True, check=True,
        )
        assert r_nss.stdout.split() == ["tc", "ip", "kmod-ifb"], r_nss.stdout
        r_gen = subprocess.run(
            ["make", "-s", "-f", str(eval_mk)],
            text=True, capture_output=True, check=True,
        )
        assert r_gen.stdout.split() == ["tc", "ip", "kmod-ifb", "kmod-sched-cake", "iptables", "iptables-mod-ipopt"], r_gen.stdout

    # hwmon-core must not pull in kmod-i2c-core on I2C-less boards.
    hwmon_mk = (ROOT / "package/kernel/linux/modules/hwmon.mk").read_text()
    hwmon_core = hwmon_mk[hwmon_mk.index("define KernelPackage/hwmon-core"):hwmon_mk.index("endef", hwmon_mk.index("define KernelPackage/hwmon-core"))]
    assert "kmod-i2c-core" not in hwmon_core

    # firewall4 fullcone probe must only run when fullcone or fullcone6 is enabled.
    fw4_patch = (ROOT / "package/network/config/firewall4/patches/001-firewall4-add-support-for-fullcone-nat.patch").read_text()
    assert "if ((defs.fullcone || defs.fullcone6) && !nft_try_fullcone())" in fw4_patch
    assert "delete defs.fullcone6;" in fw4_patch

    # On-demand alias-loaded modules must not unconditionally autoload at boot.
    for path, pkg, forbidden in (
        ("package/network/utils/fullconenat-nft/Makefile", "KernelPackage/nft-fullcone", "AutoProbe,nft_fullcone"),
        ("package/kernel/linux/modules/netfilter.mk", "KernelPackage/nf-flow", "AutoProbe,nf_flow_table"),
        ("package/kernel/linux/modules/netfilter.mk", "KernelPackage/nft-offload", "AutoProbe,nf_flow_table_inet"),
        ("package/kernel/linux/modules/netfilter.mk", "KernelPackage/nf-conntrack-netlink", "AutoProbe,nf_conntrack_netlink"),
        ("package/kernel/linux/modules/netfilter.mk", "KernelPackage/nf-log", "AutoProbe,$(notdir $(NF_LOG-m))"),
        ("package/kernel/linux/modules/netfilter.mk", "KernelPackage/nf-tproxy", "AutoProbe,$(notdir $(NF_TPROXY-m))"),
        ("package/kernel/linux/modules/netfilter.mk", "KernelPackage/nft-tproxy", "AutoProbe,$(notdir $(NFT_TPROXY-m))"),
        ("package/kernel/linux/modules/crypto.mk", "KernelPackage/crypto-michael-mic", "AutoLoad,09,michael_mic"),
        ("package/kernel/linux/modules/crypto.mk", "KernelPackage/crypto-rng", "AutoLoad,09,drbg"),
        ("package/kernel/linux/modules/crypto.mk", "KernelPackage/crypto-geniv", "AutoLoad,09,geniv"),
        ("package/kernel/linux/modules/crypto.mk", "KernelPackage/crypto-seqiv", "AutoLoad,09,seqiv"),
        ("package/kernel/linux/modules/crypto.mk", "KernelPackage/crypto-sha3", "AutoLoad,09,sha3_generic"),
        ("package/kernel/linux/modules/crypto.mk", "KernelPackage/crypto-sha512", "AutoLoad,09,sha512"),
        ("package/kernel/linux/modules/netsupport.mk", "KernelPackage/sched-core", "AutoLoad,70, $(SCHED_MODULES_CORE)"),
        ("package/kernel/linux/modules/netsupport.mk", "KernelPackage/ppp", "AutoProbe,ppp_async"),
        ("package/kernel/linux/modules/netsupport.mk", "KernelPackage/mppe", "AutoProbe,ppp_mppe"),
        ("package/kernel/linux/modules/netdevices.mk", "KernelPackage/macvlan", "AutoProbe,macvlan"),
        ("package/kernel/linux/modules/lib.mk", "KernelPackage/lib-crc-ccitt", "AutoProbe,crc-ccitt"),
    ):
        txt = (ROOT / path).read_text()
        start = txt.index(f"define {pkg}\n")
        block = txt[start:txt.index("endef", start)]
        assert forbidden not in block, (path, pkg, forbidden)

    # KernelPackage/ppp must still autoload ppp_generic so /dev/ppp exists on non-PPPoE boards.
    netsup = (ROOT / "package/kernel/linux/modules/netsupport.mk").read_text()
    ppp_start = netsup.index("define KernelPackage/ppp\n")
    ppp_block = netsup[ppp_start:netsup.index("endef", ppp_start)]
    assert "AUTOLOAD:=$(call AutoProbe,ppp_generic)" in ppp_block

    # KernelPackage/ifb must keep AutoLoad,34,ifb so MODPARAMS.ifb:=numifbs=0 applies.
    netdevs = (ROOT / "package/kernel/linux/modules/netdevices.mk").read_text()
    ifb_start = netdevs.index("define KernelPackage/ifb\n")
    ifb_block = netdevs[ifb_start:netdevs.index("endef", ifb_start)]
    assert "AUTOLOAD:=$(call AutoLoad,34,ifb)" in ifb_block
    assert "MODPARAMS.ifb:=numifbs=0" in ifb_block

    # nft-core and nft-nat must filter idle on-demand expression modules while keeping core fw4 modules.
    nf_mk = (ROOT / "package/kernel/linux/modules/netfilter.mk").read_text()
    for pkg, sample_mods, expected_kept, expected_dropped in (
        (
            "KernelPackage/nft-core",
            "netfilter/nf_tables netfilter/nft_ct netfilter/nft_hash netfilter/nft_limit netfilter/nft_log "
            "netfilter/nft_numgen netfilter/nft_quota netfilter/nft_redir netfilter/nft_reject "
            "ipv4/netfilter/nft_reject_ipv4 ipv6/netfilter/nft_reject_ipv6 netfilter/nft_reject_inet",
            ["nf_tables", "nft_ct", "nft_limit", "nft_reject", "nft_reject_inet"],
            ["nft_hash", "nft_log", "nft_numgen", "nft_quota", "nft_redir", "nft_reject_ipv4", "nft_reject_ipv6"],
        ),
        (
            "KernelPackage/nft-nat",
            "netfilter/nft_nat netfilter/nft_chain_nat netfilter/nft_masq",
            ["nft_chain_nat"],
            ["nft_nat", "nft_masq"],
        ),
    ):
        st = nf_mk.index(f"define {pkg}\n")
        blk = nf_mk[st:nf_mk.index("endef", st)]
        m = re.search(r"AUTOLOAD:=\$\(call AutoProbe,(.+)\)", blk)
        assert m, f"Missing AutoProbe in {pkg}"
        var_name = "NFT_CORE-m" if pkg.endswith("nft-core") else "NFT_NAT-m"
        with tempfile.TemporaryDirectory(prefix="nft-autoload-test-") as tmp:
            mk = Path(tmp) / "eval.mk"
            mk.write_text(f"{var_name}:={sample_mods}\nall:\n\t@printf '%s' '{m.group(1)}'\n")
            res = subprocess.run(["make", "-s", "-f", str(mk)], text=True, capture_output=True, check=True)
            got = res.stdout.split()
            assert got == expected_kept, (pkg, got, expected_kept)
            for mod in expected_dropped:
                assert mod not in got, (pkg, mod, got)

    print("PASS SQM/kmod trim: Kconfig + package-pack.mk filter_deps, hwmon/fw4/ppp_generic, idle nft/sched/netfilter AUTOLOAD trim")


def test_ecm_ipv6_fast_skip_and_defunct_sysctl():
    p80 = (ROOT / "package/kernel/qca-nss-ecm/patches/0080-ecm-fast-skip-local-packets.patch").read_text()
    assert "--- a/frontends/cmn/ecm_ipv4.c" in p80
    assert "--- a/frontends/cmn/ecm_ipv6.c" in p80
    assert "ECM_STATS_V6_EXCEPTION_LOCAL_PACKETS_IGNORED" in p80
    assert "ECM_STATS_V6_EXCEPTION_BRIDGE_LOCAL_PACKETS_IGNORED" in p80

    p81 = ROOT / "package/kernel/qca-nss-ecm/patches/0081-ecm-fix-defunct-by-iface-sysctl.patch"
    assert p81.exists()

    orig_iface = (
        "/*\n"
        " * ecm_interface_defunct_by_mac_address_read()\n"
        " * \tRead function for defunct the ecm rules by mac address\n"
        " */\n"
        "static int ecm_interface_defunct_by_mac_address_read(void *buffer, size_t *lenp, loff_t *ppos)\n"
        "{\n"
        "\tsize_t bytes = 0;\n"
        "\tchar *read_buf;\n"
        "\tint len;\n"
        "\n"
        "\t/*\n"
        "\t * +1 for the trailing '\\n' appended after the MAC string below;\n"
        "\t * ECM_MAC_ADDR_STR_BUFF_SIZE only accounts for \"aa:bb:cc:dd:ee:ff\\0\".\n"
        "\t */\n"
        "\tread_buf = kzalloc((ECM_MAC_ADDR_STR_BUFF_SIZE + 1) * sizeof(char), GFP_KERNEL);\n"
        "\tif (!read_buf) {\n"
        "\t\tDEBUG_ERROR(\"Failed to allocate buffer for MAC address\\n\");\n"
        "\t\treturn -ENOMEM;\n"
        "\t}\n"
        "\n"
        "\tlen = scnprintf(read_buf, ECM_MAC_ADDR_STR_BUFF_SIZE, \"%pM\", ecm_interface_defunct_mac);\n"
        "\tif (!len) {\n"
        "\t\tDEBUG_ERROR(\"Failed to format MAC address\\n\");\n"
        "\t\tkfree(read_buf);\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\n"
        "\tbytes += len;\n"
        "\tlen = scnprintf(read_buf + bytes, 2, \"\\n\");\n"
        "\tbytes += len;\n"
        "\tbytes = memory_read_from_buffer(buffer, *lenp, ppos, read_buf, bytes);\n"
        "\t*lenp = bytes;\n"
        "\tkfree(read_buf);\n"
        "\n"
        "\treturn 0;\n"
        "}\n"
        "\n"
        "/*\n"
        " * ecm_interface_defunct_by_mac_address()\n"
        " * \twrite function for defunct the ecm rules by mac address\n"
        " */\n"
        "static int ecm_interface_defunct_by_mac_address(int write, void *buffer, size_t *lenp, loff_t *ppos)\n"
        "{\n"
        "\tchar *buf;\n"
        "\tint count;\n"
        "\n"
        "\tif (!write) {\n"
        "\t\treturn ecm_interface_defunct_by_mac_address_read(buffer, lenp, ppos);\n"
        "\t}\n"
        "\n"
        "\tbuf = kzalloc(ECM_MAC_ADDR_STR_BUFF_SIZE * sizeof(char), GFP_KERNEL);\n"
        "\tif (!buf) {\n"
        "\t\tDEBUG_ERROR(\"failed to allocate a buffer\\n\");\n"
        "\t\treturn -ENOMEM;\n"
        "\t}\n"
        "\n"
        "\tcount = *lenp;\n"
        "\tif (count > (ECM_MAC_ADDR_STR_BUFF_SIZE * sizeof(char))) {\n"
        "\t\tDEBUG_ERROR(\"maximum length supported is 18\\n\");\n"
        "\t\tkfree(buf);\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\n"
        "\tmemcpy(buf, buffer, count);\n"
        "\t*lenp = count;\n"
        "\t*ppos += count;\n"
        "\tbuf[count-1] = '\\0';\n"
        "\n"
        "\t/*\n"
        "\t * Converting MAC addr given in char to integers\n"
        "\t */\n"
        "\tif (!mac_pton(buf, ecm_interface_defunct_mac)) {\n"
        "\t\tDEBUG_ERROR(\"cannot parse mac address\\n\");\n"
        "\t\tkfree(buf);\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\n"
        "\t/*\n"
        "\t * Check for valid ether address\n"
        "\t */\n"
        "\tif (!is_valid_ether_addr(ecm_interface_defunct_mac)) {\n"
        "\t\tDEBUG_ERROR(\"Mac address %pM is not valid\\n\", ecm_interface_defunct_mac);\n"
        "\t\tkfree(buf);\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\n"
        "\t/*\n"
        "\t * defunct the ecm rules corresponding to parse MAC\n"
        "\t */\n"
        "\tecm_interface_node_connections_defunct(ecm_interface_defunct_mac, ECM_DB_IP_VERSION_IGNORE);\n"
        "\tkfree(buf);\n"
        "\treturn 0;\n"
        "}\n"
        "\n"
        "/*\n"
        " * ecm_interface_defunct_by_iface_read()\n"
        " * \tRead function for defunct the ecm rules by iface\n"
        " */\n"
        "static int ecm_interface_defunct_by_iface_read(void *buffer, size_t *lenp, loff_t *ppos)\n"
        "{\n"
        "\tsize_t bytes = 0;\n"
        "\tchar *read_buf;\n"
        "\tint len;\n"
        "\n"
        "\tread_buf = kzalloc(IFNAMSIZ * sizeof(char), GFP_KERNEL);\n"
        "\tif (!read_buf) {\n"
        "\t\tDEBUG_ERROR(\"Failed to allocate buffer for iface\\n\");\n"
        "\t\treturn -ENOMEM;\n"
        "\t}\n"
        "\n"
        "\tlen = scnprintf(read_buf, IFNAMSIZ, \"%s\", ecm_interface_defunct_iface);\n"
        "\tif (!len) {\n"
        "\t\tDEBUG_ERROR(\"Failed to format iface\\n\");\n"
        "\t\tkfree(read_buf);\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\n"
        "\tbytes += len;\n"
        "\tlen = scnprintf(read_buf + bytes, 4, \"\\n\");\n"
        "\tbytes += len;\n"
        "\tbytes = memory_read_from_buffer(buffer, *lenp, ppos, read_buf, bytes);\n"
        "\t*lenp = bytes;\n"
        "\tkfree(read_buf);\n"
        "\n"
        "\treturn 0;\n"
        "}\n"
        "\n"
        "/*\n"
        " * ecm_interface_defunct_by_iface()\n"
        " * \twrite function for defunct the ecm rules by iface\n"
        " */\n"
        "static int ecm_interface_defunct_by_iface(int write, void *buffer, size_t *lenp, loff_t *ppos)\n"
        "{\n"
        "\tint count;\n"
        "\tstruct net_device *dev;\n"
        "\n"
        "\tif (!write) {\n"
        "\t\treturn ecm_interface_defunct_by_iface_read(buffer, lenp, ppos);\n"
        "\t}\n"
        "\n"
        "\tcount = *lenp;\n"
        "\tif (count > (IFNAMSIZ * sizeof(char))) {\n"
        "\t\tDEBUG_ERROR(\"maximum length supported is 16\\n\");\n"
        "\t\treturn -EINVAL;\n"
        "\t}\n"
        "\n"
        "\tmemset(ecm_interface_defunct_iface, 0, IFNAMSIZ * sizeof(char));\n"
        "\tmemcpy(ecm_interface_defunct_iface, buffer, count);\n"
        "\t*ppos += count;\n"
        "\tecm_interface_defunct_iface[count-1] = '\\0';\n"
        "\n"
        "\t/*\n"
        "\t * Converting iface to dev\n"
        "\t */\n"
        "\tdev = dev_get_by_name(&init_net, ecm_interface_defunct_iface);\n"
        "\tif (dev == NULL) {\n"
        "\t\tDEBUG_ERROR(\"dev %s couldn't be found\\n\", ecm_interface_defunct_iface);\n"
        "\t\treturn -ENODEV;\n"
        "\t}\n"
        "\n"
        "\t/*\n"
        "\t * defunct the ecm rules corresponding to dev\n"
        "\t */\n"
        "\tecm_interface_dev_defunct_connections(dev);\n"
        "\tdev_put(dev);\n"
        "\n"
        "\treturn 0;\n"
        "}\n"
    )
    with tempfile.TemporaryDirectory(prefix="ecm-0081-test-") as tmp:
        tree = Path(tmp)
        (tree / "ecm_interface.c").write_text("\n" * 10035 + orig_iface)
        res = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(p81)], cwd=tree, text=True, capture_output=True)
        assert res.returncode == 0, (res.stdout, res.stderr)
        patched_c = (tree / "ecm_interface.c").read_text().strip()
        harness = r'''
#include <assert.h>
#include <ctype.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#define IFNAMSIZ 16
#define ETH_ALEN 6
#define ECM_MAC_ADDR_STR_BUFF_SIZE 18
#define ECM_DB_IP_VERSION_IGNORE 0
typedef struct { int depth; } spinlock_t;
static spinlock_t ecm_interface_lock;
static void spin_lock_bh(spinlock_t *l) { assert(l->depth == 0); l->depth++; }
static void spin_unlock_bh(spinlock_t *l) { assert(l->depth == 1); l->depth--; }
struct net { int dummy; };
struct net_device { char name[IFNAMSIZ]; int refs; int defunct_calls; };
static struct net init_net;
static struct net_device devs[] = {
    { .name = "eth1", .refs = 1 },
    { .name = "123456789012345", .refs = 1 },
};
static char ecm_interface_defunct_iface[IFNAMSIZ];
static uint8_t ecm_interface_defunct_mac[ETH_ALEN];
static uint8_t last_defunct_mac[ETH_ALEN];
static int mac_defunct_calls;
static int err_logs;
#define DEBUG_ERROR(...) (++err_logs)
static int scnprintf(char *buf, size_t size, const char *fmt, ...) {
    if (!size) return 0;
    va_list ap;
    va_start(ap, fmt);
    int n;
    if (!strcmp(fmt, "%pM\n")) {
        const uint8_t *m = va_arg(ap, const uint8_t *);
        n = snprintf(buf, size, "%02x:%02x:%02x:%02x:%02x:%02x\n", m[0], m[1], m[2], m[3], m[4], m[5]);
    } else {
        n = vsnprintf(buf, size, fmt, ap);
    }
    va_end(ap);
    return n >= (int)size ? (int)size - 1 : n;
}
static ssize_t memory_read_from_buffer(void *to, size_t count, loff_t *ppos, const void *from, size_t available) {
    if (*ppos < 0) return -EINVAL;
    if ((size_t)*ppos >= available) return 0;
    size_t rem = available - (size_t)*ppos;
    if (count > rem) count = rem;
    memcpy(to, (const char *)from + *ppos, count);
    *ppos += count;
    return (ssize_t)count;
}
static int hexval(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static bool mac_pton(const char *s, uint8_t *mac) {
    if (strlen(s) < 17) return false;
    for (int i = 0; i < 6; i++) {
        int hi = hexval(s[i * 3]), lo = hexval(s[i * 3 + 1]);
        if (hi < 0 || lo < 0) return false;
        if (i < 5 && s[i * 3 + 2] != ':') return false;
        mac[i] = (uint8_t)((hi << 4) | lo);
    }
    return true;
}
static bool is_valid_ether_addr(const uint8_t *addr) {
    if (addr[0] & 1) return false;
    return (addr[0] | addr[1] | addr[2] | addr[3] | addr[4] | addr[5]) != 0;
}
static void ecm_interface_node_connections_defunct(uint8_t *mac, int ip_ver) {
    (void)ip_ver;
    memcpy(last_defunct_mac, mac, ETH_ALEN);
    mac_defunct_calls++;
}
static struct net_device *dev_get_by_name(struct net *net, const char *name) {
    (void)net;
    for (size_t i = 0; i < sizeof(devs)/sizeof(devs[0]); i++) {
        if (!strcmp(devs[i].name, name)) { devs[i].refs++; return &devs[i]; }
    }
    return NULL;
}
static void dev_put(struct net_device *d) { assert(d->refs > 1); d->refs--; }
static void ecm_interface_dev_defunct_connections(struct net_device *d) { d->defunct_calls++; }
'''
        main = r'''
int main(void) {
    char out[32];
    size_t len;
    loff_t pos;

    /* === defunct_by_iface === */
    /* 1. Initial read when empty must succeed with "\n" and zero DEBUG_ERROR logs (fixes sysctl -a spam). */
    memset(out, 0x5a, sizeof(out));
    len = sizeof(out); pos = 0; err_logs = 0;
    assert(ecm_interface_defunct_by_iface(0, out, &len, &pos) == 0);
    assert(len == 1 && out[0] == '\n' && pos == 1 && err_logs == 0);
    len = sizeof(out);
    assert(ecm_interface_defunct_by_iface(0, out, &len, &pos) == 0 && len == 0);
    /* Negative *ppos must propagate -EINVAL instead of wrapping to huge size_t. */
    len = sizeof(out); pos = -1;
    assert(ecm_interface_defunct_by_iface(0, out, &len, &pos) == -EINVAL);

    /* 2. Zero-length, newline-only, and embedded-NUL writes must fail with -EINVAL (no [-1] OOB underflow). */
    len = 0; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "", &len, &pos) == -EINVAL);
    len = 1; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "\n", &len, &pos) == -EINVAL);
    len = 2; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "\r\n", &len, &pos) == -EINVAL);
    len = 6; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "eth1\0x", &len, &pos) == -EINVAL);

    /* 3. Write without trailing newline must NOT truncate the last char ("eth1" -> "eth1"). */
    len = 4; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "eth1", &len, &pos) == 0);
    assert(devs[0].defunct_calls == 1 && devs[0].refs == 1 && pos == 4);
    assert(!strcmp(ecm_interface_defunct_iface, "eth1"));

    /* 4. Max-length IFNAMSIZ-1 (15 chars) with \n and \r\n: write & readback with zero ASan OOB. */
    len = 16; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "123456789012345\n", &len, &pos) == 0);
    assert(devs[1].defunct_calls == 1 && devs[1].refs == 1 && pos == 16);
    len = 17; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "123456789012345\r\n", &len, &pos) == 0);
    assert(devs[1].defunct_calls == 2 && devs[1].refs == 1 && pos == 17);
    len = sizeof(out); pos = 0;
    assert(ecm_interface_defunct_by_iface(0, out, &len, &pos) == 0);
    assert(len == 16 && !memcmp(out, "123456789012345\n", 16));

    /* 5. Overlong 16-char name (no NUL room) and 18-byte input must be rejected without clobbering saved name. */
    len = 16; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "1234567890123456", &len, &pos) == -EINVAL);
    len = 18; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "123456789012345678", &len, &pos) == -EINVAL);
    assert(!strcmp(ecm_interface_defunct_iface, "123456789012345"));

    /* 6. Nonexistent interface returns -ENODEV without clobbering saved name or advancing pos. */
    len = 7; pos = 0;
    assert(ecm_interface_defunct_by_iface(1, "bogus0\n", &len, &pos) == -ENODEV);
    assert(pos == 0 && !strcmp(ecm_interface_defunct_iface, "123456789012345"));

    /* === defunct_by_mac === */
    /* 7. Initial read formats 00:00:00:00:00:00\n and negative *ppos returns -EINVAL. */
    len = sizeof(out); pos = 0;
    assert(ecm_interface_defunct_by_mac_address(0, out, &len, &pos) == 0);
    assert(len == 18 && !memcmp(out, "00:00:00:00:00:00\n", 18));
    len = sizeof(out); pos = -1;
    assert(ecm_interface_defunct_by_mac_address(0, out, &len, &pos) == -EINVAL);

    /* 8. Zero-length, newline-only, trailing-junk, and overlong MAC writes fail cleanly (no buf[-1] OOB). */
    len = 0; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "", &len, &pos) == -EINVAL);
    len = 1; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "\n", &len, &pos) == -EINVAL);
    len = 18; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "00:03:7F:DE:5C:78X", &len, &pos) == -EINVAL);
    len = 20; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "00:03:7F:DE:5C:78\r\n!", &len, &pos) == -EINVAL);

    /* 9. Newline-less 17-char MAC, LF 18-char MAC, and CRLF 19-char MAC all succeed without truncation. */
    len = 17; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "00:03:7F:DE:5C:78", &len, &pos) == 0);
    assert(mac_defunct_calls == 1 && pos == 17);
    len = 18; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "02:11:22:33:44:55\n", &len, &pos) == 0);
    assert(mac_defunct_calls == 2 && pos == 18);
    len = 19; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "02:aa:bb:cc:dd:ee\r\n", &len, &pos) == 0);
    assert(mac_defunct_calls == 3 && pos == 19);
    len = sizeof(out); pos = 0;
    assert(ecm_interface_defunct_by_mac_address(0, out, &len, &pos) == 0);
    assert(len == 18 && !memcmp(out, "02:aa:bb:cc:dd:ee\n", 18));

    /* 10. Invalid zero/multicast MAC fails without clobbering saved MAC. */
    len = 18; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "00:00:00:00:00:00\n", &len, &pos) == -EINVAL);
    len = 18; pos = 0;
    assert(ecm_interface_defunct_by_mac_address(1, "01:00:5e:00:00:01\n", &len, &pos) == -EINVAL);
    len = sizeof(out); pos = 0;
    assert(ecm_interface_defunct_by_mac_address(0, out, &len, &pos) == 0);
    assert(len == 18 && !memcmp(out, "02:aa:bb:cc:dd:ee\n", 18));
    assert(ecm_interface_lock.depth == 0);
    return 0;
}
'''
        src = tree / "test.c"
        exe = tree / "test"
        src.write_text(harness + patched_c + "\n" + main)
        subprocess.run(
            ["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(src), "-o", str(exe)],
            check=True,
        )
        subprocess.run([str(exe)], check=True)
    print("PASS ECM 0080 (IPv4+IPv6 local fast-skip) & 0081 (defunct_by_iface + defunct_by_mac locking/OOB/error fixes under ASan/UBSan)")


def test_nss_drv_zerocopy_reuse_flag():
    p225 = ROOT / "package/kernel/qca-nss-drv/patches/0225-nss_core-check-shinfo-flags-for-zerocopy-reuse.patch"
    assert p225.exists()
    orig_snippet = (
        "static inline bool nss_core_skb_can_reuse(struct sk_buff *nbuf)\n"
        "{\n"
        "#if (LINUX_VERSION_CODE < KERNEL_VERSION(6, 6, 0))\n"
        "\tif (unlikely(skb_shinfo(nbuf)->tx_flags & SKBTX_DEV_ZEROCOPY))\n"
        "\t\treturn false;\n"
        "#else\n"
        "\tif (unlikely(skb_shinfo(nbuf)->tx_flags & SKBFL_ZEROCOPY_ENABLE))\n"
        "\t\treturn false;\n"
        "#endif\n"
        "\n"
        "\treturn true;\n"
        "}\n"
    )
    with tempfile.TemporaryDirectory(prefix="nss-0225-test-") as tmp:
        tree = Path(tmp)
        (tree / "nss_core.c").write_text("\n" * 2875 + orig_snippet)
        res = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(p225)], cwd=tree, text=True, capture_output=True)
        assert res.returncode == 0, (res.stdout, res.stderr)
        patched = (tree / "nss_core.c").read_text().strip()
        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define KERNEL_VERSION(a,b,c) (((a)<<16)+((b)<<8)+(c))
#define LINUX_VERSION_CODE KERNEL_VERSION(6, 18, 60)
#define CONFIG_PAGE_POOL 1
#define unlikely(x) (x)
#define SKBTX_HW_TSTAMP (1U << 0)
#define SKBTX_DEV_ZEROCOPY (1U << 3)
#define SKBFL_ZEROCOPY_ENABLE (1U << 0)
struct skb_shared_info { uint8_t tx_flags; uint8_t flags; };
struct sk_buff { uint8_t pp_recycle; struct skb_shared_info sh; };
static struct skb_shared_info *skb_shinfo(struct sk_buff *s) { return &s->sh; }
'''
        main = r'''
int main(void) {
    struct sk_buff normal = {0};
    struct sk_buff zerocopy = { .sh.flags = SKBFL_ZEROCOPY_ENABLE };
    struct sk_buff hw_tstamp = { .sh.tx_flags = SKBTX_HW_TSTAMP };
    struct sk_buff page_pool = { .pp_recycle = 1 };
    assert(nss_core_skb_can_reuse(&normal) == true);
    assert(nss_core_skb_can_reuse(&zerocopy) == false);
    assert(nss_core_skb_can_reuse(&hw_tstamp) == true);
    assert(nss_core_skb_can_reuse(&page_pool) == false);
    return 0;
}
'''
        src = tree / "test.c"
        exe = tree / "test"
        src.write_text(harness + patched + "\n" + main)
        subprocess.run(
            ["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(src), "-o", str(exe)],
            check=True,
        )
        subprocess.run([str(exe)], check=True)
    print("PASS qca-nss-drv 0225: SKBFL_ZEROCOPY_ENABLE checks shinfo->flags + rejects pp_recycle under ASan/UBSan")


def test_wired_dual_conduit_and_dataplane_fixes():
    net02 = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/board.d/02_network"
    subprocess.run(["sh", "-n", str(net02)], check=True)
    net02_txt = net02.read_text()
    assert "redmi,ax3000|" in net02_txt
    assert 'ucidef_set_interfaces_lan_wan "lan1 lan2 lan3" "wan"' in net02_txt

    nss_lan = ROOT / "package/network/services/nss-wifi/files/nss-lan.init"
    subprocess.run(["sh", "-n", str(nss_lan)], check=True)
    nss_lan_txt = nss_lan.read_text()
    assert "fw_csum" not in nss_lan_txt, "nss-lan.init must not set fw_csum=1"
    assert "ifmap_val='0:eth0,1:eth1'" in nss_lan_txt and "fw_mask_val=3" in nss_lan_txt

    dwmac_ipq = (ROOT / "target/linux/qualcommax/files/drivers/net/ethernet/stmicro/stmmac/dwmac-ipq5018.c").read_text()
    assert "plat_dat->dma_tx_size = 256;" in dwmac_ipq
    assert "plat_dat->dma_rx_size = 256;" in dwmac_ipq

    p958f = (ROOT / "target/linux/qualcommax/patches-6.18/0958f-net-stmmac-optimize-dp-owner-xmit-vlan-csum-and-ipq5018-rings.patch").read_text()
    assert "stmmac_has_ip_ethertype" not in p958f, "0958f must not modify stmmac_has_ip_ethertype"
    assert "VLAN_ETH_HLEN" not in p958f, "0958f must not widen stmmac_has_ip_ethertype to VLAN_ETH_HLEN"
    assert "is_power_of_2(tx_size)" in p958f and "is_power_of_2(rx_size)" in p958f
    assert "DMA_MIN_TX_SIZE" in p958f and "DMA_MAX_TX_SIZE" in p958f
    assert "DMA_MIN_RX_SIZE" in p958f and "DMA_MAX_RX_SIZE" in p958f
    assert "dma_tx_size" in p958f and "dma_rx_size" in p958f
    assert "smp_load_acquire(&priv->dp_owner)" in p958f

    p959f = (ROOT / "target/linux/qualcommax/patches-6.18/0959f-net-dsa-qca8k-quiesce-all-cpu-ports-on-mtu-change.patch").read_text()
    p959f_added = "\n".join(
        l for l in p959f.splitlines() if l.startswith("+") and not l.startswith("+++")
    )
    assert "dsa_switch_for_each_cpu_port(dp, ds)" in p959f_added
    assert "QCA8K_PORT_STATUS_TXMAC | QCA8K_PORT_STATUS_RXMAC" in p959f_added
    assert "qca8k_port_set_status" not in p959f_added, "0959f must not call qca8k_port_set_status"

    p763 = (ROOT / "target/linux/generic/pending-6.18/763-net-dsa-qca8k-report-port-statistics-from-the-MIB.patch").read_text()
    assert "#define QCA8K_MIB_STATS_INTERVAL\t\t\t(3 * HZ)" in p763
    assert "schedule_delayed_work(&ms->work, QCA8K_MIB_STATS_INTERVAL);" in p763
    assert "QCA8K_MIB_STATS_MDIO_INTERVAL" not in p763 and "(15 * HZ)" not in p763

    dwmac_nss = (ROOT / "package/kernel/qca-dwmac-nss/src/qca_dwmac_nss.c").read_text()
    assert "struct dwmac_nss_pcpu_stats" in dwmac_nss
    assert "alloc_percpu(struct dwmac_nss_pcpu_stats)" in dwmac_nss
    assert "free_percpu(dwmac_nss_ports[i].pcpu_stats);" in dwmac_nss
    assert "atomic64_inc(" not in dwmac_nss, "Cross-core atomic64_inc left on hotpath in qca_dwmac_nss.c"
    assert dwmac_nss.count("u64_stats_update_begin_irqsave(&stats->syncp)") >= 2
    assert dwmac_nss.count("u64_stats_update_end_irqrestore(&stats->syncp, flags)") >= 2
    assert "u64_stats_update_begin(&stats->syncp)" not in dwmac_nss
    assert "u64_stats_update_end(&stats->syncp)" not in dwmac_nss

    dsa_nss = (ROOT / "package/kernel/qca-dsa-nss/src/qca_dsa_nss.c").read_text()
    assert "smp_load_acquire(&nodes[i].phase) == DSA_NSS_READY" in dsa_nss
    assert "smp_store_release(&n->phase, DSA_NSS_READY);" in dsa_nss
    assert "synchronize_rcu();" in dsa_nss
    assert "table_lock" not in dsa_nss, "Redundant table_lock must not remain in qca_dsa_nss.c"
    print("PASS wired dual-conduit & dataplane: 02_network, nss-lan (no fw_csum=1), stmmac 0958f (256/256 + pow2), qca8k 0959f (TXMAC|RXMAC)/763 (3*HZ), irqsave dwmac-nss, RCU dsa-nss")


def test_ecm_trim_and_lazy_diag_ring():
    ecm_mk = (ROOT / "package/kernel/qca-nss-ecm/Makefile").read_text()
    for flag in (
        "ECM_STATE_OUTPUT_ENABLE=n",
        "ECM_DB_ADVANCED_STATS_ENABLE=n",
        "ECM_TRACKER_DPI_SUPPORT_ENABLE=n",
        "ECM_DB_CLASSIFIER_TYPE_ASSIGNMENTS_TRACK_ENABLE=n",
        "ECM_BAND_STEERING_ENABLE=n",
    ):
        assert flag in ecm_mk, f"Missing {flag} in qca-nss-ecm/Makefile"
    assert "ECM_NON_PORTED_SUPPORT_ENABLE=y" not in ecm_mk, "Non-ported must remain disabled until quiesced"

    p78 = (ROOT / "package/kernel/qca-nss-ecm/patches/0078-nss-observe-bounded-per-flow-statistics-and-flush-reasons.patch").read_text()
    assert "kvcalloc(ECM_NSS_SYNC_DIAG_SIZE" in p78
    assert "kvfree(old);" in p78
    assert "if (unlikely(READ_ONCE(ecm_nss_flow_sync_diag)))" in p78

    p82 = (ROOT / "package/kernel/qca-nss-ecm/patches/0082-ecm-fix-state-output-and-advanced-stats-ifdef-guards.patch").read_text()
    assert "#ifdef ECM_STATE_OUTPUT_ENABLE" in p82
    assert "#ifdef ECM_DB_ADVANCED_STATS_ENABLE" in p82

    nss_wifi_mk = (ROOT / "package/network/services/nss-wifi/Makefile").read_text()
    assert "+kmod-ath11k-pci" not in nss_wifi_mk, "Dead kmod-ath11k-pci dep still in nss-wifi/Makefile"

    netifd_mk = (ROOT / "package/network/config/netifd/Makefile").read_text()
    assert "-DDEBUG=0" in netifd_mk and "-DDEBUG=1" not in netifd_mk
    print("PASS ECM/module trim: 5 unused ECM subsystems off, 0078 lazy ring, 0082 guards, no ath11k-pci dep, netifd -DDEBUG=0")


def test_idle_watchdogs_on_demand():
    # 1. nss-neighbor.init: only spawn ucode daemon when an enabled STA wifi-iface exists.
    nb_init = ROOT / "package/network/services/nss-wifi/files/nss-neighbor.init"
    subprocess.run(["sh", "-n", str(nb_init)], check=True)
    raw_nb = nb_init.read_text()
    for has_sta, expect_spawn in ((False, False), (True, True)):
        with tempfile.TemporaryDirectory(prefix="nss-nb-ondemand-") as tmp:
            base = Path(tmp)
            calls = base / "calls"
            uci_stub = (
                f'config_load() {{ :; }}\n'
                f'config_foreach() {{\n'
                f'  cb="$1"\n'
                f'  if [ "{int(has_sta)}" = "1" ]; then "$cb" sta0; else "$cb" ap0; fi\n'
                f'}}\n'
                f'config_get() {{\n'
                f'  case "$2:$3" in\n'
                f'    sta0:mode) eval "$1=sta" ;;\n'
                f'    ap0:mode) eval "$1=ap" ;;\n'
                f'    *) eval "$1=" ;;\n'
                f'  esac\n'
                f'}}\n'
                f'config_get_bool() {{ eval "$1=$4"; }}\n'
                f'procd_open_instance() {{ echo open >> "{calls}"; }}\n'
                f'procd_set_param() {{ echo "param:$*" >> "{calls}"; }}\n'
                f'procd_close_instance() {{ echo close >> "{calls}"; }}\n'
            )
            script = raw_nb.replace(". /lib/functions.sh", ":")
            res = subprocess.run(["sh"], input=uci_stub + script + "\nstart_service\n", text=True, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (has_sta, res.stderr)
            spawned = calls.exists() and "open" in calls.read_text()
            assert spawned == expect_spawn, (has_sta, spawned, expect_spawn)

    # 2. nss-sqm.init: only spawn ucode daemon when at least one sqm queue has enabled=1,
    #    and reload_service must use HUP when running or start otherwise (never stop/restart).
    sqm_init = ROOT / "package/network/services/sqm-scripts-nss/files/nss-sqm.init"
    subprocess.run(["sh", "-n", str(sqm_init)], check=True)
    raw_sqm = sqm_init.read_text()
    reload_body = raw_sqm[raw_sqm.index("reload_service()"):]
    assert "procd_send_signal nss-sqm '*' HUP" in reload_body, reload_body
    assert "\n\t\tstart\n" in reload_body, reload_body
    assert not re.search(r"\b(?:stop|restart)\b", reload_body), reload_body
    for sqm_en, expect_spawn in ((False, False), (True, True)):
        with tempfile.TemporaryDirectory(prefix="nss-sqm-ondemand-") as tmp:
            base = Path(tmp)
            calls = base / "calls"
            uci_stub = (
                f'config_load() {{ :; }}\n'
                f'config_foreach() {{ "$1" eth1; }}\n'
                f'config_get_bool() {{ eval "$1={int(sqm_en)}"; }}\n'
                f'procd_open_instance() {{ echo open >> "{calls}"; }}\n'
                f'procd_set_param() {{ echo "param:$*" >> "{calls}"; }}\n'
                f'procd_close_instance() {{ echo close >> "{calls}"; }}\n'
            )
            script = raw_sqm.replace(". /lib/functions.sh", ":")
            res = subprocess.run(["sh"], input=uci_stub + script + "\nstart_service\n", text=True, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (sqm_en, res.stderr)
            spawned = calls.exists() and "open" in calls.read_text()
            assert spawned == expect_spawn, (sqm_en, spawned, expect_spawn)
    for sqm_en, running, expected_action in (
        (True, True, ["signal:nss-sqm * HUP"]),
        (True, False, ["start"]),
        (False, True, ["start"]),
        (False, False, ["start"]),
    ):
        with tempfile.TemporaryDirectory(prefix="nss-sqm-reload-") as tmp:
            base = Path(tmp)
            calls = base / "calls"
            stub = (
                f'config_load() {{ :; }}\n'
                f'config_foreach() {{ "$1" eth1; }}\n'
                f'config_get_bool() {{ eval "$1={int(sqm_en)}"; }}\n'
                f'procd_running() {{ return {0 if running else 1}; }}\n'
                f'procd_send_signal() {{ echo "signal:$*" >> "{calls}"; }}\n'
                f'start() {{ echo start >> "{calls}"; }}\n'
                f'stop() {{ echo stop >> "{calls}"; }}\n'
                f'restart() {{ echo restart >> "{calls}"; }}\n'
            )
            script = raw_sqm.replace(". /lib/functions.sh", ":")
            res = subprocess.run(["sh"], input=stub + script + "\nreload_service\n", text=True, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (sqm_en, running, res.stderr)
            actions = calls.read_text().splitlines() if calls.exists() else []
            assert actions == expected_action, (sqm_en, running, actions, expected_action)
    print("PASS idle ucode watchdogs: nss-neighbor & nss-sqm on-demand spawn and HUP/start reload (no stop/restart)")


def test_ath11k_mac80211_hostapd_fixes():
    p237 = (ROOT / "package/kernel/mac80211/patches/nss/ath11k/237-006-ath11k-Allow-fast-rx-by-bypassing-stats-update.patch").read_text()
    assert "--- a/drivers/net/wireless/ath/ath11k/mac.c" not in p237, "Duplicate STA_AUTHORIZED hunk left in 237-006"

    p199 = (ROOT / "package/kernel/mac80211/patches/nss/ath11k/199-002-ath11k_nss-add-nss-driver-interface.patch").read_text()
    idx_eapol = p199.index("ath11k_nss_rx_eapol_to_pae_group(")
    eapol_fn = p199[idx_eapol:p199.index("\n+}\n", idx_eapol)]
    assert eapol_fn.index("ETH_P_PAE") < eapol_fn.index("skb_ensure_writable("), "EAPOL must check ETH_P_PAE before skb_ensure_writable"
    assert "+	u64 tx_bytes;" in p199 and "+	u64 rx_bytes;" in p199
    assert "BIT_ULL(NL80211_STA_INFO_TX_BYTES64)" in p199
    assert "BIT_ULL(NL80211_STA_INFO_RX_BYTES64)" in p199

    p921 = (ROOT / "package/kernel/mac80211/patches/nss/ath11k/999-921-ath11k-nss-expose-wifili-peer-stats-in-debugfs.patch").read_text()
    assert '"tx_bytes %llu\\n"' in p921 and '"rx_bytes %llu\\n"' in p921

    p207 = (ROOT / "package/kernel/mac80211/patches/nss/subsys/207-mac80211-add-nss-redirect-support.patch").read_text()
    assert "kfree(sk_buff);" not in p207 and p207.count("dev_kfree_skb_any(sk_buff);") == 2
    assert "skb_pull(skb, ETH_HLEN);" in p207
    assert "if (unlikely(sdata->nssctx))" in p207

    p9969 = (ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9969-ath11k-nss-route-fragments-to-SW1.patch").read_text()
    assert re.search(
        r"ab->nss\.enabled\s*\?\s*HAL_HASH_ROUTING_RING_SW1\s*:\s*\n\+\s*HAL_HASH_ROUTING_RING_TCL",
        p9969,
    ), "999-9969 must route fragments to SW1 (NSS) or TCL (host fallback)"

    p9984 = (ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9984-ath11k-ipq5018-4level-thermal-throttling.patch").read_text()
    assert "#define THERMAL_LEVELS  4" in p9984
    assert "case ATH11K_HW_IPQ5018_HW10:" in p9984
    assert "case ATH11K_HW_QCN6122_HW10:" in p9984
    assert "+\tparam.enable = 1;" in p9984
    for lvl in range(4):
        assert f"max_t(u32, ATH11K_THERMAL_CONFIG_DCOFF{lvl}, throttle_state)" in p9984
    wmi_idx = p9984.index("ath11k_wmi_send_thermal_mitigation_param_cmd(ar, &param);")
    ret_idx = p9984.index("+\t\treturn ret;", wmi_idx)
    state_idx = p9984.index("+\tar->thermal.throttle_state = throttle_state;", wmi_idx)
    assert ret_idx < state_idx, "WMI failure must return ret before updating ar->thermal.throttle_state"
    assert "ath11k_thermal_set_throttling(ar, 1);" not in p9984
    assert p9984.count("ath11k_thermal_set_throttling(ar, ar->thermal.throttle_state);") == 2
    assert "ath11k_mac_op_reconfig_complete" in p9984
    reconfig_hunk = p9984[p9984.index("ath11k_reg_set_cc(ar);"):]
    assert "ath11k_thermal_set_throttling(ar, ar->thermal.throttle_state);" in reconfig_hunk
    assert "ab->is_reset" in reconfig_hunk

    assert "\nCONFIG_WNM=y\n" in (ROOT / "package/network/services/hostapd/files/hostapd-basic.config").read_text()
    assert "\nCONFIG_WNM=y\n" in (ROOT / "package/network/services/hostapd/files/wpa_supplicant-basic.config").read_text()
    print("PASS ath11k/mac80211/hostapd: no dup branch, EAPOL fast-check, u64/BYTES64 peer stats, 999-9969 SW1/TCL, 207 RX batching, 999-9984 4-level thermal+SSR, WNM")


def test_ci_workflow_gates():
    ci_path = ROOT / ".github/workflows/ci.yml"
    ci_text = ci_path.read_text()

    main_hdr = "      - name: Test NSS Wi-Fi, relay and DNS control paths\n"
    diag_hdr = "      - name: Run legacy 6.12/backports-7.2 diagnostic tests (non-blocking)\n"
    upload_hdr = "      - name: Upload bin to artifacts\n"
    assert main_hdr in ci_text and diag_hdr in ci_text and upload_hdr in ci_text

    main_step = ci_text[ci_text.index(main_hdr):ci_text.index(diag_hdr)]
    diag_step = ci_text[ci_text.index(diag_hdr):ci_text.index(upload_hdr)]

    assert "continue-on-error: true" not in main_step, "Main CI test gate must remain blocking"
    assert "continue-on-error: true" in diag_step, "Legacy diagnostic step must have continue-on-error: true"
    assert 'sh -n "$script"' in main_step
    assert 'if [ -n "$DP_SOURCE" ]; then' in diag_step
    for ucode_test in (
        "test-nss-sqm-native.py",
        "test-nss-neighbor-native.py",
        "test-nss-maintenance-ablation.py",
    ):
        assert re.search(
            rf'LD_LIBRARY_PATH="\$\{{PWD\}}/staging_dir/hostpkg/lib[^\n]*\\\n\s+python3 scripts/tests/{re.escape(ucode_test)}',
            main_step,
        ), f"Missing LD_LIBRARY_PATH wrapper for {ucode_test} in ci.yml"

    for label, step in (("main", main_step), ("diag", diag_step)):
        run_body = textwrap.dedent(step.split("run: |\n", 1)[1])
        res = subprocess.run(["bash", "-n"], input=run_body, text=True, capture_output=True)
        assert res.returncode == 0, (label, res.stderr)

    main_tests = re.findall(r"scripts/tests/(test-[^\s'\"\\]+\.py)", main_step)
    diag_tests = re.findall(r"scripts/tests/(test-[^\s'\"\\]+\.py)", diag_step)
    assert len(main_tests) == len(set(main_tests)) == 39, (len(main_tests), len(set(main_tests)))
    assert len(diag_tests) == len(set(diag_tests)) == 48, (len(diag_tests), len(set(diag_tests)))
    assert set(main_tests).isdisjoint(set(diag_tests)), sorted(set(main_tests) & set(diag_tests))
    assert "test-ax3000-perf-memory.py" in main_tests

    ci_tests = set(main_tests) | set(diag_tests)
    assert len(ci_tests) == 87
    for name in sorted(ci_tests):
        assert (ROOT / "scripts/tests" / name).exists(), f"CI references missing test script: {name}"

    disk_tests = {p.name for p in (ROOT / "scripts/tests").glob("test-*.py")}
    standalone_legacy = {
        "test-nss-host-queue-stats.py",
        "test-nss-peer-lifetime.py",
        "test-nss-qos-direction.py",
    }
    missing_from_ci = sorted(disk_tests - standalone_legacy - ci_tests)
    assert not missing_from_ci, f"Test scripts omitted from .github/workflows/ci.yml: {missing_from_ci}"
    print("PASS .github/workflows/ci.yml: 39 blocking + 48 continue-on-error diagnostic tests (87 unique, zero omitted, bash -n OK)")


def test_sysupgrade_deadlock_and_dsa_tagging_fixes():
    # 1. stmmac 0958g + qca_dwmac.h: in-place qca_dwmac_dp_reopen() without dev_close/dev_open bounce.
    hdr = (ROOT / "target/linux/qualcommax/files/include/linux/soc/qcom/qca_dwmac.h").read_text()
    assert "int qca_dwmac_dp_reopen(struct net_device *dev);" in hdr

    p958g = ROOT / "target/linux/qualcommax/patches-6.18/0958g-net-stmmac-add-qca-dwmac-dp-reopen-without-netdev-bounce.patch"
    p958g_txt = p958g.read_text()
    assert "EXPORT_SYMBOL(qca_dwmac_dp_reopen);" in p958g_txt
    assert "__stmmac_release(dev);" in p958g_txt
    assert "__stmmac_open(dev, dma_conf);" in p958g_txt
    assert "stmmac_set_rx_mode(dev);" in p958g_txt
    with tempfile.TemporaryDirectory(prefix="stmmac-0958g-test-") as tmp:
        tree = Path(tmp)
        st = tree / "drivers/net/ethernet/stmicro/stmmac"
        st.mkdir(parents=True)
        (st / "stmmac_main.c").write_text(
            "\n" * 6601
            + "\treturn 0;\n"
            + "}\n"
            + "\n"
            + "static netdev_features_t stmmac_fix_features(struct net_device *dev,\n"
            + "\t\t\t\t\t     netdev_features_t features)\n"
            + "{\n"
        )
        res = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(p958g)], cwd=tree, text=True, capture_output=True)
        assert res.returncode == 0, (res.stdout, res.stderr)

    # 2. qca-dwmac-nss: uses qca_dwmac_dp_reopen(), never dev_close/dev_open, tracks closing at priority 200.
    dwmac_nss = (ROOT / "package/kernel/qca-dwmac-nss/src/qca_dwmac_nss.c").read_text()
    dwmac_code = re.sub(r"/\*.*?\*/|//[^\n]*", "", dwmac_nss, flags=re.S)
    assert "err = qca_dwmac_dp_reopen(netdev);" in dwmac_code
    assert "dev_close(" not in dwmac_code and "dev_open(" not in dwmac_code
    assert "dwmac_nss_closing_nb" in dwmac_nss and ".priority = 200," in dwmac_nss
    assert "bool running = system_state == SYSTEM_RUNNING;" in dwmac_nss
    assert "dwmac_nss_port_unwind(port, DWMAC_NSS_PORT_ARMED, running,\n\t\t\t\t      running && !port->closing);" in dwmac_nss

    # 3. qca-dsa-nss: in_owner_op re-entrancy guard prevents owner_lock self-deadlock.
    dsa_nss = (ROOT / "package/kernel/qca-dsa-nss/src/qca_dsa_nss.c").read_text()
    assert "in_owner_op" in dsa_nss
    assert dsa_nss.count("bool prev_in_owner_op = in_owner_op;") == 2
    assert dsa_nss.count("in_owner_op = prev_in_owner_op;") == 2
    assert "if (!relevant || !initialised || stopping || in_owner_op)" in dsa_nss
    assert "in_owner_op ||\n\t    info->attr->id != SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING" in dsa_nss

    # 4. nss-wifi.init prepare_wired_tagging(): quiesces preinit-opened DSA ports & conduits on -EBUSY.
    nss_init = ROOT / "package/network/services/nss-wifi/files/nss-wifi.init"
    subprocess.run(["sh", "-n", str(nss_init)], check=True)
    raw_nss = nss_init.read_text()
    with tempfile.TemporaryDirectory(prefix="nss-tagging-ebusy-") as tmp:
        base = Path(tmp)
        for conduit, uppers in (("eth0", ("wan",)), ("eth1", ("lan1", "lan2", "lan3"))):
            cdir = base / "sys/class/net" / conduit
            (cdir / "dsa").mkdir(parents=True)
            (cdir / "dsa/tagging").write_text("qca\n")
            for u in uppers:
                (cdir / f"upper_{u}").mkdir()
        ip_log = base / "ip.log"
        busy_flag = base / "busy"
        busy_flag.write_text("1")
        script = raw_nss.replace(". /lib/functions.sh", ":").replace("/sys/", str(base / "sys") + "/")
        harness = f'''
modprobe() {{ :; }}
ip() {{
    echo "$*" >> "{ip_log}"
    if [ "$*" = "link set dev eth1 down" ]; then
        rm -f "{busy_flag}"
    fi
}}
printf() {{
    if [ "$2" = "qca-8021q" ] && [ -f "{busy_flag}" ]; then
        return 1
    fi
    command printf "$@"
}}
'''
        res = subprocess.run(["sh"], input=harness + script + "\nprepare_wired_tagging\n", text=True, capture_output=True)
        assert res.returncode == 0 and res.stderr == "", (res.returncode, res.stdout, res.stderr)
        assert (base / "sys/class/net/eth0/dsa/tagging").read_text().strip() == "qca-8021q"
        assert (base / "sys/class/net/eth1/dsa/tagging").read_text().strip() == "qca-8021q"
        down_cmds = set(ip_log.read_text().splitlines())
        for iface in ("eth0", "eth1", "wan", "lan1", "lan2", "lan3"):
            assert f"link set dev {iface} down" in down_cmds, (iface, down_cmds)
    print("PASS sysupgrade deadlock & DSA tagging: 0958g qca_dwmac_dp_reopen, dwmac-nss closing_nb, dsa-nss in_owner_op, nss-wifi -EBUSY quiesce-retry")


def test_ax3000_latency_opt_and_fastlane():
    # 1. hostapd.uc + mac80211.sh preserve explicit he_spr_sr_control=0 while keeping default 3.
    hostapd_uc = (ROOT / "package/network/config/wifi-scripts/files-ucode/usr/share/ucode/wifi/hostapd.uc").read_text()
    assert "if (!config.he_spr_psr_enabled && config.he_spr_sr_control !== 0)" in hostapd_uc
    mac_sh = (ROOT / "package/network/config/wifi-scripts/files/lib/netifd/wireless/mac80211.sh").read_text()
    assert '[ "$he_spr_psr_enabled" -gt 0 ] || [ "$he_spr_sr_control" = 0 ] || he_spr_sr_control=$((he_spr_sr_control | (1 << 0)))' in mac_sh
    for sr_in, sr_exp in (("0", "0"), ("3", "3"), ("2", "3")):
        res = subprocess.run(
            ["sh", "-c", f'he_spr_psr_enabled=0; he_spr_sr_control={sr_in}; '
             '[ "$he_spr_psr_enabled" -gt 0 ] || [ "$he_spr_sr_control" = 0 ] || he_spr_sr_control=$((he_spr_sr_control | (1 << 0))); '
             'printf "%s" "$he_spr_sr_control"'],
            text=True, capture_output=True, check=True,
        )
        assert res.stdout == sr_exp, (sr_in, res.stdout, sr_exp)

    # 2. nss-edma.qos tree_sig() detects target/interval edits while converging 13992us == 14ms.
    qos_text = (ROOT / "package/network/services/sqm-scripts-nss/files/nss-edma.qos").read_text()
    fn_start = qos_text.index("_kbit()")
    fn_end = qos_text.index("\nleaf_opts()", fn_start)
    qos_fns = qos_text[fn_start:fn_end]
    tc_2ms = "qdisc nssfq_codel 10: 2:2 limit 128p flows 128 quantum 305 target 2ms interval 40ms set_default\n"
    tc_2000us = "qdisc nssfq_codel 10: 2:2 limit 128 flows 128 quantum 305 target 2000us interval 40000us set_default\n"
    tc_5ms = "qdisc nssfq_codel 10: 2:2 limit 128p flows 128 quantum 305 target 5ms interval 100ms set_default\n"
    tc_auto_spec = "qdisc nssfq_codel 10: 1: limit 1024 target 13992us interval 109992us quantum 1522 set_default\n"
    tc_auto_live = "qdisc nssfq_codel 10: 1: limit 1024p target 14ms interval 110ms quantum 1522 set_default\n"
    sh_sig = (
        qos_fns
        + "\nsig() { printf '%s' \"$1\" | tree_sig; }\n"
        + 'test "$(_time_us 1.5ms)" = "1500"\n'
        + 'test "$(_time_us 13.9ms)" = "13900"\n'
        + 'test "$(_time_us 1.25s)" = "1250000"\n'
        + 'test "$(_time_us 500us)" = "500"\n'
        + f's_2ms="$(sig "{tc_2ms}")"\n'
        + f's_2000us="$(sig "{tc_2000us}")"\n'
        + f's_5ms="$(sig "{tc_5ms}")"\n'
        + f's_aspec="$(sig "{tc_auto_spec}")"\n'
        + f's_alive="$(sig "{tc_auto_live}")"\n'
        + 'test "$s_2ms" = "$s_2000us"\n'
        + 'test "$s_2ms" != "$s_5ms"\n'
        + 'test "$s_aspec" = "$s_alive"\n'
    )
    subprocess.run(["sh"], input=sh_sig, text=True, check=True)

    # 3. 99-redmi-ax3000-latency-opt + ax3000-latency-defaults.sh + 20-ax3000-wireless:
    uci_def = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-latency-opt"
    helper = ROOT / "target/linux/qualcommax/ipq50xx/base-files/lib/functions/ax3000-latency-defaults.sh"
    hotplug = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/hotplug.d/ieee80211/20-ax3000-wireless"
    for p in (uci_def, helper, hotplug):
        subprocess.run(["sh", "-n", str(p)], check=True)

    mock_uci_bin = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

db_path = Path(os.environ["MOCK_UCI_DB"])
db = json.loads(db_path.read_text())
args = sys.argv[1:]
if args and args[0] == "-q":
    args = args[1:]
cmd = args[0]

def get_val(spec):
    pkg, rest = spec.split(".", 1)
    if "." in rest:
        sec, opt = rest.split(".", 1)
        return db.get(pkg, {}).get(sec, {}).get(opt)
    return db.get(pkg, {}).get(rest, {}).get(".type")

if cmd == "get":
    v = get_val(args[1])
    if v is None:
        sys.exit(1)
    if isinstance(v, list):
        print(" ".join(v))
    else:
        print(v)
elif cmd == "set":
    spec, val = args[1].split("=", 1)
    pkg, rest = spec.split(".", 1)
    if "." in rest:
        sec, opt = rest.split(".", 1)
        db.setdefault(pkg, {}).setdefault(sec, {})[opt] = val
    else:
        db.setdefault(pkg, {}).setdefault(rest, {})[".type"] = val
    db_path.write_text(json.dumps(db))
elif cmd == "del_list":
    spec, val = args[1].split("=", 1)
    pkg, rest = spec.split(".", 1)
    sec, opt = rest.split(".", 1)
    lst = db.get(pkg, {}).get(sec, {}).get(opt)
    if isinstance(lst, list):
        db[pkg][sec][opt] = [x for x in lst if x != val]
        db_path.write_text(json.dumps(db))
elif cmd == "show":
    pkg = args[1]
    for sec, opts in db.get(pkg, {}).items():
        print(f"{pkg}.{sec}={opts.get('.type', '')}")
        for k, v in opts.items():
            if k == ".type":
                continue
            if isinstance(v, list):
                print(f"{pkg}.{sec}.{k}=" + " ".join(f"'{x}'" for x in v))
            else:
                print(f"{pkg}.{sec}.{k}='{v}'")
elif cmd == "commit":
    pass
'''
    import json
    base_state = {
        "system": {"@system[0]": {".type": "system", "hostname": "ImmortalWrt"}},
        "firewall": {},
        "ecm": {"main": {".type": "ecm", "enabled": "1"}},
        "sqm": {
            "nss_ap": {".type": "queue", "interface": "phy0-ap0", "script": "nss-edma.qos", "upload": "95000", "etarget": "5ms", "fastlane": "0"},
            "nss_wwan": {".type": "queue", "interface": "phy1-sta0", "script": "nss-edma.qos", "upload": "200000", "etarget": "5ms", "fastlane": "0"},
        },
        "wireless": {
            "radio0": {".type": "wifi-device", "band": "2g", "path": "platform/soc@0/c000000.wifi", "cell_density": "1", "rts": "1024", "hostapd_options": ["he_mu_edca_ac_be_timer=0", "tx_queue_data2_burst=2.0"]},
            "default_radio0": {".type": "wifi-iface", "device": "radio0", "mode": "ap", "ssid": "Redmi_LAN"},
            "radio1": {".type": "wifi-device", "band": "5g", "path": "platform/soc@0/b00a040.wifi", "cell_density": "1"},
            "wifinet3": {".type": "wifi-iface", "device": "radio1", "mode": "sta", "network": "wwan", "ssid": "TP-LINK_3A"},
        },
    }

    def run_migration(board, initial_db, hotplug_stages=None):
        with tempfile.TemporaryDirectory(prefix="ax3000-lat-opt-") as tmp:
            t = Path(tmp)
            (t / "tmp/sysinfo").mkdir(parents=True)
            if board is not None:
                (t / "tmp/sysinfo/board_name").write_text(board + "\n")
            (t / "etc").mkdir()
            (t / "lib/functions").mkdir(parents=True)
            nft_path = t / "etc/nftables-ax3000-fastlane.nft"
            helper_dst = t / "lib/functions/ax3000-latency-defaults.sh"
            helper_txt = helper.read_text().replace("/tmp/sysinfo", str(t / "tmp/sysinfo"))
            helper_dst.write_text(helper_txt)
            uci_txt = (
                uci_def.read_text()
                .replace("/tmp/sysinfo", str(t / "tmp/sysinfo"))
                .replace("/etc/nftables-ax3000-fastlane.nft", str(nft_path))
                .replace("/lib/functions/ax3000-latency-defaults.sh", str(helper_dst))
            )
            uci_bin = t / "uci"
            uci_bin.write_text(mock_uci_bin)
            uci_bin.chmod(0o755)
            ubus_log = t / "ubus.log"
            ubus_bin = t / "ubus"
            ubus_bin.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{ubus_log}"\n')
            ubus_bin.chmod(0o755)
            db_file = t / "uci.json"
            db_file.write_text(json.dumps(initial_db))
            env = os.environ | {"PATH": str(t) + ":" + os.environ["PATH"], "MOCK_UCI_DB": str(db_file)}
            res = subprocess.run(["sh"], input=uci_txt, text=True, env=env, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (board, res.stderr)
            if hotplug_stages:
                hp_txt = (
                    hotplug.read_text()
                    .replace("/tmp/sysinfo", str(t / "tmp/sysinfo"))
                    .replace("/lib/functions/ax3000-latency-defaults.sh", str(helper_dst))
                )
                for stage_wireless in hotplug_stages:
                    if stage_wireless is not None:
                        db = json.loads(db_file.read_text())
                        db["wireless"] = stage_wireless
                        db_file.write_text(json.dumps(db))
                    res2 = subprocess.run(["sh"], input="ACTION=add\n" + hp_txt, text=True, env=env, capture_output=True)
                    assert res2.returncode == 0 and res2.stderr == "", res2.stderr
            ubus_calls = ubus_log.read_text().splitlines() if ubus_log.exists() else []
            return json.loads(db_file.read_text()), nft_path.read_text() if nft_path.exists() else None, ubus_calls

    # 3a. Sibling board untouched (never invokes ubus).
    sib_db, sib_nft, sib_ubus = run_migration("xiaomi,ax6000", base_state, hotplug_stages=[None])
    assert sib_db == base_state and sib_nft is None and sib_ubus == []

    # 3b. Sysupgrade on redmi,ax3000: updates radio0/default_radio0/sqm.nss_ap/ecm/firewall, preserves radio1/wifinet3/nss_wwan.
    up_db, up_nft, up_ubus = run_migration("redmi,ax3000", base_state, hotplug_stages=[None])
    assert up_nft is not None and "table netdev ax3000_fastlane" in up_nft
    assert "devices = { lan1, lan2, lan3 }" in up_nft
    assert "ip dscp ef meta priority set 100:0" in up_nft and "ip6 dscp ef meta priority set 100:0" in up_nft
    assert up_db["firewall"]["ax3000_fastlane"] == {
        ".type": "include", "type": "nftables", "position": "ruleset-append",
        "path": up_db["firewall"]["ax3000_fastlane"]["path"], "enabled": "1",
    }
    assert up_db["ecm"]["main"]["dscp_classifier"] == "1"
    assert up_db["sqm"]["nss_ap"]["etarget"] == "2ms" and up_db["sqm"]["nss_ap"]["fastlane"] == "1"
    assert up_db["sqm"]["nss_ap"]["eqdisc_opts"] == "flows 128 interval 40ms quantum 305"
    assert up_db["sqm"]["nss_wwan"] == base_state["sqm"]["nss_wwan"]
    assert up_db["wireless"]["radio0"]["he_twt_responder"] == "0"
    assert up_db["wireless"]["radio0"]["he_spr_sr_control"] == "0"
    assert up_db["wireless"]["radio0"]["he_spr_non_srg_obss_pd_max_offset"] == "20"
    assert up_db["wireless"]["radio0"]["rts"] == "2347"
    assert up_db["wireless"]["radio0"]["tx_queue_data2_burst"] == "1.0"
    assert up_db["wireless"]["radio0"]["cell_density"] == "1"
    assert up_db["wireless"]["radio0"]["rssi_ignore_probe_request"] == "-78"
    assert up_db["wireless"]["radio0"]["hostapd_options"] == ["he_mu_edca_ac_be_timer=0"]
    assert up_db["wireless"]["default_radio0"]["uapsd_advertisement_enabled"] == "0"
    assert up_db["wireless"]["radio1"] == base_state["wireless"]["radio1"]
    assert up_db["wireless"]["wifinet3"] == base_state["wireless"]["wifinet3"]
    assert up_db["system"]["@system[0]"]["ax3000_latency_rev"] == "3"
    assert up_ubus == []

    # 3b-ii. Rev 1 -> Rev 3 upgrade adds he_spr_non_srg_obss_pd_max_offset=20 & rssi_ignore_probe_request=-78 without clobbering user settings.
    rev1_state = json.loads(json.dumps(up_db))
    rev1_state["system"]["@system[0]"]["ax3000_latency_rev"] = "1"
    del rev1_state["wireless"]["radio0"]["he_spr_non_srg_obss_pd_max_offset"]
    del rev1_state["wireless"]["radio0"]["rssi_ignore_probe_request"]
    rev1_state["wireless"]["radio0"]["cell_density"] = "3"
    r12_db, _, r12_ubus = run_migration("redmi,ax3000", rev1_state, hotplug_stages=[None])
    assert r12_db["system"]["@system[0]"]["ax3000_latency_rev"] == "3"
    assert r12_db["wireless"]["radio0"]["he_spr_non_srg_obss_pd_max_offset"] == "20"
    assert r12_db["wireless"]["radio0"]["rssi_ignore_probe_request"] == "-78"
    assert r12_db["wireless"]["radio0"]["cell_density"] == "3"
    assert r12_ubus == []

    # 3b-iii. Rev 2 -> Rev 3 upgrade sets rssi_ignore_probe_request=-78 if unset/0, preserves custom non-zero value.
    rev2_zero = json.loads(json.dumps(up_db))
    rev2_zero["system"]["@system[0]"]["ax3000_latency_rev"] = "2"
    rev2_zero["wireless"]["radio0"]["rssi_ignore_probe_request"] = "0"
    r23z_db, _, _ = run_migration("redmi,ax3000", rev2_zero, hotplug_stages=[None])
    assert r23z_db["system"]["@system[0]"]["ax3000_latency_rev"] == "3"
    assert r23z_db["wireless"]["radio0"]["rssi_ignore_probe_request"] == "-78"

    rev2_custom = json.loads(json.dumps(up_db))
    rev2_custom["system"]["@system[0]"]["ax3000_latency_rev"] = "2"
    rev2_custom["wireless"]["radio0"]["rssi_ignore_probe_request"] = "-82"
    r23c_db, _, _ = run_migration("redmi,ax3000", rev2_custom, hotplug_stages=[None])
    assert r23c_db["system"]["@system[0]"]["ax3000_latency_rev"] == "3"
    assert r23c_db["wireless"]["radio0"]["rssi_ignore_probe_request"] == "-82"

    # 3c. Idempotency: M3 A/B edits (e.g. cell_density=3, burst=0) are never clobbered and ubus is never called once rev=3.
    up_db["wireless"]["radio0"]["cell_density"] = "3"
    up_db["wireless"]["radio0"]["tx_queue_data2_burst"] = "0"
    re_db, _, re_ubus = run_migration("redmi,ax3000", up_db, hotplug_stages=[None, None])
    assert re_db["wireless"]["radio0"]["cell_density"] == "3"
    assert re_db["wireless"]["radio0"]["tx_queue_data2_burst"] == "0"
    assert re_ubus == []

    # 3d. Clean factory boot: radio0 absent at uci-defaults and on early phy1 add (no ubus),
    #     configured on radio0 add (ubus invoked once), and skipped on subsequent phy1 add.
    factory_state = dict(base_state, wireless={})
    only_radio1_wireless = {
        "radio1": base_state["wireless"]["radio1"],
        "wifinet3": base_state["wireless"]["wifinet3"],
    }
    fac_db, fac_nft, fac_ubus = run_migration(
        "redmi,ax3000",
        factory_state,
        hotplug_stages=[only_radio1_wireless, base_state["wireless"], None],
    )
    assert fac_nft is not None and fac_db["system"]["@system[0]"]["ax3000_latency_rev"] == "3"
    assert fac_db["wireless"]["radio0"]["he_spr_sr_control"] == "0"
    assert fac_db["wireless"]["radio0"]["he_spr_non_srg_obss_pd_max_offset"] == "20"
    assert fac_db["wireless"]["radio0"]["rssi_ignore_probe_request"] == "-78"
    assert fac_db["wireless"]["radio1"] == base_state["wireless"]["radio1"]
    assert fac_db["wireless"]["wifinet3"] == base_state["wireless"]["wifinet3"]
    assert fac_ubus == ["call network.wireless retry"]

    # 3e. Non-2g radio0 guard: never applies or invokes ubus when radio0 is absent or 5g.
    absent_db, _, absent_ubus = run_migration("redmi,ax3000", dict(base_state, wireless={}), hotplug_stages=[None])
    assert "ax3000_latency_rev" not in absent_db["system"]["@system[0]"] and absent_ubus == []
    non2g_db, _, non2g_ubus = run_migration(
        "redmi,ax3000",
        dict(base_state, wireless={"radio0": base_state["wireless"]["radio1"]}),
        hotplug_stages=[None],
    )
    assert "ax3000_latency_rev" not in non2g_db["system"]["@system[0]"] and non2g_ubus == []

    # 4. 999-9986 SRNG patch + dwmac_nss_skb_wants_gro ASan/UBSan verification.
    p9986 = (ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9986-ath11k-reduce-srng-coalescing-latency.patch").read_text()
    for macro, val in (
        ("HAL_SRNG_INT_BATCH_THRESHOLD_TX", "16"),
        ("HAL_SRNG_INT_BATCH_THRESHOLD_RX", "16"),
        ("HAL_SRNG_INT_TIMER_THRESHOLD_TX", "128"),
        ("HAL_SRNG_INT_TIMER_THRESHOLD_RX", "128"),
        ("HAL_SRNG_INT_TIMER_THRESHOLD_OTHER", "64"),
    ):
        assert f"+#define {macro} {val}\n" in p9986, (macro, val)
    p9986_diff = p9986[p9986.index("--- a/"):]
    assert "ath11k_dp_alloc" not in p9986_diff and "ath11k_dp_srng_cleanup" not in p9986_diff

    dwmac_src = (ROOT / "package/kernel/qca-dwmac-nss/src/qca_dwmac_nss.c").read_text()
    idx = dwmac_src.index("static bool dwmac_nss_skb_wants_gro(")
    depth, end = 0, dwmac_src.index("{", idx)
    while True:
        depth += (dwmac_src[end] == "{") - (dwmac_src[end] == "}")
        end += 1
        if depth == 0:
            break
    wants_gro_fn = dwmac_src[idx:end]
    with tempfile.TemporaryDirectory(prefix="dwmac-gro-test-") as tmp:
        csrc = Path(tmp) / "test.c"
        cexe = Path(tmp) / "test"
        csrc.write_text(r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint16_t __be16;
#define ETH_P_8021Q 0x8100
#define ETH_P_8021AD 0x88A8
#define ETH_P_IP 0x0800
#define ETH_P_IPV6 0x86DD
#define ETH_P_ARP 0x0806
#define IPPROTO_TCP 6
#define IPPROTO_UDP 17
#define NEXTHDR_TCP 6
#define VLAN_HLEN 4
static inline __be16 htons(uint16_t x) { return (uint16_t)((x >> 8) | (x << 8)); }
struct vlan_hdr { __be16 h_vlan_TCI; __be16 h_vlan_encapsulated_proto; };
struct iphdr { uint8_t ihl; uint8_t protocol; };
struct ipv6hdr { uint8_t nexthdr; };
struct sk_buff { unsigned len; __be16 protocol; const void *hdr; unsigned hdr_len; };
static void *skb_header_pointer(const struct sk_buff *skb, int offset, int len, void *buf) {
    if (!skb->hdr || offset < 0 || (unsigned)(offset + len) > skb->hdr_len) return NULL;
    memcpy(buf, (const char *)skb->hdr + offset, (size_t)len);
    return buf;
}
''' + wants_gro_fn + r'''
struct vlan_ip4 { struct vlan_hdr vh; struct iphdr ip; };
struct vlan_ip6 { struct vlan_hdr vh; struct ipv6hdr ip6; };
int main(void) {
    struct iphdr tcp4 = {.ihl=5, .protocol=IPPROTO_TCP};
    struct iphdr udp4 = {.ihl=5, .protocol=IPPROTO_UDP};
    struct vlan_ip4 vtcp4 = {{0, htons(ETH_P_IP)}, {.ihl=5, .protocol=IPPROTO_TCP}};
    struct vlan_ip4 vudp4 = {{0, htons(ETH_P_IP)}, {.ihl=5, .protocol=IPPROTO_UDP}};
    struct vlan_ip6 vtcp6 = {{0, htons(ETH_P_IPV6)}, {.nexthdr=NEXTHDR_TCP}};
    assert(dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=200, .protocol=htons(ETH_P_IP), .hdr=&tcp4, .hdr_len=sizeof(tcp4)}));
    assert(!dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=128, .protocol=htons(ETH_P_IP), .hdr=&tcp4, .hdr_len=sizeof(tcp4)}));
    assert(!dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=200, .protocol=htons(ETH_P_IP), .hdr=&udp4, .hdr_len=sizeof(udp4)}));
    assert(dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=200, .protocol=htons(ETH_P_8021Q), .hdr=&vtcp4, .hdr_len=sizeof(vtcp4)}));
    assert(!dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=200, .protocol=htons(ETH_P_8021Q), .hdr=&vudp4, .hdr_len=sizeof(vudp4)}));
    assert(dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=200, .protocol=htons(ETH_P_8021AD), .hdr=&vtcp6, .hdr_len=sizeof(vtcp6)}));
    assert(!dwmac_nss_skb_wants_gro(&(struct sk_buff){.len=200, .protocol=htons(ETH_P_ARP), .hdr=NULL, .hdr_len=0}));
    return 0;
}
''')
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)
    print("PASS ax3000 latency-opt & fastlane: hostapd.uc/mac80211.sh he_spr_sr_control=0, nss-edma.qos tree_sig, uci-defaults/hotplug migration, 999-9986 SRNG, dwmac GRO filter")


def test_ax3000_lan_rtt_optimizations():
    lan_init = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/init.d/ax3000-lan-rtt"
    lan_hp = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/hotplug.d/iface/99-ax3000-lan-rtt"
    lan_uci = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-lan-rtt"
    net_tune = ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-net-tune"
    fw4_p002 = ROOT / "package/network/config/firewall4/patches/002-firewall4-omit-empty-chains-and-exempt-lan-synflood.patch"

    for p in (lan_init, lan_hp, lan_uci, net_tune):
        assert p.exists(), p
        subprocess.run(["sh", "-n", str(p)], check=True)
    assert "/etc/init.d/ax3000-lan-rtt enable" in net_tune.read_text()

    # Verify firewall4 patch 002 covers empty base chains and LAN syn_flood exemption.
    p002_txt = fw4_p002.read_text()
    for token in (
        "has_helper", "has_dstnat", "has_raw_pre", "has_raw_out",
        "has_mtu_fix", "has_mangle_pre", "has_mangle_post",
        "has_mangle_in", "has_mangle_out", "has_mangle_fwd",
        "{% if (has_mangle_post): %}", "{% if (has_mangle_fwd): %}",
        "synflood_exempt_devs", "iifname != {{ fw4.set(synflood_exempt_devs) }}",
    ):
        assert token in p002_txt, token

    # Verify ax3000-lan-rtt applies pfifo_fast + br-lan cubic route on redmi,ax3000,
    # respects explicit SQM qdisc on eth1, and skips sibling boards.
    init_txt = lan_init.read_text()
    for board, cur_qdisc, expect_tc, expect_ip in (
        ("redmi,ax3000", "qdisc fq_codel 0: root refcnt 2", True, True),
        ("redmi,ax3000", "qdisc nssfq_codel 10: root refcnt 9", False, True),
        ("xiaomi,ax6000", "qdisc fq_codel 0: root refcnt 2", False, False),
    ):
        with tempfile.TemporaryDirectory(prefix="ax3000-lan-rtt-") as tmp:
            t = Path(tmp)
            (t / "tmp/sysinfo").mkdir(parents=True)
            (t / "tmp/sysinfo/board_name").write_text(board + "\n")
            (t / "sys/class/net/eth1").mkdir(parents=True)
            (t / "sys/class/net/br-lan").mkdir(parents=True)
            log = t / "cmds.log"
            (t / "tc").write_text(
                f'#!/bin/sh\nif [ "$1" = "qdisc" ] && [ "$2" = "show" ]; then echo "{cur_qdisc}"; exit 0; fi\n'
                f'printf "tc %s\\n" "$*" >> "{log}"\n'
            )
            (t / "tc").chmod(0o755)
            (t / "ip").write_text(
                f'#!/bin/sh\nif [ "$2" = "route" ] && [ "$3" = "show" ]; then echo "192.168.1.0/24 proto kernel scope link src 192.168.1.1"; exit 0; fi\n'
                f'printf "ip %s\\n" "$*" >> "{log}"\n'
            )
            (t / "ip").chmod(0o755)
            script = (
                init_txt
                .replace("/tmp/sysinfo", str(t / "tmp/sysinfo"))
                .replace("/sys/class/net", str(t / "sys/class/net"))
            )
            # Strip rc.common shebang and invoke start
            body = "\n".join(script.splitlines()[1:]) + "\nstart\n"
            env = os.environ | {"PATH": str(t) + ":" + os.environ["PATH"]}
            res = subprocess.run(["sh"], input=body, text=True, env=env, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (board, res.stderr)
            cmds = log.read_text().splitlines() if log.exists() else []
            has_tc = any("tc qdisc replace dev eth1 root pfifo_fast" in c for c in cmds)
            has_ip = any("congctl cubic initcwnd 16 initrwnd 16" in c and "quickack" not in c for c in cmds)
            assert has_tc == expect_tc, (board, cur_qdisc, cmds)
            assert has_ip == expect_ip, (board, cur_qdisc, cmds)

    # Verify 99-redmi-ax3000-lan-rtt consolidates the 6 LAN rules into a single jump sub-chain,
    # sets both table-prepend and chain-prepend firewall includes, and skips sibling boards.
    uci_txt = lan_uci.read_text()
    assert "chain ax3000_lan_fast {" in uci_txt
    assert 'oifname "br-lan" meta priority none jump ax3000_lan_fast' in uci_txt
    assert uci_txt.count("meta priority set 0:6 return") == 6
    assert "ax3000_lan_rtt_rev" in uci_txt
    for board, expect_files in (("redmi,ax3000", True), ("xiaomi,ax6000", False)):
        with tempfile.TemporaryDirectory(prefix="ax3000-lan-uci-") as tmp:
            t = Path(tmp)
            (t / "tmp/sysinfo").mkdir(parents=True)
            (t / "tmp/sysinfo/board_name").write_text(board + "\n")
            (t / "etc").mkdir()
            uci_calls = t / "uci.log"
            script = (
                uci_txt
                .replace("/tmp/sysinfo", str(t / "tmp/sysinfo"))
                .replace("/etc/nftables-ax3000-lan-fast-chain.nft", str(t / "etc/nftables-ax3000-lan-fast-chain.nft"))
                .replace("/etc/nftables-ax3000-lan-fast.nft", str(t / "etc/nftables-ax3000-lan-fast.nft"))
            )
            harness = (
                f'uci() {{\n'
                f'  echo "$*" >> "{uci_calls}"\n'
                f'  if [ "$2" = "get" ] && [ "$3" = "system.@system[0].ax3000_lan_rtt_rev" ]; then echo 1; fi\n'
                f'}}\n'
            )
            res = subprocess.run(["sh"], input=harness + script, text=True, capture_output=True)
            assert res.returncode == 0 and res.stderr == "", (board, res.stderr)
            chain_f = t / "etc/nftables-ax3000-lan-fast-chain.nft"
            jump_f = t / "etc/nftables-ax3000-lan-fast.nft"
            assert chain_f.exists() == expect_files and jump_f.exists() == expect_files
            if expect_files:
                assert jump_f.read_text().strip().startswith('oifname "br-lan" meta priority none jump ax3000_lan_fast')
                assert len(jump_f.read_text().strip().splitlines()) == 1
                assert chain_f.read_text().count("meta priority set 0:6 return") == 6
                calls = uci_calls.read_text().splitlines()
                assert "-q set firewall.ax3000_lan_fast_chain.position=table-prepend" in calls, calls
                assert "-q set firewall.ax3000_lan_fast.position=chain-prepend" in calls, calls
                assert "-q set firewall.ax3000_lan_fast.chain=output" in calls, calls
    print("PASS ax3000 LAN RTT optimizations: fw4 patch 002, pfifo_fast + cubic br-lan init/hotplug, nft ax3000_lan_fast jump sub-chain & uci-defaults")


def test_nss_freq_on_demand_and_ecm_sync_period():
    # 1. qca-nss-drv 0226: default-off dev.nss.clock.stats_enable stops 1 kHz stats when clock locked.
    p226 = ROOT / "package/kernel/qca-nss-drv/patches/0226-nss_freq-make-fixed-clock-stats-on-demand.patch"
    assert p226.exists()
    nss_init_stub = (
        "\tnss_runtime_samples.message_rate_limit = 0;\n"
        "\tnss_runtime_samples.freq_scale_rate_limit_down = 0;\n"
        "}\n"
        "\n"
        "/*\n"
        " * nss_current_freq_handler()\n"
        " *\tHandle Userspace Frequency Change Requests\n"
        " */\n"
        "static int nss_current_freq_handler(compat_const struct ctl_table *ctl, int write, void __user *buffer, size_t *lenp, loff_t *ppos)\n"
        "{\n"
        "\tint ret, i;\n"
        "\n"
        "\tBUG_ON(!nss_wq);\n"
        "\n"
        "\tret = proc_dointvec(ctl, write, buffer, lenp, ppos);\n"
        "\n"
        "\tif (!*lenp || (*ppos && !write)) {\n"
        "\t\tprintk(\"Frequency Set to %d\\n\", nss_cmd_buf.current_freq);\n"
        "\t\t*lenp = 0;\n"
        "\t\treturn ret;\n"
        "\t}\n"
        "\n"
        "\ti = 0;\n"
        "\twhile (i < NSS_FREQ_MAX_SCALE) {\n"
        "\t\tif (nss_runtime_samples.freq_scale[i].frequency == nss_cmd_buf.current_freq) {\n"
        "\t\t\tbreak;\n"
        "\t\t}\n"
        "\t\ti++;\n"
        "\t}\n"
        "\tif (i == NSS_FREQ_MAX_SCALE) {\n"
        "\t\tprintk(\"Frequency not found. Please check Frequency Table\\n\");\n"
        "\t\tnss_cmd_buf.current_freq = nss_runtime_samples.freq_scale[nss_runtime_samples.freq_scale_index].frequency;\n"
        "\t\treturn ret;\n"
        "\t}\n"
        "\n"
        "\tnss_cmd_buf.auto_scale = 0;\n"
        "\tnss_runtime_samples.freq_scale_ready = 0;\n"
        "\tnss_runtime_samples.freq_scale_index = i;\n"
        "\tnss_runtime_samples.initialized = 1;\n"
        "\n"
        "\tnss_work = (nss_work_t *)kmalloc(sizeof(nss_work_t), GFP_ATOMIC);\n"
        "\tif (!nss_work) {\n"
        "\t\tnss_info(\"NSS Freq WQ kmalloc fail\");\n"
        "\t\treturn ret;\n"
        "\t}\n"
        "\tINIT_WORK((struct work_struct *)nss_work, nss_hal_wq_function);\n"
        "\tnss_work->frequency = nss_cmd_buf.current_freq;\n"
        "\tnss_work->stats_enable = 1;\n"
        "\n"
        "\t/*\n"
        "\t * Ensure we start with a fresh set of samples later\n"
        "\t */\n"
        "\tnss_reset_frequency_stats_samples();\n"
        "\n"
        "\tqueue_work(nss_wq, (struct work_struct *)nss_work);\n"
        "\n"
        "\treturn ret;\n"
        "}\n"
        "\n"
        "/*\n"
        " * nss_auto_scale_handler()\n"
        " *\tEnables or Disable Auto Scaling\n"
        " */\n"
        "static int nss_auto_scale_handler(compat_const struct ctl_table *ctl, int write, void __user *buffer, size_t *lenp, loff_t *ppos)\n"
        "{\n"
        "\tint ret;\n"
        "\n"
        "\tret = proc_dointvec(ctl, write, buffer, lenp, ppos);\n"
        "\n"
        "\tif (!*lenp || (*ppos && !write)) {\n"
        "\t\treturn ret;\n"
        "\t}\n"
        "\n"
        "\tif (nss_cmd_buf.auto_scale != 1) {\n"
        "\t\t/*\n"
        "\t\t * The instruction counts stay on, since the CPU load is computed\n"
        "\t\t * from them; initialized stops them from turning scaling back on.\n"
        "\t\t */\n"
        "\t\tnss_runtime_samples.initialized = 1;\n"
        "\t\treturn ret;\n"
        "\t}\n"
        "\n"
        "\tnss_runtime_samples.freq_scale_index = 1;\n"
        "\tnss_runtime_samples.sample_count = 0;\n"
        "\tnss_runtime_samples.initialized = 0;\n"
        "\tnss_cmd_buf.current_freq = nss_runtime_samples.freq_scale[nss_runtime_samples.freq_scale_index].frequency;\n"
        "\n"
        "\tnss_work = (nss_work_t *)kmalloc(sizeof(nss_work_t), GFP_ATOMIC);\n"
        "\tif (!nss_work) {\n"
        "\t\tnss_info(\"NSS Freq WQ kmalloc fail\");\n"
        "\t\treturn ret;\n"
        "\t}\n"
        "\tINIT_WORK((struct work_struct *)nss_work, nss_hal_wq_function);\n"
        "\tnss_work->frequency = nss_cmd_buf.current_freq;\n"
        "\tnss_work->stats_enable = 1;\n"
        "\tqueue_work(nss_wq, (struct work_struct *)nss_work);\n"
        "\n"
        "\tnss_cmd_buf.auto_scale = 0;\n"
        "\tnss_runtime_samples.freq_scale_ready = 1;\n"
        "\n"
        "\treturn ret;\n"
        "}\n"
        "\n"
        "/*\n"
        " * nss_get_freq_table_handler()\n"
        " *\tDisplay Support Freq and Ex how to Change.\n"
        " */\n"
    )
    table_stub = (
        "\t\t.maxlen\t\t\t= sizeof(int),\n"
        "\t\t.mode\t\t\t= 0644,\n"
        "\t\t.proc_handler\t= &nss_get_average_inst_handler,\n"
        "\t}\n"
        "};\n"
        "#endif\n"
    )
    with tempfile.TemporaryDirectory(prefix="nss-0226-test-") as tmp:
        tree = Path(tmp)
        pre_table = "\n" * 217 + nss_init_stub
        pad_lines = 593 - len(pre_table.splitlines())
        assert pad_lines > 0
        (tree / "nss_init.c").write_text(pre_table + "\n" * pad_lines + table_stub)
        res = subprocess.run(["patch", "-p1", "--fuzz=0", "-i", str(p226)], cwd=tree, text=True, capture_output=True)
        assert res.returncode == 0, (res.stdout, res.stderr)
        patched_all = (tree / "nss_init.c").read_text()
        assert '.procname\t\t= "stats_enable",' in patched_all
        # Extract the three handler functions for real C execution under ASan/UBSan.
        fn_start = patched_all.index("static int nss_freq_stats_enable;")
        fn_end = patched_all.index("/*\n * nss_get_freq_table_handler()")
        fns_c = patched_all[fn_start:fn_end]

        csrc = tree / "test.c"
        cexe = tree / "test"
        csrc.write_text(
            r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/types.h>
#define compat_const const
#define __user
#define GFP_ATOMIC 0
#define NSS_FREQ_MAX_SCALE 3
#define BUG_ON(x) assert(!(x))
#define printk(...) ((void)0)
#define nss_info(...) ((void)0)
struct work_struct { void (*fn)(struct work_struct *); };
typedef struct { struct work_struct w; uint32_t frequency; uint32_t stats_enable; } nss_work_t;
struct ctl_table { void *data; };
struct scale_info { uint32_t frequency; };
struct {
    struct scale_info freq_scale[NSS_FREQ_MAX_SCALE];
    uint32_t freq_scale_index, freq_scale_ready, initialized, sample_count;
} nss_runtime_samples = {
    .freq_scale = { {110000000}, {800000000}, {1000000000} },
    .freq_scale_index = 1,
};
struct { uint32_t current_freq; int32_t auto_scale; } nss_cmd_buf = { .current_freq = 800000000, .auto_scale = 1 };
static int fake_wq_obj;
static void *nss_wq = &fake_wq_obj;
static nss_work_t *nss_work;
static int reset_calls, queued_calls, fail_alloc;
static uint32_t last_freq, last_stats;
static void nss_hal_wq_function(struct work_struct *w) { (void)w; }
static void INIT_WORK(struct work_struct *w, void (*fn)(struct work_struct *)) { w->fn = fn; }
static void *kmalloc(size_t sz, int gfp) { (void)gfp; return fail_alloc ? NULL : calloc(1, sz); }
static void nss_reset_frequency_stats_samples(void) { reset_calls++; }
static void queue_work(void *wq, struct work_struct *w) {
    assert(wq == nss_wq);
    nss_work_t *nw = (nss_work_t *)w;
    queued_calls++;
    last_freq = nw->frequency;
    last_stats = nw->stats_enable;
    free(nw);
}
static int proc_dointvec(const struct ctl_table *ctl, int write, void *buf, size_t *lenp, loff_t *ppos) {
    if (write) { *(int *)ctl->data = *(int *)buf; *ppos += (loff_t)*lenp; }
    else { *(int *)buf = *(int *)ctl->data; *ppos += (loff_t)*lenp; }
    return 0;
}
'''
            + fns_c
            + r'''
int main(void) {
    struct ctl_table ctl_freq = { .data = &nss_cmd_buf.current_freq };
    struct ctl_table ctl_auto = { .data = &nss_cmd_buf.auto_scale };
    struct ctl_table ctl_stats = { .data = &nss_freq_stats_enable };
    size_t len; loff_t pos; int val;

    /* 1. Default stats_enable=0: locking 1 GHz via current_freq sends stats_enable=0. */
    val = 1000000000; len = sizeof(val); pos = 0;
    assert(nss_current_freq_handler(&ctl_freq, 1, &val, &len, &pos) == 0);
    assert(nss_cmd_buf.auto_scale == 0 && nss_runtime_samples.initialized == 1);
    assert(queued_calls == 1 && last_freq == 1000000000 && last_stats == 0 && reset_calls == 1);

    /* 2. Turning stats_enable=1 on demand sends stats_enable=1 while keeping auto_scale=0. */
    val = 5; len = sizeof(val); pos = 0;
    assert(nss_stats_enable_handler(&ctl_stats, 1, &val, &len, &pos) == 0);
    assert(nss_freq_stats_enable == 1 && nss_cmd_buf.auto_scale == 0);
    assert(queued_calls == 2 && last_freq == 1000000000 && last_stats == 1);

    /* 3. Turning stats_enable=0 stops 1 kHz stats again. */
    val = 0; len = sizeof(val); pos = 0;
    assert(nss_stats_enable_handler(&ctl_stats, 1, &val, &len, &pos) == 0);
    assert(nss_freq_stats_enable == 0 && queued_calls == 3 && last_stats == 0);

    /* 4. Allocation failure rolls back nss_freq_stats_enable cleanly. */
    fail_alloc = 1; val = 1; len = sizeof(val); pos = 0;
    assert(nss_stats_enable_handler(&ctl_stats, 1, &val, &len, &pos) == -ENOMEM);
    assert(nss_freq_stats_enable == 0 && queued_calls == 3);
    fail_alloc = 0;

    /* 5. Re-enabling auto_scale=1 sends stats_enable=1; stats_enable write while auto_scale==1 is a no-op on FW. */
    val = 1; len = sizeof(val); pos = 0;
    assert(nss_auto_scale_handler(&ctl_auto, 1, &val, &len, &pos) == 0);
    assert(queued_calls == 4 && last_stats == 1 && nss_runtime_samples.initialized == 0);
    nss_cmd_buf.auto_scale = 1;
    val = 0; len = sizeof(val); pos = 0;
    assert(nss_stats_enable_handler(&ctl_stats, 1, &val, &len, &pos) == 0);
    assert(queued_calls == 4);

    /* 6. Disabling auto_scale=0 sends stats_enable=0 and marks initialized=1. */
    val = 0; len = sizeof(val); pos = 0;
    assert(nss_auto_scale_handler(&ctl_auto, 1, &val, &len, &pos) == 0);
    assert(queued_calls == 5 && last_stats == 0 && nss_runtime_samples.initialized == 1 && reset_calls == 2);
    return 0;
}
'''
        )
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)

    # 2. qca-nss-ecm 0083: relax STATS_SYNC_PERIOD to 3000 ms with 30000 ms idle backoff + immediate wakeup on 0->1.
    p83 = ROOT / "package/kernel/qca-nss-ecm/patches/0083-ecm-relax-nss-stats-sync-period.patch"
    p04 = ROOT / "package/kernel/qca-nss-ecm/patches/0004-qca-nss-ecm-resolve-the-cpu-high-load-regarding-ecm.patch"
    assert p83.exists() and p04.exists()
    assert "msleep_interruptible(" in p04.read_text()
    p83_txt = p83.read_text()
    for token in (
        "ECM_NSS_IPV4_STATS_SYNC_PERIOD msecs_to_jiffies(3000)",
        "ECM_NSS_IPV4_STATS_SYNC_IDLE_PERIOD msecs_to_jiffies(30000)",
        "ECM_NSS_IPV6_STATS_SYNC_PERIOD msecs_to_jiffies(3000)",
        "ECM_NSS_IPV6_STATS_SYNC_IDLE_PERIOD msecs_to_jiffies(30000)",
        "ecm_nss_ipv4_stats_sync_idle",
        "ecm_nss_ipv6_stats_sync_idle",
        "mod_delayed_work(ecm_nss_ipv4_workqueue, &ecm_nss_ipv4_work,",
        "mod_delayed_work(ecm_nss_ipv6_workqueue, &ecm_nss_ipv6_work,",
    ):
        assert token in p83_txt, token
    print("PASS qca-nss-drv 0226 (on-demand stats_enable under ASan/UBSan) & qca-nss-ecm 0083 (3000ms sync + 30s idle backoff + 0004 preserved)")


def test_phase2_optimizations():
    # 1. qca_dwmac_nss.c: ASan/UBSan test of ALL success & error paths of dwmac_nss_port_start()
    #    and dwmac_nss_port_unwind() proving TX queues are strictly quiesced across notify_open==0
    #    and NEVER left stopped on any recoverable path.
    dwmac_src = (ROOT / "package/kernel/qca-dwmac-nss/src/qca_dwmac_nss.c").read_text()

    def extract_fn(src: str, sig: str) -> str:
        idx = src.index(sig)
        d, pos = 0, src.index("{", idx)
        while True:
            d += (src[pos] == "{") - (src[pos] == "}")
            pos += 1
            if d == 0:
                return src[idx:pos]

    start_fn = extract_fn(dwmac_src, "static int dwmac_nss_port_start(")
    unwind_fn = extract_fn(dwmac_src, "static void dwmac_nss_port_unwind(")
    assert "netif_tx_disable(netdev);" in start_fn
    assert "netif_tx_wake_all_queues(netdev);" in start_fn
    assert "netif_tx_disable(port->netdev);" in unwind_fn
    assert unwind_fn.index("netif_tx_disable(port->netdev);") < unwind_fn.index("port->dp_ops->close(")

    with tempfile.TemporaryDirectory(prefix="dwmac-txq-test-") as tmp:
        csrc = Path(tmp) / "test.c"
        cexe = Path(tmp) / "test"
        csrc.write_text(r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#define ASSERT_RTNL() ((void)0)
#define SYSTEM_RUNNING 1
#define SYSTEM_HALT 2
#define NETIF_F_CSUM_MASK 0x0fULL
#define NETIF_F_ALL_TSO 0xf0ULL
#define DWMAC_NSS_DP_INIT_HEADROOM 32
typedef uint64_t netdev_features_t;
typedef uint32_t u32;
typedef uint8_t u8;
static int system_state = SYSTEM_RUNNING;
static bool fw_csum = false;
struct mutex { int locked; };
static void mutex_lock(struct mutex *m) { assert(!m->locked); m->locked = 1; }
static void mutex_unlock(struct mutex *m) { assert(m->locked); m->locked = 0; }
enum dwmac_nss_port_state {
    DWMAC_NSS_PORT_IDLE = 0,
    DWMAC_NSS_PORT_ARMED,
    DWMAC_NSS_PORT_OVERRIDDEN,
    DWMAC_NSS_PORT_STARTED,
};
struct net_device {
    int mtu;
    netdev_features_t features, hw_features, vlan_features, wanted_features;
    int needed_headroom;
    bool tx_stopped;
    bool carrier;
    int dev_refs;
};
struct nss_dp_data_plane_ctx { bool notify_open; };
struct dwmac_nss_port;
struct nss_dp_data_plane_ops {
    int (*close)(struct nss_dp_data_plane_ctx *);
    void (*set_features)(struct nss_dp_data_plane_ctx *);
};
struct dwmac_nss_port {
    int if_num;
    struct net_device *netdev;
    enum dwmac_nss_port_state state;
    bool closing, start_pending, headroom_added, features_trimmed, features_raised, fw_resume_valid;
    netdev_features_t saved_wanted_features, saved_features, saved_hw_features, saved_vlan_features;
    struct nss_dp_data_plane_ops *dp_ops;
    struct nss_dp_data_plane_ctx *dpc;
    u8 fw_link_up, fw_link_failed;
    struct mutex link_lock;
};
static int dwmac_nss_dp_owner;
static int fail_step = 0, step_idx = 0;
static int host_restore_calls = 0, release_calls = 0, close_calls = 0;
#define netdev_warn(...) ((void)0)
#define netdev_info(...) ((void)0)
static bool netif_carrier_ok(struct net_device *d) { return d->carrier; }
static void netif_tx_disable(struct net_device *d) { d->tx_stopped = true; }
static void netif_tx_wake_all_queues(struct net_device *d) { d->tx_stopped = false; }
static void netdev_update_features(struct net_device *d) { (void)d; }
static void dev_put(struct net_device *d) { assert(d->dev_refs > 0); d->dev_refs--; }
static int qca_dwmac_dp_claim(struct net_device *d, const void *o, void *ctx) {
    (void)o; (void)ctx;
    if (++step_idx == fail_step) return -EBUSY;
    /* Mimic real stmmac qca_dwmac_dp_claim(): returns with TX queues woken! */
    d->tx_stopped = false;
    return 0;
}
static int qca_dwmac_dp_release(struct net_device *d) {
    release_calls++;
    d->tx_stopped = true;
    return 0;
}
static void dwmac_nss_host_restore(struct net_device *d) {
    host_restore_calls++;
    /* Mimic qca_dwmac_dp_reopen() -> __stmmac_open() waking host TX queues. */
    d->tx_stopped = false;
}
static int dwmac_nss_rings_prepare(struct dwmac_nss_port *p) {
    assert(p->netdev->tx_stopped);
    if (++step_idx == fail_step) return -EIO;
    return 0;
}
static int dwmac_nss_msg_mac_addr(void *a) { struct dwmac_nss_port *p = a; assert(p->netdev->tx_stopped); return 0; }
static int dwmac_nss_msg_mtu(void *a) { struct dwmac_nss_port *p = a; assert(p->netdev->tx_stopped); return 0; }
static int dwmac_nss_msg_open(void *a) { struct dwmac_nss_port *p = a; assert(p->netdev->tx_stopped); p->dpc->notify_open = true; return 0; }
static int dwmac_nss_msg_retry(int (*fn)(void *), void *arg) {
    if (++step_idx == fail_step) return -EIO;
    return fn(arg);
}
static void dwmac_nss_rings_start(struct dwmac_nss_port *p) { assert(p->netdev->tx_stopped); }
static void dwmac_nss_rings_save(struct dwmac_nss_port *p) { assert(p->netdev->tx_stopped); p->fw_resume_valid = true; }
static int __dwmac_nss_fw_link_state(struct dwmac_nss_port *p, bool up) {
    assert(p->link_lock.locked && p->netdev->tx_stopped);
    p->fw_link_up = up;
    return 0;
}
static int dwmac_nss_fw_link_state(struct dwmac_nss_port *p, bool up) {
    mutex_lock(&p->link_lock);
    int r = __dwmac_nss_fw_link_state(p, up);
    mutex_unlock(&p->link_lock);
    return r;
}
static int fake_close(struct nss_dp_data_plane_ctx *dpc) {
    close_calls++;
    dpc->notify_open = false;
    return 0;
}
''' + start_fn + "\n" + unwind_fn + r'''
int main(void) {
    struct nss_dp_data_plane_ops ops = { .close = fake_close };
    /* 1. Happy start + unwind (restart_host=true) */
    struct net_device dev = { .mtu = 1500, .wanted_features = 0xff, .carrier = true, .dev_refs = 1 };
    struct nss_dp_data_plane_ctx dpc = { .notify_open = false };
    struct dwmac_nss_port port = { .if_num = 1, .netdev = &dev, .state = DWMAC_NSS_PORT_OVERRIDDEN, .dp_ops = &ops, .dpc = &dpc };
    fail_step = 0; step_idx = 0;
    assert(dwmac_nss_port_start(&port) == 0);
    assert(port.state == DWMAC_NSS_PORT_STARTED && dpc.notify_open && !dev.tx_stopped);

    host_restore_calls = release_calls = close_calls = 0;
    dwmac_nss_port_unwind(&port, DWMAC_NSS_PORT_OVERRIDDEN, true, true);
    assert(port.state == DWMAC_NSS_PORT_OVERRIDDEN && !dpc.notify_open && close_calls == 1 && release_calls == 1 && host_restore_calls == 1 && !dev.tx_stopped);

    /* 2. All 5 failure steps during start must NEVER leave TX wedged when running & !closing */
    for (int f = 1; f <= 5; f++) {
        dev = (struct net_device){ .mtu = 1500, .wanted_features = 0xff, .carrier = true, .dev_refs = 1 };
        dpc = (struct nss_dp_data_plane_ctx){ .notify_open = false };
        port = (struct dwmac_nss_port){ .if_num = 1, .netdev = &dev, .state = DWMAC_NSS_PORT_OVERRIDDEN, .dp_ops = &ops, .dpc = &dpc };
        fail_step = f; step_idx = 0; host_restore_calls = release_calls = 0;
        assert(dwmac_nss_port_start(&port) < 0);
        assert(!dev.tx_stopped);
        assert(release_calls == (f == 1 ? 0 : 1));
        assert(host_restore_calls == (f == 1 ? 0 : 1));
    }

    /* 3. Failure while closing skips host_restore and leaves TX stopped */
    dev = (struct net_device){ .mtu = 1500, .carrier = true, .dev_refs = 1 };
    port = (struct dwmac_nss_port){ .if_num = 1, .netdev = &dev, .state = DWMAC_NSS_PORT_OVERRIDDEN, .closing = true, .dp_ops = &ops, .dpc = &dpc };
    fail_step = 5; step_idx = 0; host_restore_calls = 0;
    assert(dwmac_nss_port_start(&port) == -EIO);
    assert(dev.tx_stopped && host_restore_calls == 0);

    /* 4. Unwind with restart_host=false (GOING_DOWN/PRECHANGEMTU) stops TX before close and keeps it stopped */
    dev = (struct net_device){ .mtu = 1500, .carrier = true, .dev_refs = 1 };
    dpc = (struct nss_dp_data_plane_ctx){ .notify_open = true };
    port = (struct dwmac_nss_port){ .if_num = 1, .netdev = &dev, .state = DWMAC_NSS_PORT_STARTED, .dp_ops = &ops, .dpc = &dpc };
    host_restore_calls = 0;
    dwmac_nss_port_unwind(&port, DWMAC_NSS_PORT_OVERRIDDEN, true, false);
    assert(dev.tx_stopped && !dpc.notify_open && host_restore_calls == 0);
    return 0;
}
''')
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)

    # 2. ath11k 999-9989: verify patch contents + ASan/UBSan IRQ mask/timer/NAPI/SSR balance state machine.
    p9989 = ROOT / "package/kernel/mac80211/patches/nss-extra/ath11k/999-9989-ath11k-ahb-batch-mon-status-and-trim-ppdu-stats.patch"
    assert p9989.exists()
    p9989_txt = p9989.read_text()
    for token in (
        "module_param_named(ahb_ppdu_end_irq,",
        "module_param_named(ppdu_stats_minimal,",
        "EXPORT_SYMBOL(ath11k_ahb_ppdu_end_irq);",
        "ATH11K_AHB_MON_REAP_INTERVAL_MS 500",
        "!ab->hw_params.hybrid_bus_type",
        "HTT_PPDU_STATS_TAG_MINIMAL",
        "ath11k_dp_service_ahb_mon_napi",
        "timer_delete_sync(&ab->mon_reap_timer);",
        "if (!nss_offload || ath11k_ahb_ppdu_end_irq)",
    ):
        assert token in p9989_txt, token
    with tempfile.TemporaryDirectory(prefix="ath11k-9989-test-") as tmp:
        csrc = Path(tmp) / "test.c"
        cexe = Path(tmp) / "test"
        csrc.write_text(r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define ATH11K_BUS_AHB 1
#define ATH11K_BUS_PCI 2
#define ATH11K_EXT_IRQ_GRP_NUM_MAX 2
static bool ath11k_ahb_ppdu_end_irq = false;
struct ath11k_base {
    struct { bool enabled; } nss;
    struct { int bus; } hif;
    struct { bool hybrid_bus_type; } hw_params;
};
static bool ath11k_ahb_mon_batch_enabled(const struct ath11k_base *ab) {
    return ab->nss.enabled && ab->hif.bus == ATH11K_BUS_AHB &&
           !ab->hw_params.hybrid_bus_type && !ath11k_ahb_ppdu_end_irq;
}
struct grp { bool napi_enabled, irq_disabled, scheduled, missed; int irq_depth; };
static void grp_disable_irq(struct grp *g) { g->irq_depth++; }
static void grp_enable_irq(struct grp *g) { assert(g->irq_depth > 0); g->irq_depth--; }
static void ext_enable(struct grp *g) {
    if (!g->napi_enabled) {
        g->napi_enabled = true;
        if (g->irq_disabled) { g->irq_disabled = false; grp_enable_irq(g); }
    }
}
static void ext_disable(struct grp *g) {
    if (!g->napi_enabled) return;
    g->napi_enabled = false;
    if (!g->irq_disabled) { g->irq_disabled = true; grp_disable_irq(g); }
}
static void hard_irq(struct grp *g) {
    assert(g->irq_depth == 0);
    if (!g->irq_disabled) { g->irq_disabled = true; grp_disable_irq(g); }
    if (g->scheduled) g->missed = true; else g->scheduled = true;
}
static void timer_kick(struct grp *g) {
    if (!g->napi_enabled) return;
    if (g->scheduled) g->missed = true; else g->scheduled = true;
}
static void napi_poll_complete(struct grp *g) {
    assert(g->scheduled);
    if (g->missed) { g->missed = false; return; }
    g->scheduled = false;
    if (g->napi_enabled && g->irq_disabled) { g->irq_disabled = false; grp_enable_irq(g); }
}
int main(void) {
    /* 1. Target check: pure AHB 2.4G enabled; QCN6122 hybrid 5G disabled; rollback param disables. */
    struct ath11k_base ab_2g = { .nss = {true}, .hif = {ATH11K_BUS_AHB}, .hw_params = {false} };
    struct ath11k_base ab_5g = { .nss = {true}, .hif = {ATH11K_BUS_AHB}, .hw_params = {true} };
    assert(ath11k_ahb_mon_batch_enabled(&ab_2g));
    assert(!ath11k_ahb_mon_batch_enabled(&ab_5g));
    ath11k_ahb_ppdu_end_irq = true;
    assert(!ath11k_ahb_mon_batch_enabled(&ab_2g));
    ath11k_ahb_ppdu_end_irq = false;

    /* 2. IRQ balance across timer-only, IRQ-only, IRQ-during-timer-NAPI, and SSR disable/re-enable. */
    struct grp g = { .irq_disabled = true, .irq_depth = 1 };
    ext_enable(&g);
    assert(g.irq_depth == 0 && !g.irq_disabled);
    ext_enable(&g); /* idempotent */
    assert(g.irq_depth == 0);

    /* Timer-only NAPI poll: never touches IRQ depth */
    timer_kick(&g);
    napi_poll_complete(&g);
    assert(g.irq_depth == 0 && !g.irq_disabled);

    /* IRQ-only NAPI poll: depth 0 -> 1 -> 0 */
    hard_irq(&g);
    assert(g.irq_depth == 1 && g.irq_disabled);
    napi_poll_complete(&g);
    assert(g.irq_depth == 0 && !g.irq_disabled);

    /* Timer schedules NAPI, hard IRQ fires mid-poll -> stays masked across missed re-poll, unmasks once */
    timer_kick(&g);
    hard_irq(&g);
    assert(g.irq_depth == 1 && g.missed);
    napi_poll_complete(&g);
    assert(g.irq_depth == 1 && g.scheduled);
    napi_poll_complete(&g);
    assert(g.irq_depth == 0 && !g.scheduled && !g.irq_disabled);

    /* SSR disable while NAPI is active with IRQ masked -> NAPI completion must NOT unmask */
    hard_irq(&g);
    assert(g.irq_depth == 1);
    ext_disable(&g);
    assert(g.irq_depth == 1 && !g.napi_enabled);
    napi_poll_complete(&g);
    assert(g.irq_depth == 1 && g.irq_disabled);
    ext_enable(&g);
    assert(g.irq_depth == 0 && !g.irq_disabled && g.napi_enabled);
    return 0;
}
''')
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)

    # 3. qca-nss-clients 0067: 3000ms period + msleep_interruptible + conditional re-queue.
    p67 = ROOT / "package/kernel/qca-nss-clients/patches/0067-nss-qdisc-relax-stats-sync-and-use-interruptible-sleep.patch"
    assert p67.exists()
    p67_txt = p67.read_text()
    assert "NSS_QDISC_STATS_SYNC_MANY_PERIOD msecs_to_jiffies(3000)" in p67_txt
    assert "msleep_interruptible(NSS_QDISC_STATS_SYNC_MANY_UDELAY / 1000);" in p67_txt
    assert "more_work = !list_empty(&nss_qdisc_stats_list);" in p67_txt

    # 4. packet_steering disabled in uci-defaults; no raw_notrack or ZRAM_MULTI_COMP added.
    net_tune = (ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-net-tune").read_text()
    assert "/etc/init.d/packet_steering disable" in net_tune
    lan_rtt = (ROOT / "target/linux/qualcommax/ipq50xx/base-files/etc/uci-defaults/99-redmi-ax3000-lan-rtt").read_text()
    assert "ax3000_raw_notrack" not in lan_rtt

    # 5. Dual ucode watchers: persistent ubus, 250ms debounce rtnl listeners, 30000ms fallback.
    nb_uc = (ROOT / "package/network/services/nss-wifi/files/nss-relay-neighbor-watch.uc").read_text()
    sqm_uc = (ROOT / "package/network/services/sqm-scripts-nss/files/nss-sqm-watch.uc").read_text()
    for token in ("RTNLGRP_LINK", "RTNLGRP_IPV4_IFADDR", "RTNLGRP_IPV4_ROUTE", "timer.set(250)", "30000", "disconnect()"):
        assert token in nb_uc, token
    for token in ("rtnl.listener(", "RTNLGRP_LINK", "timer.set(250)", "30000", "disconnect()"):
        assert token in sqm_uc, token

    # 6. Automated flash & live verification scripts syntax & safety invariants.
    flash_sh = ROOT / "scripts/flash-ax3000.sh"
    verify_sh = ROOT / "scripts/verify-ax3000-live.sh"
    assert flash_sh.exists() and verify_sh.exists()
    subprocess.run(["bash", "-n", str(flash_sh), str(verify_sh)], check=True)
    flash_txt = flash_sh.read_text()
    assert "tar -xf - -C /" in flash_txt and "tar -xm" not in flash_txt and "tar -m" not in flash_txt
    assert "opt-c123.tar" in flash_txt and "--check" in flash_txt
    verify_txt = verify_sh.read_text()
    assert "raw_notrack" not in verify_txt and "ZRAM_MULTI_COMP" not in verify_txt
    print("PASS Phase 2 optimizations: qca_dwmac_nss TX queue pairing (ASan/UBSan), ath11k 999-9989 IRQ/NAPI/SSR balance (ASan/UBSan), nss_qdisc 0067, ucode watchers, flash/verify scripts")


def test_phase3_optimizations():
    # 1. qca-nss-drv 0227: per-CPU status_sync_by_if table + overflow + merge/sort under ASan/UBSan.
    p227 = ROOT / "package/kernel/qca-nss-drv/patches/0227-nss_core-account-status-sync-by-interface.patch"
    assert p227.exists()
    p227_txt = p227.read_text()
    for tok in (
        "nss_drv_stats_record_status_sync_skb(nbuf);",
        'nss_stats_create_dentry("status_sync_by_if", &nss_drv_status_sync_stats_ops);',
        "DEFINE_PER_CPU(struct nss_drv_status_sync_cpu, nss_drv_status_sync_stats);",
        "smp_wmb();",
        "smp_rmb();",
    ):
        assert tok in p227_txt, tok

    with tempfile.TemporaryDirectory(prefix="nss-0227-test-") as tmp:
        csrc = Path(tmp) / "test_0227.c"
        cexe = Path(tmp) / "test_0227"
        csrc.write_text(r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NSS_DRV_STATUS_SYNC_SLOTS 128
struct slot { uint32_t key, reserved; uint64_t pkts, bytes; };
struct cpu_st { struct slot slots[NSS_DRV_STATUS_SYNC_SLOTS]; uint64_t ovf_pkts, ovf_bytes; };
static struct cpu_st cpus[2];

static void record(int cpu, uint16_t nss_if, uint32_t msg_type, uint32_t len) {
    struct cpu_st *st = &cpus[cpu];
    uint32_t key = (((uint32_t)nss_if + 1U) << 16) | (msg_type & 0xffffU);
    uint32_t start = ((uint32_t)nss_if * 31U + msg_type) & (NSS_DRV_STATUS_SYNC_SLOTS - 1U);
    for (uint32_t i = 0; i < NSS_DRV_STATUS_SYNC_SLOTS; i++) {
        struct slot *s = &st->slots[(start + i) & (NSS_DRV_STATUS_SYNC_SLOTS - 1U)];
        if (s->key == key) { s->pkts++; s->bytes += len; return; }
        if (s->key == 0) { s->pkts = 1; s->bytes = len; s->key = key; return; }
    }
    st->ovf_pkts++; st->ovf_bytes += len;
}

int main(void) {
    memset(cpus, 0, sizeof(cpus));
    for (int i = 0; i < 100; i++) record(0, 12, 5, 720);
    for (int i = 0; i < 50; i++) record(1, 12, 5, 740);
    for (int i = 0; i < 30; i++) record(0, 0, 0, 128);
    /* Fill remaining slots on CPU0 + force overflow */
    for (uint32_t t = 1; t <= 134; t++) record(0, 200, t, 64);

    struct slot merged[NSS_DRV_STATUS_SYNC_SLOTS] = {0};
    uint32_t count = 0;
    uint64_t ovf_p = 0, ovf_b = 0;
    for (int c = 0; c < 2; c++) {
        ovf_p += cpus[c].ovf_pkts;
        ovf_b += cpus[c].ovf_bytes;
        for (uint32_t i = 0; i < NSS_DRV_STATUS_SYNC_SLOTS; i++) {
            uint32_t key = cpus[c].slots[i].key;
            if (!key) continue;
            uint32_t j;
            for (j = 0; j < count; j++) {
                if (merged[j].key == key) {
                    merged[j].pkts += cpus[c].slots[i].pkts;
                    merged[j].bytes += cpus[c].slots[i].bytes;
                    break;
                }
            }
            if (j == count) {
                if (count < NSS_DRV_STATUS_SYNC_SLOTS) merged[count++] = cpus[c].slots[i];
                else { ovf_p += cpus[c].slots[i].pkts; ovf_b += cpus[c].slots[i].bytes; }
            }
        }
    }
    for (uint32_t i = 1; i < count; i++) {
        struct slot cur = merged[i];
        uint32_t j = i;
        while (j > 0 && merged[j - 1].pkts < cur.pkts) { merged[j] = merged[j - 1]; j--; }
        merged[j] = cur;
    }
    assert(count == 128);
    assert(((merged[0].key >> 16) - 1U) == 12 && (merged[0].key & 0xffffU) == 5);
    assert(merged[0].pkts == 150 && merged[0].bytes == 100 * 720 + 50 * 740);
    assert(((merged[1].key >> 16) - 1U) == 0 && (merged[1].key & 0xffffU) == 0 && merged[1].pkts == 30);
    assert(ovf_p == 8 && ovf_b == 8 * 64);
    return 0;
}
''')
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)

    # 2. qca-nss-ecm 0084: runtime-tunable stats_sync_period_ms (1000..15000, default 8000) & non-blocking wait.
    p84 = ROOT / "package/kernel/qca-nss-ecm/patches/0084-ecm-tunable-nss-stats-sync-period.patch"
    assert p84.exists()
    p84_txt = p84.read_text()
    for tok in (
        "ECM_NSS_STATS_SYNC_PERIOD_MIN_MS 1000U",
        "ECM_NSS_STATS_SYNC_PERIOD_MAX_MS 15000U",
        "ECM_NSS_STATS_SYNC_PERIOD_DEFAULT_MS 8000U",
        "module_param_cb(stats_sync_period_ms,",
        "ECM_NSS_IPV4_STATS_SYNC_PERIOD ecm_nss_stats_sync_period_jiffies()",
        "ECM_NSS_IPV6_STATS_SYNC_PERIOD ecm_nss_stats_sync_period_jiffies()",
        "queue_delayed_work(ecm_nss_ipv4_workqueue, &ecm_nss_ipv4_work,",
        "queue_delayed_work(ecm_nss_ipv6_workqueue, &ecm_nss_ipv6_work,",
    ):
        assert tok in p84_txt, tok

    # 3. udhcpc-arp-guard.c: ASan/UBSan tests for RFC 5227 probe, conflict detection, DUID cid parse, RFC 2131 DHCPDECLINE.
    guard_c = ROOT / "package/network/services/nss-wifi/files/udhcpc-arp-guard.c"
    guard_sh = ROOT / "package/network/services/nss-wifi/files/10-udhcpc-arp-guard"
    assert guard_c.exists() and guard_sh.exists()
    subprocess.run(["sh", "-n", str(guard_sh)], check=True)
    with tempfile.TemporaryDirectory(prefix="arp-guard-test-") as tmp:
        csrc = Path(tmp) / "test_guard.c"
        cexe = Path(tmp) / "test_guard"
        csrc.write_text(
            f'#define UDHCPC_ARP_GUARD_TEST\n#include "{guard_c}"\n'
            + r'''
#include <assert.h>
int main(void) {
    const uint8_t own_mac[6] = { 0x44, 0xdf, 0x65, 0xb0, 0x63, 0x22 };
    const uint8_t peer_mac[6] = { 0xf2, 0x2a, 0x7d, 0xac, 0x03, 0xe1 };
    const uint8_t zero_mac[6] = { 0 };
    uint32_t target_ip = inet_addr("192.168.15.15");
    uint32_t other_ip = inet_addr("192.168.15.23");
    uint32_t server_ip = inet_addr("192.168.15.1");

    /* 1. RFC 5227 ARP Probe frame layout */
    uint8_t probe[ARP_FRAME_LEN];
    assert(build_arp_probe_frame(probe, sizeof(probe), own_mac, target_ip) == ARP_FRAME_LEN);
    assert(read_be16(probe + 12) == ETH_P_ARP && read_be16(probe + 20) == ARP_OP_REQUEST);
    assert(memcmp(probe + 22, own_mac, 6) == 0);
    assert(probe[28] == 0 && probe[29] == 0 && probe[30] == 0 && probe[31] == 0);
    assert(memcmp(probe + 32, zero_mac, 6) == 0);
    assert(memcmp(probe + 38, &target_ip, 4) == 0);

    /* 2. Conflict detection rules */
    uint8_t cmac[6] = { 0 };
    assert(!arp_frame_is_conflict(probe, sizeof(probe), own_mac, target_ip, cmac)); /* own MAC ignored */

    uint8_t reply[ARP_FRAME_LEN];
    memcpy(reply, probe, sizeof(reply));
    write_be16(reply + 20, ARP_OP_REPLY);
    memcpy(reply + 22, peer_mac, 6);
    memcpy(reply + 28, &target_ip, 4);
    assert(arp_frame_is_conflict(reply, sizeof(reply), own_mac, target_ip, cmac));
    assert(memcmp(cmac, peer_mac, 6) == 0);

    /* Unrelated IP reply must NOT trigger conflict */
    memcpy(reply + 28, &other_ip, 4);
    assert(!arp_frame_is_conflict(reply, sizeof(reply), own_mac, target_ip, cmac));

    /* Zero sender MAC ignored */
    memcpy(reply + 22, zero_mac, 6);
    memcpy(reply + 28, &target_ip, 4);
    assert(!arp_frame_is_conflict(reply, sizeof(reply), own_mac, target_ip, cmac));

    /* Simultaneous RFC 5227 probe from another host (op=1, spa=0, tpa=target) */
    uint8_t peer_probe[ARP_FRAME_LEN];
    assert(build_arp_probe_frame(peer_probe, sizeof(peer_probe), peer_mac, target_ip) == ARP_FRAME_LEN);
    memset(cmac, 0, sizeof(cmac));
    assert(arp_frame_is_conflict(peer_probe, sizeof(peer_probe), own_mac, target_ip, cmac));
    assert(memcmp(cmac, peer_mac, 6) == 0);

    /* 3. Parse netifd RFC 4361 DUID Client-ID from /proc/<pid>/cmdline */
    const char cmdline[] =
        "udhcpc\0-p\0/var/run/udhcpc-phy1-sta0.pid\0-i\0phy1-sta0\0"
        "-x\0" "0x3d:ff0d587fea000416dca55606e949d583ecf2590791744b\0-R\0";
    uint8_t cid[DHCP_MAX_CID_LEN];
    int cid_len = parse_client_id_from_cmdline(cmdline, sizeof(cmdline) - 1, cid, sizeof(cid));
    assert(cid_len == 23 && cid[0] == 0xff && cid[1] == 0x0d && cid[22] == 0x4b);

    const char cmdline_no_cid[] = "udhcpc\0-i\0phy1-sta0\0";
    assert(parse_client_id_from_cmdline(cmdline_no_cid, sizeof(cmdline_no_cid) - 1, cid, sizeof(cid)) == 0);

    /* 4. RFC 2131 DHCPDECLINE frame with DUID + fallback MAC client-id */
    uint8_t decl[512];
    size_t dlen = build_dhcp_decline_frame(decl, sizeof(decl), own_mac, target_ip, server_ip, cid, (size_t)cid_len, 0x12345678U);
    assert(dlen >= 14 + 20 + 8 + DHCP_MIN_PAYLOAD);
    assert(read_be16(decl + 12) == ETH_P_IP);
    assert(ipv4_checksum(decl + 14, 20) == 0);
    assert(read_be16(decl + 34) == 68 && read_be16(decl + 36) == 67);
    const uint8_t *opts = decl + 14 + 20 + 8 + 240;
    assert(opts[0] == 53 && opts[1] == 1 && opts[2] == 4);
    assert(opts[3] == 50 && opts[4] == 4 && memcmp(opts + 5, &target_ip, 4) == 0);
    assert(opts[9] == 54 && opts[10] == 4 && memcmp(opts + 11, &server_ip, 4) == 0);
    assert(opts[15] == 61 && opts[16] == 23 && memcmp(opts + 17, cid, 23) == 0);
    assert(opts[40] == 255);

    size_t dlen_fb = build_dhcp_decline_frame(decl, sizeof(decl), own_mac, target_ip, server_ip, NULL, 0, 0x87654321U);
    assert(dlen_fb >= 14 + 20 + 8 + DHCP_MIN_PAYLOAD);
    assert(opts[15] == 61 && opts[16] == 7 && opts[17] == 1 && memcmp(opts + 18, own_mac, 6) == 0);
    return 0;
}
'''
        )
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", str(csrc), "-o", str(cexe)], check=True)
        subprocess.run([str(cexe)], check=True)

        # 4. Test 10-udhcpc-arp-guard hook retry limit (max 3/120s), clean reset, and UCI toggle.
        base = Path(tmp) / "hook"
        var_run = base / "var/run"
        proc_dir = base / "proc"
        bin_dir = base / "bin"
        var_run.mkdir(parents=True)
        (proc_dir / "4242").mkdir(parents=True)
        bin_dir.mkdir(parents=True)
        (proc_dir / "uptime").write_text("1000.50 2000.00\n")
        (proc_dir / "4242/comm").write_text("udhcpc\n")
        (var_run / "udhcpc-phy1-sta0.pid").write_text("4242\n")
        log_file = base / "calls.log"
        stub_guard = bin_dir / "udhcpc-arp-guard"
        stub_guard.write_text(
            f"#!/bin/sh\n"
            f"echo \"$*\" >> '{log_file}'\n"
            f"if [ \"$1\" = probe ]; then\n"
            f"  if [ \"${{STUB_CONFLICT:-0}}\" = 1 ]; then echo f2:2a:7d:ac:03:e1; exit 10; fi\n"
            f"  exit 0\n"
            f"fi\n"
            f"exit 0\n"
        )
        stub_guard.chmod(0o755)

        raw_hook = guard_sh.read_text()
        hook_test = raw_hook.replace("/usr/sbin/udhcpc-arp-guard", str(stub_guard))
        hook_test = hook_test.replace("/var/run/", str(var_run) + "/")
        hook_test = hook_test.replace("/proc/", str(proc_dir) + "/")
        hook_test = hook_test.replace("sleep 1; kill -USR1", "echo KILL_USR1 >> '" + str(log_file) + "' ; :")

        def run_hook(action, conflict=0, enabled="1"):
            script = (
                f"uci() {{ echo '{enabled}'; }}\n"
                f"logger() {{ echo \"LOG: $*\" >> '{log_file}'; }}\n"
                f"interface=phy1-sta0 ip=192.168.15.15 serverid=192.168.15.1\n"
                f"run_one() {{\n{hook_test}\n}}\n"
                f"run_one '{action}'\n"
                f"wait\n"
            )
            env = dict(os.environ, STUB_CONFLICT=str(conflict))
            res = subprocess.run(["sh"], input=script, text=True, env=env, capture_output=True)
            assert res.returncode == 0, res.stderr

        # Disabled via UCI -> zero calls
        run_hook("bound", conflict=1, enabled="0")
        assert not log_file.exists()

        # Non-bound/renew -> zero calls
        run_hook("deconfig", conflict=1, enabled="1")
        assert not log_file.exists()

        # 3 conflicts trigger 3 declines + 3 SIGUSR1; 4th is rate-limited
        for _ in range(4):
            run_hook("bound", conflict=1, enabled="1")
        lines_log = log_file.read_text().splitlines()
        declines = [l for l in lines_log if l.startswith("decline ")]
        kills = [l for l in lines_log if l == "KILL_USR1"]
        assert len(declines) == 3 and len(kills) == 3, lines_log
        assert any("retry limit (3/120s) reached" in l for l in lines_log), lines_log

        # After 120s window expires, clean lease resets state
        (proc_dir / "uptime").write_text("1125.00 2200.00\n")
        run_hook("renew", conflict=0, enabled="1")
        assert not (var_run / "udhcpc-arp-guard.phy1-sta0.state").exists()

    # 5. fullconenat-nft 012: 1*HZ grace period preventing SMP unconfirmed-tuple eviction race.
    fc_patch = ROOT / "package/network/utils/fullconenat-nft/patches/012-fix-unconfirmed-tuple-race.patch"
    assert fc_patch.exists()
    fc_txt = fc_patch.read_text()
    assert fc_txt.count("item->created = jiffies;") == 2
    assert fc_txt.count("if (time_before(jiffies, original_tuple_item->created + HZ))") == 2
    assert "#include <linux/jiffies.h>" in fc_txt

    print("PASS Phase 3 optimizations: qca-nss-drv 0227 (ASan/UBSan), qca-nss-ecm 0084 (8000ms tunable + non-blocking), udhcpc-arp-guard (ASan/UBSan + hook rate-limit), fullconenat-nft 012 SMP race guard")


if __name__ == "__main__":
    test_ecm_256m_profile_makefile()
    test_profile_and_kconfig_merge()
    test_ax3000_irq_affinity()
    test_zram_uci_defaults()
    test_nss_wifi_rps_and_ecm_ipv6_defaults()
    test_ath11k_skip_empty_threaded_napi_patch()
    test_sysctl_conf_syntax()
    test_ath11k_nss_rx_buffer_2048()
    test_sqm_and_module_trim()
    test_ecm_ipv6_fast_skip_and_defunct_sysctl()
    test_nss_drv_zerocopy_reuse_flag()
    test_wired_dual_conduit_and_dataplane_fixes()
    test_ecm_trim_and_lazy_diag_ring()
    test_idle_watchdogs_on_demand()
    test_ath11k_mac80211_hostapd_fixes()
    test_ci_workflow_gates()
    test_sysupgrade_deadlock_and_dsa_tagging_fixes()
    test_ax3000_latency_opt_and_fastlane()
    test_ax3000_lan_rtt_optimizations()
    test_nss_freq_on_demand_and_ecm_sync_period()
    test_phase2_optimizations()
    test_phase3_optimizations()
