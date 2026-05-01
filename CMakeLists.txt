cmake_minimum_required(VERSION 3.10)
project(rk_collector C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wall -Wextra -pthread")

# Find required libraries
find_package(PkgConfig REQUIRED)
pkg_check_modules(LWS REQUIRED libwebsockets)
pkg_check_modules(ALSA REQUIRED alsa)
# MPP: auto-detect unless explicitly set via -DHAVE_MPP=ON/OFF
if(NOT DEFINED HAVE_MPP OR HAVE_MPP)
    pkg_check_modules(MPP rockchip_mpp)
endif()

# Include directories
include_directories(src/rk_collector)
include_directories(${LWS_INCLUDE_DIRS})
include_directories(${ALSA_INCLUDE_DIRS})
if(MPP_FOUND)
    include_directories(${MPP_INCLUDE_DIRS} ${MPP_INCLUDE_DIRS}/rockchip)
    message(STATUS "MPP found: ${MPP_VERSION} — hardware encoding enabled")
else()
    message(STATUS "MPP not found — software fallback (no hardware encoding)")
endif()

# Source files
set(SOURCES
    src/rk_collector/main.c
    src/rk_collector/config.c
    src/rk_collector/protocol.c
    src/rk_collector/ws_queue.c
    src/rk_collector/video_capture.c
    src/rk_collector/audio_capture.c
    src/rk_collector/ws_client.c
    src/rk_collector/mpp_encoder.c
)

add_executable(rk_collector ${SOURCES})
target_link_libraries(rk_collector ${LWS_LIBRARIES} ${ALSA_LIBRARIES} pthread m)
if(MPP_FOUND)
    target_link_libraries(rk_collector ${MPP_LIBRARIES})
    target_compile_definitions(rk_collector PRIVATE HAVE_MPP)
endif()

# Install
install(TARGETS rk_collector DESTINATION bin)
