# Copyright (C) 2014 OpenWrt.org
# Licensed under the GNU General Public License v2. See /LICENSE.

include $(TOPDIR)/rules.mk

PKG_NAME:=sqm-scripts
PKG_SOURCE_VERSION:=20ba92639546075d8e39346dcb88a3cdfe8ee903
PKG_VERSION:=1.7.2
PKG_RELEASE:=5
PKG_FLAGS:=nonshared
PKG_CONFIG_DEPENDS:=CONFIG_PACKAGE_kmod-qca-nss-drv-qdisc
PKG_SOURCE_PROTO:=git
PKG_SOURCE_URL:=https://github.com/tohojo/sqm-scripts
PKG_MIRROR_HASH:=578f7cbf5268a9f7e1689fd6365c11d8d9baebf46773237f46393088d792d8ce
PKG_MAINTAINER:=Toke Høiland-Jørgensen <toke@toke.dk>
PKG_LICENSE:=GPL-2.0-only

include $(INCLUDE_DIR)/package.mk

define Package/sqm-scripts
  SECTION:=net
  CATEGORY:=Base system
  DEPENDS:=+tc +ip +kmod-ifb +!PACKAGE_kmod-qca-nss-drv-qdisc:kmod-sched-cake +!PACKAGE_kmod-qca-nss-drv-qdisc:iptables +!PACKAGE_kmod-qca-nss-drv-qdisc:iptables-mod-ipopt
  TITLE:=SQM Scripts (QoS)
  PKGARCH:=all
endef

define Package/sqm-scripts/description
 A set of scripts that does simple SQM configuration.
endef

define Package/sqm-scripts/conffiles
/etc/config/sqm
/etc/sqm/sqm.conf
endef

define Package/sqm-scripts/install
	$(MAKE) -C $(PKG_BUILD_DIR) DESTDIR=$(1) PLATFORM=openwrt install
endef

$(eval $(call BuildPackage,sqm-scripts))
