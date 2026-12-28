// SPDX-License-Identifier: GPL-2.0-only
/*
 * Event-driven RFC 5227 ARP Probe + RFC 2131 DHCPDECLINE helper for udhcpc.
 * Runs only on DHCP bound/renew hooks (zero background daemon overhead).
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define ARP_FRAME_LEN 42
#define ARP_OP_REQUEST 1
#define ARP_OP_REPLY 2
#define DHCP_MIN_PAYLOAD 300
#define DHCP_MAX_CID_LEN 64
#define EXIT_CLEAN 0
#define EXIT_ERROR 2
#define EXIT_CONFLICT 10

static uint16_t read_be16(const uint8_t *p)
{
	return ((uint16_t)p[0] << 8) | p[1];
}

static void write_be16(uint8_t *p, uint16_t v)
{
	p[0] = (uint8_t)(v >> 8);
	p[1] = (uint8_t)(v & 0xff);
}

static void write_be32(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)(v >> 24);
	p[1] = (uint8_t)((v >> 16) & 0xff);
	p[2] = (uint8_t)((v >> 8) & 0xff);
	p[3] = (uint8_t)(v & 0xff);
}

static int hex_nibble(char c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return 10 + (c - 'a');
	if (c >= 'A' && c <= 'F')
		return 10 + (c - 'A');
	return -1;
}

static int decode_hex_bytes(const char *hex, uint8_t *out, size_t cap)
{
	size_t len = strlen(hex);
	size_t i;

	if (len == 0 || (len & 1U) || (len / 2) > cap)
		return -1;
	for (i = 0; i < len; i += 2) {
		int hi = hex_nibble(hex[i]);
		int lo = hex_nibble(hex[i + 1]);

		if (hi < 0 || lo < 0)
			return -1;
		out[i / 2] = (uint8_t)((hi << 4) | lo);
	}
	return (int)(len / 2);
}

/*
 * Parse RFC 4361 / Option 61 client-id passed to udhcpc via "-x 0x3d:<hex>"
 * (or "-x 61:<hex>" / "-x0x3d:<hex>") from NUL-delimited /proc/<pid>/cmdline.
 */
static int parse_client_id_from_cmdline(const char *buf, size_t len,
					uint8_t *out, size_t cap)
{
	size_t pos = 0;
	bool next_is_x = false;

	while (pos < len) {
		size_t slen = strnlen(buf + pos, len - pos);
		const char *arg = buf + pos;
		const char *val = NULL;

		if (next_is_x) {
			val = arg;
			next_is_x = false;
		} else if (slen == 2 && arg[0] == '-' && arg[1] == 'x') {
			next_is_x = true;
		} else if (slen > 2 && arg[0] == '-' && arg[1] == 'x') {
			val = arg + 2;
		}

		if (val) {
			const char *hex = NULL;

			if (strncmp(val, "0x3d:", 5) == 0 || strncmp(val, "0X3D:", 5) == 0)
				hex = val + 5;
			else if (strncmp(val, "61:", 3) == 0)
				hex = val + 3;
			if (hex) {
				int n = decode_hex_bytes(hex, out, cap);

				if (n > 0)
					return n;
			}
		}

		pos += slen + 1;
	}
	return 0;
}

static size_t build_arp_probe_frame(uint8_t *frame, size_t cap,
				    const uint8_t own_mac[6],
				    uint32_t target_ip_be)
{
	if (cap < ARP_FRAME_LEN)
		return 0;
	memset(frame, 0, ARP_FRAME_LEN);
	memset(frame, 0xff, 6);			/* Ethernet dst: broadcast */
	memcpy(frame + 6, own_mac, 6);		/* Ethernet src */
	write_be16(frame + 12, ETH_P_ARP);	/* EtherType: ARP */
	write_be16(frame + 14, 1);		/* htype: Ethernet */
	write_be16(frame + 16, ETH_P_IP);	/* ptype: IPv4 */
	frame[18] = 6;				/* hlen */
	frame[19] = 4;				/* plen */
	write_be16(frame + 20, ARP_OP_REQUEST);	/* op: request */
	memcpy(frame + 22, own_mac, 6);		/* sha: own MAC */
	/* spa (frame + 28..31) = 0.0.0.0 per RFC 5227 Section 2.1.1 */
	/* tha (frame + 32..37) = 00:00:00:00:00:00 */
	memcpy(frame + 38, &target_ip_be, 4);	/* tpa: target IP */
	return ARP_FRAME_LEN;
}

