cmake_minimum_required(VERSION 3.10)
project(rk_collector C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wall -Wextra -pthread")

# Find required libraries
find_package(PkgConfig REQUIRED)
pkg_check_modules(LWS REQUIRED libwebsockets)

# Include directories
include_directories(src/rk_collector)
include_directories(${LWS_INCLUDE_DIRS})

# Source files
set(SOURCES
    src/rk_collector/main.c
    src/rk_collector/config.c
    src/rk_collector/protocol.c
    src/rk_collector/ws_queue.c
    src/rk_collector/ffmpeg_capture.c
    src/rk_collector/ws_client.c
)

add_executable(rk_collector ${SOURCES})
target_link_libraries(rk_collector ${LWS_LIBRARIES} pthread m)

# Install
install(TARGETS rk_collector DESTINATION bin)
