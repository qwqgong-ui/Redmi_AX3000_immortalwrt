#!/usr/bin/env python3
"""Execute the real WIFILI guard with public records and multi-peer RX extents."""
import argparse
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import tempfile

spec = importlib.util.spec_from_file_location(
    'nss_peer_geometry', Path(__file__).with_name('test-nss-control.py'))
extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract)

SHIM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
typedef uint32_t u32;typedef uint64_t nss_ptr_t;
enum nss_cmn_response { NSS_CMN_RESPONSE_ACK,NSS_CMN_RESPONSE_EMSG,NSS_CMN_RESPONSE_NOTIFY };
#define NSS_WIFILI_PEER_STATS_MSG 12
#define min(a,b) ((a)<(b)?(a):(b))
#define pr_warn_ratelimited(...) ((void)0)
struct nss_ctx_instance {};
static unsigned actual_length,accepted,total;
static u32 nss_core_rx_msg_buf_len(struct nss_ctx_instance *ctx) { (void)ctx;return actual_length; }
'''

TEST = r'''
static void receive(struct nss_ctx_instance *nss_ctx,struct nss_wifili_msg *ntm) {
 struct nss_cmn_msg *ncm=&ntm->cm;
 GUARD
 accepted++;
 for(unsigned i=0;i<ntm->msg.peer_stats.stats.npeers;i++)
  total+=ntm->msg.peer_stats.stats.wpcs[i].tx.tx_success_cnt;
}
static void check(unsigned count,unsigned truncation,bool valid) {
 unsigned header=offsetof(struct nss_wifili_msg,msg.peer_stats.stats.wpcs);
 unsigned size=header+count*sizeof(struct nss_wifili_peer_ctrl_stats)-truncation;
 struct nss_wifili_msg *msg=calloc(1,size);assert(msg);
 actual_length=size;msg->cm.type=NSS_WIFILI_PEER_STATS_MSG;
 /* Real MP156 notifications retain this fixed declared length. */
 msg->cm.len=sizeof(struct nss_wifili_peer_stats_msg);
 msg->msg.peer_stats.stats.npeers=count;
 if(!truncation)for(unsigned i=0;i<count;i++)msg->msg.peer_stats.stats.wpcs[i].tx.tx_success_cnt=i+1;
 accepted=total=0;receive(NULL,msg);
 assert(accepted==valid);
 assert(total==(valid?count*(count+1)/2:0));
 assert(msg->cm.len==sizeof(struct nss_wifili_peer_stats_msg));
 free(msg);
}
int main(void) {
 for(unsigned n=1;n<=16;n++){check(n,0,true);check(n,1,false);}
 unsigned header=offsetof(struct nss_wifili_msg,msg.peer_stats.stats.wpcs);
 for(unsigned bytes=sizeof(struct nss_cmn_msg);bytes<header;bytes++){
  struct nss_wifili_msg *msg=calloc(1,bytes);assert(msg);actual_length=bytes;
  msg->cm.type=NSS_WIFILI_PEER_STATS_MSG;accepted=0;receive(NULL,msg);assert(!accepted);free(msg);
 }
 struct nss_wifili_msg msg={0};msg.cm.type=NSS_WIFILI_PEER_STATS_MSG;
 msg.msg.peer_stats.stats.npeers=UINT32_MAX;actual_length=sizeof(msg);
 accepted=total=0;receive(NULL,&msg);assert(!accepted&&!total);
 puts("PASS actual WIFILI peer geometry: fixed cm.len with 1..16 records, actual-buffer truncation, absent count, overflow count, no partial stats or header rewrite");
}
'''


ATH11K_SHIM = r'''
#include <errno.h>
#include <stdarg.h>
#include <string.h>
typedef uint8_t u8;typedef uint64_t u64;typedef int64_t ssize_t;typedef int64_t loff_t;
#define __user
#define GFP_KERNEL 0
#define ATH11K_DBG_NSS 1
#define ath11k_dbg(...) ((void)0)
struct rate_info { u32 dummy; };
'''

ATH11K_TEST = r'''
struct ieee80211_vif { u64 tx_bytes,tx_packets,rx_bytes,rx_packets; };
struct ath11k_vif { struct ath11k *ar; u32 vdev_id; };
struct ath11k_sta { struct ath11k_vif *arvif; };
struct ieee80211_sta { u8 addr[6]; struct ath11k_sta drv_priv; };
struct file { void *private_data; };
struct ath11k_peer_nss { struct peer_stats *nss_stats; bool ext_vdev_up; struct ieee80211_vif *ext_vif; };
struct ath11k_peer { u32 peer_id; struct ieee80211_sta *sta; struct ieee80211_vif *vif; struct ath11k_peer_nss nss; };
struct ath11k { struct ath11k_base *ab; };
struct ath11k_pdev { struct ath11k *ar; };
struct ath11k_base { int base_lock; struct { bool stats_enabled; } nss; int num_radios; struct ath11k_pdev pdevs[1]; };
static unsigned long jiffies = 4242;
static int rcu_depth, lock_depth;
static void rcu_read_lock(void) { rcu_depth++; }
static void rcu_read_unlock(void) { assert(rcu_depth > 0); rcu_depth--; }
static void spin_lock_bh(int *l) { assert(!*l); *l = 1; lock_depth++; }
static void spin_unlock_bh(int *l) { assert(*l); *l = 0; lock_depth--; }
static void *kzalloc(size_t n, int flags) { (void)flags; return calloc(1, n); }
static void kfree(void *p) { free(p); }
static struct ath11k_sta *ath11k_sta_to_arsta(struct ieee80211_sta *sta) { return &sta->drv_priv; }
static int scnprintf(char *buf, size_t size, const char *fmt, ...) {
 va_list ap; int n;
 if (!size) return 0;
 va_start(ap, fmt); n = vsnprintf(buf, size, fmt, ap); va_end(ap);
 return (n < 0) ? 0 : ((size_t)n >= size ? (int)(size - 1) : n);
}
static ssize_t simple_read_from_buffer(void *to, size_t count, loff_t *ppos, const void *from, size_t available) {
 if (*ppos < 0 || (size_t)*ppos >= available) return 0;
 size_t n = available - (size_t)*ppos; if (n > count) n = count;
 memcpy(to, (const char *)from + *ppos, n); *ppos += (loff_t)n; return (ssize_t)n;
}
#define ATH11K_NSS_TXRX_NETDEV_STATS(dir, vifp, b, p) do { (vifp)->dir##_bytes += (b); (vifp)->dir##_packets += (p); } while (0)
static struct ath11k_peer test_peers[4];
static unsigned test_npeers;
static struct ath11k_peer *ath11k_peer_find_by_id(struct ath11k *ar, u32 peer_id) {
 (void)ar;
 for (unsigned i = 0; i < test_npeers; i++)
  if (test_peers[i].peer_id == peer_id) return &test_peers[i];
 return NULL;
}
static struct ath11k_peer *ath11k_peer_find(struct ath11k *ar, int vdev_id, const u8 *addr) {
 (void)ar; (void)vdev_id;
 for (unsigned i = 0; i < test_npeers; i++)
  if (test_peers[i].sta && !memcmp(test_peers[i].sta->addr, addr, 6)) return &test_peers[i];
 return NULL;
}
ATH11K_FUNCS
int main(void) {
 struct ath11k_base ab = { .nss.stats_enabled = true, .num_radios = 1 };
 struct ath11k ar = { .ab = &ab };
 ab.pdevs[0].ar = &ar;
 struct ath11k_vif arvif = { .ar = &ar, .vdev_id = 0 };
 /* Reproduce AP multi-peer layout: wpcs[0] is BSS self-peer (sta == NULL),
  * wpcs[1..n-1] are real stations that previously drifted 16*i bytes off. */
 for (unsigned n = 1; n <= 4; n++) {
  struct ieee80211_vif vif = {0};
  struct ieee80211_sta stas[4];
  struct peer_stats pstats_buf[4];
  memset(stas, 0, sizeof(stas));
  memset(pstats_buf, 0, sizeof(pstats_buf));
  memset(test_peers, 0, sizeof(test_peers));
  test_npeers = n;
  for (unsigned i = 0; i < n; i++) {
   test_peers[i].peer_id = 100 + i;
   test_peers[i].vif = &vif;
   if (i == 0 && n > 1) {
    test_peers[i].sta = NULL; /* self-peer */
   } else {
    stas[i].addr[5] = (u8)(i + 1);
    stas[i].drv_priv.arvif = &arvif;
    test_peers[i].sta = &stas[i];
    test_peers[i].nss.nss_stats = &pstats_buf[i];
   }
  }
  size_t sz = offsetof(struct nss_wifili_peer_stats, wpcs) + n * sizeof(struct nss_wifili_peer_ctrl_stats);
  struct nss_wifili_peer_stats *msg = calloc(1, sz); assert(msg);
  msg->npeers = n;
  for (unsigned i = 0; i < n; i++) {
   struct nss_wifili_peer_ctrl_stats *e = &msg->wpcs[i];
   e->peer_id = 100 + i;
   e->tx.tx_ucast_cnt = 10 + i;
   e->tx.tx_ucast_bytes = 1000 + i * 10;
   e->tx.tx_success_cnt = 10 + i;
   e->tx.amsdu_cnt = 2 + i;
   e->tx.non_amsdu_cnt = 8 + i;
   e->tx.ofdma = 1;
   e->rx.rx_recvd = 20 + i;
   e->rx.rx_recvd_bytes = 2000 + i * 20;
   e->rx.amsdu_cnt = 3 + i;
   e->rx.non_amsdu_cnt = 17 + i;
   e->rx.err.mic_err = 1;
   e->rx.err.decrypt_err = 2;
#ifndef NSS_FIRMWARE_VERSION_11_4
   e->retry.tx_failed_retry_count = 30 + i;
   e->retry.tx_multiple_retry_count = 40 + i;
   e->retry.rx_retry_count = 50 + i;
#ifndef NSS_FIRMWARE_VERSION_12_2
   e->retry.tx_mpdu_retry_count = 60 + i;
   e->retry.tx_mpdu_total_retry_count = 70 + i;
#endif
#endif
  }
  ath11k_nss_get_peer_stats(&ab, msg);
  assert(!rcu_depth && !lock_depth);
  u64 exp_rx_pkts = 0, exp_rx_bytes = 0, exp_tx_pkts = 0, exp_tx_bytes = 0;
  for (unsigned i = 0; i < n; i++) {
   if (!test_peers[i].sta) continue;
   struct peer_stats *ps = test_peers[i].nss.nss_stats;
   assert(ps->last_rx == jiffies && ps->last_ack == jiffies);
   assert(ps->tx_packets == 10 + i && ps->tx_bytes == 1000 + i * 10);
   assert(ps->rx_packets == 20 + i && ps->rx_bytes == 2000 + i * 20);
   assert(ps->rx_dropped == 3 && ps->rx_mic_err == 1 && ps->rx_decrypt_err == 2);
   exp_tx_pkts += 10 + i; exp_tx_bytes += 1000 + i * 10;
   exp_rx_pkts += 20 + i; exp_rx_bytes += 2000 + i * 20;
#ifdef NSS_FIRMWARE_VERSION_11_4
   assert(!ps->tx_failed_retries && !ps->tx_multiple_retries && !ps->rx_retries);
   assert(!ps->tx_mpdu_retries && !ps->tx_mpdu_total_retries);
#elif defined(NSS_FIRMWARE_VERSION_12_2)
   assert(ps->tx_failed_retries == 30 + i);
   assert(ps->tx_multiple_retries == 40 + i);
   assert(ps->rx_retries == 50 + i);
   assert(!ps->tx_mpdu_retries && !ps->tx_mpdu_total_retries);
#else
   assert(ps->tx_failed_retries == 30 + i);
   assert(ps->tx_multiple_retries == 40 + i);
   assert(ps->rx_retries == 50 + i);
   assert(ps->tx_mpdu_retries == 60 + i);
   assert(ps->tx_mpdu_total_retries == 70 + i);
#endif
   char out[1024] = {0};
   loff_t pos = 0;
   struct file f = { .private_data = &stas[i] };
   ssize_t got = ath11k_dbg_sta_dump_nss_stats(&f, out, sizeof(out) - 1, &pos);
   assert(got > 0 && !lock_depth);
   assert(strstr(out, "tx_failed_retries ") != NULL);
   assert(strstr(out, "rx_retries ") != NULL);
#if defined(NSS_FIRMWARE_VERSION_11_4) || defined(NSS_FIRMWARE_VERSION_12_2)
   assert(strstr(out, "tx_mpdu_retries ") == NULL);
   assert(strstr(out, "tx_mpdu_total_retries ") == NULL);
#else
   assert(strstr(out, "tx_mpdu_retries ") != NULL);
   assert(strstr(out, "tx_mpdu_total_retries ") != NULL);
#endif
  }
  assert(vif.tx_packets == exp_tx_pkts && vif.tx_bytes == exp_tx_bytes);
  assert(vif.rx_packets == exp_rx_pkts && vif.rx_bytes == exp_rx_bytes);
  free(msg);
 }
 puts("PASS actual ath11k peer stats decode & debugfs dump under ASan/UBSan");
 return 0;
}
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--drv', type=Path, required=True)
    parser.add_argument('--backports', type=Path)
    args = parser.parse_args()
    common = (args.drv / 'exports/nss_cmn.h').read_text()
    header = (args.drv / 'exports/nss_wifili_if.h').read_text()
    handler = extract.function((args.drv / 'nss_wifili.c').read_text(), 'nss_wifili_handler')
    start = handler.index('\tif (ncm->type == NSS_WIFILI_PEER_STATS_MSG)')
    stop = handler.index('\n\tnss_wifili_log_rx_msg', start)
    definitions = '\n'.join(line for line in header.splitlines() if re.match(
        r'#define (NSS_WIFILI_MAX_RESERVED_TYPE|NSS_WIFILI_TQM_RR_MAX)\b', line)) + '\n'
    definitions += extract.structures.structure(common, 'nss_cmn_msg')
    for name in ('nss_wifili_tx_dropped', 'nss_wifili_tx_ctrl_stats', 'nss_wifili_rx_err',
                 'nss_wifili_rx_ctrl_stats', 'nss_wifili_retry_ctrl_stats',
                 'nss_wifili_peer_ctrl_stats', 'nss_wifili_peer_stats', 'nss_wifili_peer_stats_msg'):
        definitions += extract.structures.structure(header, name) + '\n'
    definitions += 'struct nss_wifili_msg { struct nss_cmn_msg cm;union { struct nss_wifili_peer_stats_msg peer_stats; } msg; };\n'
    expected_sizes = (
        ('NSS_FIRMWARE_VERSION_11_4', 176),
        ('NSS_FIRMWARE_VERSION_12_2', 196),
        ('NSS_FIRMWARE_VERSION_DEFAULT', 212),
    )
    with tempfile.TemporaryDirectory(prefix='nss-peer-geometry-') as directory:
        source = Path(directory) / 'peer.c'
        for define, expected_size in expected_sizes:
            binary = Path(directory) / define
            size_check = (
                f'_Static_assert(sizeof(struct nss_wifili_peer_ctrl_stats) == {expected_size}, '
                f'"unexpected nss_wifili_peer_ctrl_stats size for {define}");\n'
            )
            source.write_text(SHIM + definitions + size_check + TEST.replace('GUARD', handler[start:stop]))
            subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-g', '-O1',
                            '-D' + define, '-fsanitize=address,undefined',
                            '-fno-omit-frame-pointer', '-fno-pie', '-no-pie',
                            '-Werror=implicit-function-declaration', str(source), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True,
                           env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'})

        if args.backports is not None:
            ath_dir = args.backports / 'drivers/net/wireless/ath/ath11k'
            peer_stats_struct = extract.structures.structure((ath_dir / 'nss.h').read_text(), 'peer_stats') + '\n'
            ath_funcs = (
                extract.function((ath_dir / 'nss.c').read_text(), 'ath11k_nss_get_peer_stats') + '\n' +
                extract.function((ath_dir / 'debugfs_sta.c').read_text(), 'ath11k_dbg_sta_dump_nss_stats') + '\n'
            )
            ath_source = Path(directory) / 'ath11k_peer.c'
            for define, expected_size in expected_sizes:
                binary = Path(directory) / ('ath11k_' + define)
                size_check = (
                    f'_Static_assert(sizeof(struct nss_wifili_peer_ctrl_stats) == {expected_size}, '
                    f'"unexpected ath11k nss_wifili_peer_ctrl_stats size for {define}");\n'
                )
                ath_source.write_text(
                    SHIM + ATH11K_SHIM + definitions + peer_stats_struct + size_check +
                    ATH11K_TEST.replace('ATH11K_FUNCS', ath_funcs)
                )
                subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-g', '-O1',
                                '-D' + define, '-fsanitize=address,undefined',
                                '-fno-omit-frame-pointer', '-fno-pie', '-no-pie',
                                '-Werror=implicit-function-declaration', str(ath_source), '-o', str(binary)], check=True)
                subprocess.run([str(binary)], check=True,
                               env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'})

    repo_root = Path(__file__).resolve().parents[2]
    drv_makefile = (repo_root / 'package/kernel/qca-nss-drv/Makefile').read_text()
    mac_makefile = (repo_root / 'package/kernel/mac80211/Makefile').read_text()
    ath_mk = (repo_root / 'package/kernel/mac80211/ath.mk').read_text()
    clients_makefile = (repo_root / 'package/kernel/qca-nss-clients/Makefile').read_text()
    ecm_makefile = (repo_root / 'package/kernel/qca-nss-ecm/Makefile').read_text()
    dsa_makefile = (repo_root / 'package/kernel/qca-dsa-nss/Makefile').read_text()
    assert '-DNSS_FIRMWARE_VERSION_12_2' in drv_makefile, 'qca-nss-drv/Makefile missing -DNSS_FIRMWARE_VERSION_12_2'
    assert '-DNSS_FIRMWARE_VERSION_12_2' in mac_makefile, 'mac80211/Makefile missing -DNSS_FIRMWARE_VERSION_12_2'
    assert '-DCONFIG_NSS_FIRMWARE_VERSION_12_2' in mac_makefile, 'mac80211/Makefile missing -DCONFIG_NSS_FIRMWARE_VERSION_12_2'
    assert 'CONFIG_NSS_FIRMWARE_VERSION_12_2' in ath_mk, 'mac80211/ath.mk missing CONFIG_NSS_FIRMWARE_VERSION_12_2'
    assert '-DNSS_FIRMWARE_VERSION_12_2' in clients_makefile, 'qca-nss-clients/Makefile missing -DNSS_FIRMWARE_VERSION_12_2'
    assert '-DNSS_FIRMWARE_VERSION_12_2' in ecm_makefile, 'qca-nss-ecm/Makefile missing -DNSS_FIRMWARE_VERSION_12_2'
    assert '-DNSS_FIRMWARE_VERSION_12_2' in dsa_makefile, 'qca-dsa-nss/Makefile missing -DNSS_FIRMWARE_VERSION_12_2'
    print('PASS WIFILI 12.2 ABI build flags: drv, mac80211, ath.mk, clients, ecm, and dsa-nss aligned')


if __name__ == '__main__':
    main()
