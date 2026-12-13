TARGET := macosx:clang:latest:13.0
ARCHS = arm64
include ../config/production.mk
include $(THEOS)/makefiles/common.mk

TOOL_NAME = launchservicesd

launchservicesd_FILES = main.m
# This loader is deliberately plain C despite the historical .m suffix.  The
# on-device Procursus toolchain is currently clang 16 while some prepared
# devices carry only the macOS 15.4 SDK.  That SDK's module map requires a
# newer clang feature (`found_incompatible_headers__check_search_paths`), so
# importing the umbrella Darwin/MachO modules fails before this tiny loader is
# compiled.  Use ordinary SDK headers and keep implicit modules disabled.
launchservicesd_USE_MODULES = 0
launchservicesd_CFLAGS = -fobjc-arc
launchservicesd_CODESIGN_FLAGS = -Sentitlements.plist
launchservicesd_INSTALL_PATH = /usr/macOS/bin

include $(THEOS_MAKE_PATH)/tool.mk