static bool arp_frame_is_conflict(const uint8_t *frame, size_t len,
				  const uint8_t own_mac[6],
				  uint32_t target_ip_be,
				  uint8_t conflict_mac[6])
{
	static const uint8_t zero_mac[6] = { 0 };
	uint16_t eth_type, htype, ptype, op;
	uint32_t spa, tpa;

	if (len < ARP_FRAME_LEN)
		return false;
	eth_type = read_be16(frame + 12);
	htype = read_be16(frame + 14);
	ptype = read_be16(frame + 16);
	if (eth_type != ETH_P_ARP || htype != 1 || ptype != ETH_P_IP ||
	    frame[18] != 6 || frame[19] != 4)
		return false;

	/* Ignore our own transmissions and invalid zero sender MACs. */
	if (memcmp(frame + 22, own_mac, 6) == 0 ||
	    memcmp(frame + 22, zero_mac, 6) == 0)
		return false;

	op = read_be16(frame + 20);
	memcpy(&spa, frame + 28, 4);
	memcpy(&tpa, frame + 38, 4);

	/*
	 * RFC 5227 Section 2.1.1 conflict rules:
	 * 1) Any ARP reply or request with spa == target_ip from another MAC.
	 * 2) Any ARP probe (op == REQUEST, spa == 0, tpa == target_ip) from another MAC.
	 */
	if ((op == ARP_OP_REPLY && spa == target_ip_be) ||
	    (op == ARP_OP_REQUEST && spa == target_ip_be) ||
	    (op == ARP_OP_REQUEST && spa == 0 && tpa == target_ip_be)) {
		if (conflict_mac)
			memcpy(conflict_mac, frame + 22, 6);
		return true;
	}
	return false;
}

static uint16_t ipv4_checksum(const uint8_t *hdr, size_t len)
{
	uint32_t sum = 0;
	size_t i;

	for (i = 0; i + 1 < len; i += 2)
		sum += ((uint32_t)hdr[i] << 8) | hdr[i + 1];
	while (sum >> 16)
		sum = (sum & 0xffffU) + (sum >> 16);
	return (uint16_t)(~sum & 0xffffU);
}

static size_t build_dhcp_decline_frame(uint8_t *frame, size_t cap,
				       const uint8_t own_mac[6],
				       uint32_t target_ip_be,
				       uint32_t server_ip_be,
				       const uint8_t *cid, size_t cid_len,
				       uint32_t xid)
{
	uint8_t default_cid[7];
	uint8_t *ip, *udp, *dhcp, *opt;
	size_t dhcp_len, udp_len, ip_len, total_len;

	if (!cid || cid_len == 0) {
		default_cid[0] = 0x01;
		memcpy(default_cid + 1, own_mac, 6);
		cid = default_cid;
		cid_len = sizeof(default_cid);
	}
	if (cid_len > DHCP_MAX_CID_LEN)
		return 0;

	/* Max DHCP options: 3 (msg type) + 6 (req ip) + 6 (server id) + (2 + 64) (cid) + 1 (end) = 82 */
	if (cap < 14 + 20 + 8 + 240 + 82 || cap < 14 + 20 + 8 + DHCP_MIN_PAYLOAD)
		return 0;

	memset(frame, 0, cap);

	/* Ethernet header (14 bytes) */
	memset(frame, 0xff, 6);
	memcpy(frame + 6, own_mac, 6);
	write_be16(frame + 12, ETH_P_IP);

	ip = frame + 14;
	udp = ip + 20;
	dhcp = udp + 8;

	/* BOOTP/DHCP header (240 bytes) per RFC 2131 Table 4 */
	dhcp[0] = 1;				/* BOOTREQUEST */
	dhcp[1] = 1;				/* Ethernet */
	dhcp[2] = 6;				/* MAC length */
	write_be32(dhcp + 4, xid);		/* xid */
	memcpy(dhcp + 28, own_mac, 6);		/* chaddr */
	dhcp[236] = 99;				/* Magic cookie */
	dhcp[237] = 130;
	dhcp[238] = 83;
	dhcp[239] = 99;

	opt = dhcp + 240;
	/* Option 53: DHCPDECLINE (4) */
	*opt++ = 53; *opt++ = 1; *opt++ = 4;
	/* Option 50: Requested IP Address */
	*opt++ = 50; *opt++ = 4;
	memcpy(opt, &target_ip_be, 4);
	opt += 4;
	/* Option 54: Server Identifier */
	*opt++ = 54; *opt++ = 4;
	memcpy(opt, &server_ip_be, 4);
	opt += 4;
	/* Option 61: Client Identifier */
	*opt++ = 61; *opt++ = (uint8_t)cid_len;
	memcpy(opt, cid, cid_len);
	opt += cid_len;
	/* Option 255: End */
	*opt++ = 255;

	dhcp_len = (size_t)(opt - dhcp);
	if (dhcp_len < DHCP_MIN_PAYLOAD)
		dhcp_len = DHCP_MIN_PAYLOAD;
	udp_len = 8 + dhcp_len;
	ip_len = 20 + udp_len;
	total_len = 14 + ip_len;
	if (total_len > cap)
		return 0;

	/* UDP header: 68 -> 67, checksum 0 (valid per RFC 768 for IPv4) */
	write_be16(udp + 0, 68);
	write_be16(udp + 2, 67);
	write_be16(udp + 4, (uint16_t)udp_len);
	write_be16(udp + 6, 0);

	/* IPv4 header: 0.0.0.0 -> 255.255.255.255 */
	ip[0] = 0x45;
	ip[1] = 0x00;
	write_be16(ip + 2, (uint16_t)ip_len);
	write_be16(ip + 4, (uint16_t)(xid & 0xffffU));
	write_be16(ip + 6, 0);
	ip[8] = 64;
	ip[9] = IPPROTO_UDP;
	/* src ip = 0.0.0.0 already zeroed */
	memset(ip + 16, 0xff, 4);
	write_be16(ip + 10, ipv4_checksum(ip, 20));

	return total_len;
}

