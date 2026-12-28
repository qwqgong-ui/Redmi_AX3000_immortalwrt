#!/bin/sh

ax3000_apply_wireless_latency_defaults() {
	local rev band path ifaces iface_sec cur_rssi changed=0

	AX3000_WIRELESS_APPLIED=0

	[ "$(cat /tmp/sysinfo/board_name 2>/dev/null)" = "redmi,ax3000" ] || return 0
	rev="$(uci -q get system.@system[0].ax3000_latency_rev)"
	[ "$rev" = "3" ] && return 0
	[ "$(uci -q get wireless.radio0)" = "wifi-device" ] || return 0

	band="$(uci -q get wireless.radio0.band)"
	path="$(uci -q get wireless.radio0.path)"
	case "$band:$path" in
		5g:*|*:platform/soc@0/b00a040.wifi) return 0 ;;
		2g:*|*:platform/soc@0/c000000.wifi) ;;
		*) return 0 ;;
	esac

	if [ "$rev" = "1" ] || [ "$rev" = "2" ]; then
		if [ "$rev" = "1" ] && \
		   [ "$(uci -q get wireless.radio0.he_spr_sr_control)" = "0" ] && \
		   [ -z "$(uci -q get wireless.radio0.he_spr_non_srg_obss_pd_max_offset)" ]; then
			uci -q set wireless.radio0.he_spr_non_srg_obss_pd_max_offset='20'
			changed=1
		fi
		cur_rssi="$(uci -q get wireless.radio0.rssi_ignore_probe_request)"
		if [ -z "$cur_rssi" ] || [ "$cur_rssi" = "0" ]; then
			uci -q set wireless.radio0.rssi_ignore_probe_request='-78'
			changed=1
		fi
		if [ "$changed" = "1" ]; then
			uci -q commit wireless
			AX3000_WIRELESS_APPLIED=1
		fi
		uci -q set system.@system[0].ax3000_latency_rev='3'
		uci -q commit system
		return 0
	fi

	uci -q set wireless.radio0.he_twt_responder='0'
	uci -q set wireless.radio0.he_spr_sr_control='0'
	uci -q set wireless.radio0.he_spr_non_srg_obss_pd_max_offset='20'
	uci -q set wireless.radio0.rts='2347'
	uci -q set wireless.radio0.tx_queue_data2_burst='1.0'
	uci -q set wireless.radio0.cell_density='1'
	cur_rssi="$(uci -q get wireless.radio0.rssi_ignore_probe_request)"
	if [ -z "$cur_rssi" ] || [ "$cur_rssi" = "0" ]; then
		uci -q set wireless.radio0.rssi_ignore_probe_request='-78'
	fi
	uci -q del_list wireless.radio0.hostapd_options='tx_queue_data2_burst=2.0'

	ifaces="$(uci -q show wireless 2>/dev/null | sed -n "s/^wireless\.\([^.=]*\)\.device=['\"]\?radio0['\"]\?$/\1/p")"
	for iface_sec in $ifaces; do
		[ "$(uci -q get "wireless.${iface_sec}")" = "wifi-iface" ] || continue
		[ "$(uci -q get "wireless.${iface_sec}.mode")" = "ap" ] || continue
		uci -q set "wireless.${iface_sec}.uapsd_advertisement_enabled=0"
	done

	uci -q commit wireless
	uci -q set system.@system[0].ax3000_latency_rev='3'
	uci -q commit system
	AX3000_WIRELESS_APPLIED=1
	return 0
}
