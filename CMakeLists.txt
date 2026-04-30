cmake_minimum_required(VERSION 3.10)
project(parrot-collector C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wall -Wextra -pthread")

# Find required libraries
find_package(PkgConfig REQUIRED)
pkg_check_modules(LWS REQUIRED libwebsockets)
pkg_check_modules(ALSA REQUIRED alsa)

# Include directories
include_directories(src/pi_collector)
include_directories(${LWS_INCLUDE_DIRS})
include_directories(${ALSA_INCLUDE_DIRS})

# Source files
set(SOURCES
    src/pi_collector/main.c
    src/pi_collector/config.c
    src/pi_collector/protocol.c
    src/pi_collector/ws_queue.c
    src/pi_collector/video_capture.c
    src/pi_collector/audio_capture.c
    src/pi_collector/ws_client.c
)

add_executable(pi_collector ${SOURCES})
target_link_libraries(pi_collector ${LWS_LIBRARIES} ${ALSA_LIBRARIES} pthread m)

# Install
install(TARGETS pi_collector DESTINATION bin)