#ifndef UDHCPC_ARP_GUARD_TEST

static int get_iface_mac_and_index(const char *iface, uint8_t mac[6], int *ifindex_out)
{
	struct ifreq ifr;
	int fd, ifindex;

	ifindex = (int)if_nametoindex(iface);
	if (ifindex <= 0)
		return -1;

	fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;

	memset(&ifr, 0, sizeof(ifr));
	snprintf(ifr.ifr_name, sizeof(ifr.ifr_name), "%s", iface);
	if (ioctl(fd, SIOCGIFHWADDR, &ifr) < 0) {
		close(fd);
		return -1;
	}
	close(fd);

	memcpy(mac, ifr.ifr_hwaddr.sa_data, 6);
	*ifindex_out = ifindex;
	return 0;
}

static int64_t monotonic_ms(void)
{
	struct timespec ts;

	if (clock_gettime(CLOCK_MONOTONIC, &ts) < 0)
		return 0;
	return (int64_t)ts.tv_sec * 1000LL + ts.tv_nsec / 1000000LL;
}

static int cmd_probe(int argc, char **argv)
{
	const char *iface, *ip_str;
	int probes = 2;
	int wait_ms = 110;
	uint8_t own_mac[6], tx[ARP_FRAME_LEN], rx[128], conflict_mac[6];
	struct in_addr target_ip;
	struct sockaddr_ll sll;
	int ifindex = 0, fd, p;

	if (argc < 4)
		return EXIT_ERROR;
	iface = argv[2];
	ip_str = argv[3];
	if (argc >= 5) {
		probes = atoi(argv[4]);
		if (probes < 1)
			probes = 1;
		else if (probes > 4)
			probes = 4;
	}
	if (argc >= 6) {
		wait_ms = atoi(argv[5]);
		if (wait_ms < 20)
			wait_ms = 20;
		else if (wait_ms > 500)
			wait_ms = 500;
	}

	if (inet_pton(AF_INET, ip_str, &target_ip) != 1 || target_ip.s_addr == 0)
		return EXIT_ERROR;
	if (get_iface_mac_and_index(iface, own_mac, &ifindex) < 0)
		return EXIT_ERROR;

	fd = socket(AF_PACKET, SOCK_RAW | SOCK_CLOEXEC, htons(ETH_P_ARP));
	if (fd < 0)
		return EXIT_ERROR;

	memset(&sll, 0, sizeof(sll));
	sll.sll_family = AF_PACKET;
	sll.sll_protocol = htons(ETH_P_ARP);
	sll.sll_ifindex = ifindex;
	if (bind(fd, (struct sockaddr *)&sll, sizeof(sll)) < 0) {
		close(fd);
		return EXIT_ERROR;
	}

	build_arp_probe_frame(tx, sizeof(tx), own_mac, target_ip.s_addr);

	for (p = 0; p < probes; p++) {
		int64_t deadline;

		sll.sll_halen = 6;
		memset(sll.sll_addr, 0xff, 6);
		if (sendto(fd, tx, sizeof(tx), 0, (struct sockaddr *)&sll, sizeof(sll)) < 0) {
			close(fd);
			return EXIT_ERROR;
		}

		deadline = monotonic_ms() + wait_ms;
		for (;;) {
			int64_t now = monotonic_ms();
			int rem = (int)(deadline - now);
			struct pollfd pfd;
			struct sockaddr_ll from;
			socklen_t fromlen = sizeof(from);
			ssize_t n;
			int pr;

			if (rem <= 0)
				break;
			pfd.fd = fd;
			pfd.events = POLLIN;
			pfd.revents = 0;
			pr = poll(&pfd, 1, rem);
			if (pr < 0) {
				if (errno == EINTR)
					continue;
				close(fd);
				return EXIT_ERROR;
			}
			if (pr == 0)
				break;

			n = recvfrom(fd, rx, sizeof(rx), MSG_DONTWAIT,
				     (struct sockaddr *)&from, &fromlen);
			if (n < ARP_FRAME_LEN)
				continue;
			if (from.sll_ifindex != ifindex || from.sll_pkttype == PACKET_OUTGOING)
				continue;
			if (arp_frame_is_conflict(rx, (size_t)n, own_mac,
						  target_ip.s_addr, conflict_mac)) {
				printf("%02x:%02x:%02x:%02x:%02x:%02x\n",
				       conflict_mac[0], conflict_mac[1], conflict_mac[2],
				       conflict_mac[3], conflict_mac[4], conflict_mac[5]);
				close(fd);
				return EXIT_CONFLICT;
			}
		}
	}

	close(fd);
	return EXIT_CLEAN;
}

