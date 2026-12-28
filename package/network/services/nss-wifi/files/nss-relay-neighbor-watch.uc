#!/usr/bin/ucode
// SPDX-License-Identifier: GPL-2.0-only
import * as fs from 'fs';
import * as ubus from 'ubus';
import * as rtnl from 'rtnl';
import * as uloop from 'uloop';
import { create } from './nss-neighbor-state.uc';

const check_only = index(ARGV, '--check') >= 0;
const lock = check_only ? null : fs.open('/var/run/nss-neighbor.lock', 'ae');
if (!check_only && (!lock || !lock.lock('xn'))) exit(0);
uloop.init();
let bus, planned = [];
function disconnect() { bus?.disconnect(); bus = null; }
function connect() { bus ??= ubus.connect(null, 2); return bus; }
function list_objects() {
	let b = connect();
	let res = b?.list();
	if (res == null) {
		disconnect();
		b = connect();
		res = b?.list();
	}
	return res;
}
function call_status(object) {
	let b = connect();
	let res = b?.call(object, 'control', { command: 'STATUS' });
	if (res == null && ubus.error() != 'Object not found') {
		disconnect();
		b = connect();
		res = b?.call(object, 'control', { command: 'STATUS' });
	}
	return res?.result;
}
function dump(cmd) { return rtnl.request(cmd, rtnl.const.NLM_F_DUMP, { family: 2 }); }
const watcher = create({
	ready: () => trim(fs.readfile('/sys/module/ath11k/parameters/nss_offload') ?? '') == '1' &&
		trim(fs.readfile('/sys/module/qca_nss_drv/parameters/core0_ready') ?? '') == '1',
	objects: () => list_objects(),
	status: object => call_status(object),
	tables: () => ({ routes: dump(rtnl.const.RTM_GETROUTE),
		addresses: dump(rtnl.const.RTM_GETADDR), neighbors: dump(rtnl.const.RTM_GETNEIGH) }),
	link: iface => ({ index: +(fs.readfile(`/sys/class/net/${iface}/ifindex`) ?? 0),
		up: trim(fs.readfile(`/sys/class/net/${iface}/carrier`) ?? '') == '1',
		mac: trim(fs.readfile(`/sys/class/net/${iface}/address`) ?? '') }),
	now: () => int(fs.readfile('/proc/uptime')),
	refresh: iface => {
		if (check_only) { push(planned, iface); return 0; }
		return system(['/usr/lib/nss-relay-neighbor', iface]);
	},
});
if (check_only) {
	let valid = watcher.pass();
	disconnect();
	printf('%J\n', { valid, planned });
	exit(valid ? 0 : 1);
}
let warned = false, pending_fast = false, timer;
function schedule_soon() {
	if (!pending_fast) {
		pending_fast = true;
		timer.set(250);
	}
}
timer = uloop.timer(1, () => {
	pending_fast = false;
	let ok = false;
	try {
		if (!watcher.pass()) die('incomplete ubus or rtnetlink snapshot');
		warned = false;
		ok = true;
	} catch (e) {
		disconnect();
		if (!warned) warn(`NSS neighbor observation failed: ${e}\n`);
		warned = true;
	}
	if (!pending_fast)
		timer.set(ok ? 30000 : 5000);
});
// Event-driven link/addr/route listener with 250 ms debounce and 30 s fallback.
const listener = rtnl.listener(event => {
	let msg = event.msg;
	if ((event.cmd == rtnl.const.RTM_NEWLINK || event.cmd == rtnl.const.RTM_DELLINK) && msg?.dev)
		watcher.link_event(msg.dev, msg.flags, event.cmd == rtnl.const.RTM_DELLINK);
	schedule_soon();
}, [
	rtnl.const.RTM_NEWLINK, rtnl.const.RTM_DELLINK,
	rtnl.const.RTM_NEWADDR, rtnl.const.RTM_DELADDR,
	rtnl.const.RTM_NEWROUTE, rtnl.const.RTM_DELROUTE,
], [
	rtnl.const.RTNLGRP_LINK,
	rtnl.const.RTNLGRP_IPV4_IFADDR,
	rtnl.const.RTNLGRP_IPV4_ROUTE,
]);
if (!listener) die('Unable to observe link transitions\n');
const signals = [uloop.signal('TERM', () => uloop.end()), uloop.signal('INT', () => uloop.end())];
uloop.run();
disconnect();
