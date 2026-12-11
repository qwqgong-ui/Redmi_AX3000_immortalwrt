#!/usr/bin/env python3
"""Exercise the real NSS DSA exception receive, VLAN transition, and lockless RCU lookup handlers."""
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[2]
helpers = runpy.run_path(str(ROOT / 'scripts/tests/test-nss-relay.py'))
source = (ROOT / 'package/kernel/qca-dsa-nss/src/qca_dsa_nss.c').read_text()
SHIM = helpers['LIST'] + r'''
typedef uint16_t u16;
typedef uint16_t __be16;
#define ETH_HLEN 14
#define ETH_P_IP 0x0800
#define ETH_P_IPV6 0x86DD
#define IPPROTO_TCP 6
#define IPPROTO_UDP 17
#define PACKET_HOST 0
#define DSA_NSS_MAX_NODES 2
#define NOTIFY_DONE 0
#define SWITCHDEV_PORT_ATTR_SET 1
#define SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING 2
#define ASSERT_RTNL() ((void)0)
#define HZ 100
#define system_wq NULL
#define pr_warn_ratelimited(...) ((void)0)
#define READ_ONCE(x) (x)
#define smp_load_acquire(p) (*(p))
static inline __be16 htons(uint16_t x) { return (uint16_t)((x >> 8) | (x << 8)); }
struct iphdr { uint8_t ihl; uint8_t protocol; };
struct ipv6hdr { uint8_t nexthdr; };
enum dsa_nss_phase { DSA_NSS_FREE, DSA_NSS_CONFIGURING, DSA_NSS_READY,
	DSA_NSS_REVOKING, DSA_NSS_UNKNOWN };
struct net_device;
struct dsa_bridge { bool tx_fwd_offload;unsigned vbid; };
struct dsa_switch { unsigned index; };
struct dsa_port { struct dsa_port *cpu_dp;struct net_device *conduit;struct dsa_bridge *bridge;struct dsa_switch *ds;unsigned index; };
struct net_device { struct dsa_port *dp;unsigned ifnum,bytes,packets,drops;char *name;bool dp_ready; };
struct sk_buff { struct net_device *dev;unsigned len,pkt_type,protocol;bool offload_fwd_mark;__be16 next_proto;const void *hdr;unsigned hdr_len; };
struct napi_struct { int dummy; };
struct { struct net_device *dev;bool handler;int phys_if,ifnum;u16 vid;enum dsa_nss_phase phase; } nodes[DSA_NSS_MAX_NODES];
static int table_lock,owner_lock,rcu_depth,delivered,gro_delivered,dropped,disable_result,disable_calls,requeues;
static bool initialised=true,stopping,ready=true,in_owner_op;
static void (*pause_fn)(bool);
static int last_error,reconcile_work;
static struct net_device *bound,*received;
static bool received_mark;
static void dummy_pause(bool p) { (void)p; }
static void rcu_read_lock(void) { rcu_depth++; }
static void rcu_read_unlock(void) { assert(rcu_depth==1);rcu_depth--; }
static void spin_lock_bh(int *p) { assert(!*p);*p=1; }
static void spin_unlock_bh(int *p) { assert(*p);*p=0; }
#define mutex_lock spin_lock_bh
#define mutex_unlock spin_unlock_bh
static struct dsa_port *port_of(struct net_device *dev) { return dev->dp; }
static int nss_cmn_get_interface_number_by_dev(struct net_device *dev) { return dev->ifnum; }
static bool nss_data_plane_is_ready(struct net_device *dev) { return dev->dp_ready; }
static unsigned dsa_port_bridge_num_get(struct dsa_port *dp) { return dp->bridge->vbid; }
static unsigned dsa_tag_8021q_bridge_vid(unsigned vbid) { return 1000+vbid; }
static unsigned dsa_tag_8021q_standalone_vid(struct dsa_port *dp) { return 3000+dp->index; }
static struct net_device *dsa_tag_8021q_find_user(struct net_device *d,int port,int sw,int vid,int vbid) { return bound; }
static bool pskb_may_pull(struct sk_buff *skb,unsigned n) { return skb->len>=n; }
static unsigned eth_type_trans(struct sk_buff *skb,struct net_device *dev) { assert(skb->len>=14);skb->len-=14;return skb->next_proto ? skb->next_proto : htons(ETH_P_IP); }
static void *skb_header_pointer(const struct sk_buff *skb,int offset,int len,void *buffer) {
	if (!skb->hdr || offset < 0 || (unsigned)(offset + len) > skb->hdr_len) return NULL;
	memcpy(buffer, (const char *)skb->hdr + offset, (size_t)len);
	return buffer;
}
static void dev_sw_netstats_rx_add(struct net_device *dev,unsigned len) { dev->bytes+=len;dev->packets++; }
static void dev_core_stats_rx_dropped_inc(struct net_device *dev) { dev->drops++; }
static void netif_receive_skb(struct sk_buff *skb) { assert(rcu_depth&&skb->pkt_type==PACKET_HOST);received=skb->dev;received_mark=skb->offload_fwd_mark;delivered++; }
static void napi_gro_receive(struct napi_struct *napi, struct sk_buff *skb) { assert(napi&&rcu_depth&&skb->pkt_type==PACKET_HOST);received=skb->dev;received_mark=skb->offload_fwd_mark;delivered++;gro_delivered++; }
static void dev_kfree_skb_any(struct sk_buff *skb) { dropped++; }
struct notifier_block {};
struct switchdev_attr { unsigned id; };
struct switchdev_notifier_info { struct net_device *dev; };
struct switchdev_notifier_port_attr_info { struct switchdev_notifier_info info;const struct switchdev_attr *attr;bool handled; };
static struct net_device *switchdev_notifier_info_to_dev(struct switchdev_notifier_info *i) { return i->dev; }
static bool netif_is_bridge_master(struct net_device *d) { return false; }
static int disable_locked(void) { assert(owner_lock);disable_calls++;return disable_result; }
static int notifier_from_errno(int e) { return e; }
static void mod_delayed_work(void *w,int *work,int time) { requeues++; }
'''
TEST = r'''
static struct iphdr tcp4_hdr = {.ihl=5,.protocol=IPPROTO_TCP};
static struct iphdr udp4_hdr = {.ihl=5,.protocol=IPPROTO_UDP};
static struct ipv6hdr tcp6_hdr = {.nexthdr=IPPROTO_TCP};
static struct ipv6hdr udp6_hdr = {.nexthdr=IPPROTO_UDP};
static struct sk_buff packet(void) { return (struct sk_buff){.len=100,.pkt_type=3,.offload_fwd_mark=true,.next_proto=htons(ETH_P_IP),.hdr=&tcp4_hdr,.hdr_len=sizeof(tcp4_hdr)}; }
static struct sk_buff packet_ex(unsigned len, __be16 proto, const void *hdr, unsigned hdr_len) {
	return (struct sk_buff){.len=len,.pkt_type=3,.offload_fwd_mark=true,.next_proto=proto,.hdr=hdr,.hdr_len=hdr_len};
}
int main(void) {
 struct net_device conduit0={.ifnum=0,.name="eth0",.dp_ready=true};
 struct net_device conduit={.ifnum=2,.name="eth1",.dp_ready=true},a={.name="lan1"},b={.name="lan2"};
 struct dsa_switch ds={0};
 struct dsa_bridge bridge={.tx_fwd_offload=true,.vbid=1},other={.tx_fwd_offload=true,.vbid=2};
 struct dsa_port cpu={.conduit=&conduit};
 struct dsa_port pa={.cpu_dp=&cpu,.ds=&ds,.index=1,.bridge=&bridge};
 struct dsa_port pb={.cpu_dp=&cpu,.ds=&ds,.index=2,.bridge=&bridge};
 struct napi_struct napi={0};
 a.dp=&pa;b.dp=&pb;
 nodes[0].dev=&a;nodes[0].handler=true;nodes[0].phys_if=2;nodes[0].vid=1001;nodes[0].ifnum=33;nodes[0].phase=DSA_NSS_READY;
 nodes[1].dev=&b;nodes[1].handler=true;nodes[1].phys_if=0;nodes[1].vid=3005;nodes[1].ifnum=34;nodes[1].phase=DSA_NSS_READY;
 bound=&a;
 struct sk_buff skb=packet();node_receive(&a,&skb,NULL);
 assert(delivered==1&&gro_delivered==0&&received==&a&&received_mark&&a.bytes==100&&!rcu_depth);
 /* Small TCP (<=128B after L2 pull) bypasses GRO even with NAPI present. */
 skb=packet();node_receive(&a,&skb,&napi);
 assert(delivered==2&&gro_delivered==0&&received==&a&&received_mark&&a.bytes==200&&!rcu_depth);
 /* Large IPv4 TCP (>128B) uses napi_gro_receive when NAPI is present. */
 skb=packet_ex(200,htons(ETH_P_IP),&tcp4_hdr,sizeof(tcp4_hdr));node_receive(&a,&skb,&napi);
 assert(delivered==3&&gro_delivered==1&&received==&a&&received_mark&&a.bytes==400&&!rcu_depth);
 /* Large IPv4 UDP (>128B) bypasses GRO to netif_receive_skb. */
 skb=packet_ex(200,htons(ETH_P_IP),&udp4_hdr,sizeof(udp4_hdr));node_receive(&a,&skb,&napi);
 assert(delivered==4&&gro_delivered==1&&received==&a&&a.bytes==600&&!rcu_depth);
 /* Large IPv6 TCP (>128B) uses napi_gro_receive. */
 skb=packet_ex(200,htons(ETH_P_IPV6),&tcp6_hdr,sizeof(tcp6_hdr));node_receive(&a,&skb,&napi);
 assert(delivered==5&&gro_delivered==2&&received==&a&&a.bytes==800&&!rcu_depth);
 /* Large IPv6 UDP (>128B) bypasses GRO to netif_receive_skb. */
 skb=packet_ex(200,htons(ETH_P_IPV6),&udp6_hdr,sizeof(udp6_hdr));node_receive(&a,&skb,&napi);
 assert(delivered==6&&gro_delivered==2&&received==&a&&a.bytes==1000&&!rcu_depth);
 /* Large IPv4 TCP with NULL NAPI falls back to netif_receive_skb. */
 skb=packet_ex(200,htons(ETH_P_IP),&tcp4_hdr,sizeof(tcp4_hdr));node_receive(&a,&skb,NULL);
 assert(delivered==7&&gro_delivered==2&&received==&a&&a.bytes==1200&&!rcu_depth);
 nodes[0].vid=1002;skb=packet();node_receive(&a,&skb,NULL);
 assert(dropped==1&&a.drops==1&&delivered==7);
 nodes[0].vid=1001;bound=&b;skb=packet();node_receive(&a,&skb,NULL);
 assert(delivered==8&&received==&b&&received_mark&&b.bytes==100);
 pb.bridge=&other;skb=packet();node_receive(&a,&skb,NULL);
 assert(dropped==2&&delivered==8);
 pa.bridge=NULL;bound=&a;nodes[0].vid=3001;skb=packet();node_receive(&a,&skb,NULL);
 assert(delivered==9&&!received_mark&&a.bytes==1300);
 nodes[0].handler=false;skb=packet();node_receive(&a,&skb,NULL);
 assert(dropped==3&&delivered==9);
 /* Lockless RCU qca_dsa_nss_if_num across dual conduits, phase transitions, and gates. */
 assert(qca_dsa_nss_if_num(&conduit,3001)==-1); /* pause_fn not acquired yet */
 pause_fn=dummy_pause;
 assert(qca_dsa_nss_if_num(&conduit,3001)==33&&!table_lock&&!rcu_depth);
 assert(qca_dsa_nss_if_num(&conduit0,3005)==34&&!table_lock&&!rcu_depth);
 assert(qca_dsa_nss_if_num(&conduit0,3001)==-1); /* conduit isolation */
 nodes[0].phase=DSA_NSS_REVOKING;
 assert(qca_dsa_nss_if_num(&conduit,3001)==-1);
 nodes[0].phase=DSA_NSS_READY;
 conduit.dp_ready=false;
 assert(qca_dsa_nss_if_num(&conduit,3001)==-1);
 conduit.dp_ready=true;
 ready=false;
 assert(qca_dsa_nss_if_num(&conduit,3001)==-1);
 ready=true;
 struct switchdev_attr attr={.id=SWITCHDEV_ATTR_ID_BRIDGE_VLAN_FILTERING};
 struct switchdev_notifier_port_attr_info info={.info.dev=&a,.attr=&attr};
 assert(!switchdev_event(NULL,SWITCHDEV_PORT_ATTR_SET,&info)&&disable_calls==1&&requeues==1&&!info.handled);
 in_owner_op=true;
 assert(switchdev_event(NULL,SWITCHDEV_PORT_ATTR_SET,&info)==NOTIFY_DONE&&disable_calls==1&&requeues==1);
 in_owner_op=false;
 disable_result=-EBUSY;
 assert(switchdev_event(NULL,SWITCHDEV_PORT_ATTR_SET,&info)==-EBUSY&&info.handled&&last_error==-EBUSY);
 assert(!owner_lock&&!table_lock&&!rcu_depth);
 return 0;
}
'''
helpers['c_test']('actual DSA ingress & lockless RCU lookup: TCP>128B GRO / non-TCP & <=128B bypass, bridge/standalone flags, VID/dual-conduit ownership, STP designated port, L2 RX accounting and VLAN pre-revoke',
                  SHIM + helpers['function'](source, 'dsa_nss_skb_wants_gro') +
                  helpers['function'](source, 'node_receive') +
                  helpers['function'](source, 'qca_dsa_nss_if_num') +
                  helpers['function'](source, 'switchdev_event') + TEST)