static int read_client_id_from_pidfile(const char *pidfile, uint8_t *cid, size_t cap)
{
	char pidbuf[32], path[64], cmdbuf[1024];
	int fd;
	ssize_t n;
	long pid;
	char *end = NULL;

	if (!pidfile || !pidfile[0])
		return 0;
	fd = open(pidfile, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return 0;
	n = read(fd, pidbuf, sizeof(pidbuf) - 1);
	close(fd);
	if (n <= 0)
		return 0;
	pidbuf[n] = '\0';
	pid = strtol(pidbuf, &end, 10);
	if (pid <= 1)
		return 0;

	snprintf(path, sizeof(path), "/proc/%ld/cmdline", pid);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return 0;
	n = read(fd, cmdbuf, sizeof(cmdbuf));
	close(fd);
	if (n <= 0)
		return 0;
	return parse_client_id_from_cmdline(cmdbuf, (size_t)n, cid, cap);
}

static int cmd_decline(int argc, char **argv)
{
	const char *iface, *ip_str, *srv_str;
	uint8_t own_mac[6], cid[DHCP_MAX_CID_LEN], frame[512];
	size_t cid_len = 0, frame_len;
	struct in_addr target_ip, server_ip;
	struct sockaddr_ll sll;
	int ifindex = 0, fd;
	uint32_t xid;

	if (argc < 5)
		return EXIT_ERROR;
	iface = argv[2];
	ip_str = argv[3];
	srv_str = argv[4];

	if (inet_pton(AF_INET, ip_str, &target_ip) != 1 || target_ip.s_addr == 0)
		return EXIT_ERROR;
	if (inet_pton(AF_INET, srv_str, &server_ip) != 1 || server_ip.s_addr == 0)
		return EXIT_ERROR;
	if (get_iface_mac_and_index(iface, own_mac, &ifindex) < 0)
		return EXIT_ERROR;

	if (argc >= 6 && argv[5][0] != '\0') {
		if (argv[5][0] == '/') {
			int n = read_client_id_from_pidfile(argv[5], cid, sizeof(cid));

			if (n > 0)
				cid_len = (size_t)n;
		} else {
			int n = decode_hex_bytes(argv[5], cid, sizeof(cid));

			if (n > 0)
				cid_len = (size_t)n;
		}
	}

	xid = (uint32_t)(monotonic_ms() ^ ((uint32_t)getpid() << 16) ^ ntohl(target_ip.s_addr));
	frame_len = build_dhcp_decline_frame(frame, sizeof(frame), own_mac,
					     target_ip.s_addr, server_ip.s_addr,
					     cid_len ? cid : NULL, cid_len, xid);
	if (frame_len == 0)
		return EXIT_ERROR;

	fd = socket(AF_PACKET, SOCK_RAW | SOCK_CLOEXEC, htons(ETH_P_IP));
	if (fd < 0)
		return EXIT_ERROR;

	memset(&sll, 0, sizeof(sll));
	sll.sll_family = AF_PACKET;
	sll.sll_protocol = htons(ETH_P_IP);
	sll.sll_ifindex = ifindex;
	sll.sll_halen = 6;
	memset(sll.sll_addr, 0xff, 6);

	if (sendto(fd, frame, frame_len, 0, (struct sockaddr *)&sll, sizeof(sll)) < 0) {
		close(fd);
		return EXIT_ERROR;
	}
	close(fd);
	return EXIT_CLEAN;
}

int main(int argc, char **argv)
{
	if (argc < 2)
		return EXIT_ERROR;
	if (strcmp(argv[1], "probe") == 0)
		return cmd_probe(argc, argv);
	if (strcmp(argv[1], "decline") == 0)
		return cmd_decline(argc, argv);
	return EXIT_ERROR;
}

#endif /* UDHCPC_ARP_GUARD_TEST */
