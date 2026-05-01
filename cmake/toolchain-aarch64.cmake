# CMake toolchain file for cross-compiling on Ubuntu x86_64 → aarch64 (RK3568)
#
# Prerequisites:
#   sudo dpkg --add-architecture arm64
#   sudo apt install gcc-aarch64-linux-gnu crossbuild-essential-arm64 \
#                    libwebsockets-dev:arm64 libasound2-dev:arm64
#
# Usage:
#   cmake -DCMAKE_TOOLCHAIN_FILE=cmake/toolchain-aarch64.cmake ..

set(CMAKE_SYSTEM_NAME      Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)

# Cross-compiler
set(CMAKE_C_COMPILER   aarch64-linux-gnu-gcc)
set(CMAKE_CXX_COMPILER aarch64-linux-gnu-g++)
set(CMAKE_AR           aarch64-linux-gnu-ar)
set(CMAKE_STRIP        aarch64-linux-gnu-strip)

# Ubuntu multiarch sysroot
set(SYSROOT /usr/aarch64-linux-gnu)
set(CMAKE_SYSROOT       ${SYSROOT})
set(CMAKE_FIND_ROOT_PATH ${SYSROOT})

# Search libraries and headers only in sysroot; programs on host
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)

# pkg-config: point at arm64 packages
set(ENV{PKG_CONFIG_DIR}         "")
set(ENV{PKG_CONFIG_LIBDIR}      "${SYSROOT}/lib/pkgconfig:${SYSROOT}/lib/aarch64-linux-gnu/pkgconfig:/usr/lib/aarch64-linux-gnu/pkgconfig")
set(ENV{PKG_CONFIG_SYSROOT_DIR} "${SYSROOT}")

# Disable MPP for cross builds unless CROSS_MPP_SYSROOT is set
# (librockchip-mpp-dev has no standard Ubuntu arm64 package; copy from device)
if(NOT DEFINED CROSS_MPP_SYSROOT)
    message(STATUS "Cross-compile: MPP disabled (set -DCROSS_MPP_SYSROOT=/path/to/rk-sysroot to enable)")
    set(HAVE_MPP OFF CACHE BOOL "MPP disabled in cross build" FORCE)
endif()
