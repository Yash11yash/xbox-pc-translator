cmake_minimum_required(VERSION 3.22)
project(XboxPcShims LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "Xbox Series X|S shims must be built for 64-bit x64.")
endif()

add_library(xbox_common INTERFACE)
target_include_directories(xbox_common INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/common)

add_library(d3d12_xs SHARED
    d3d12_xs/d3d12_xs.cpp
    d3d12_xs/d3d12_xs.def
)
target_link_libraries(d3d12_xs PRIVATE xbox_common dxgi)

add_library(xgameruntime SHARED
    xgameruntime/xgameruntime.cpp
    xgameruntime/xgameruntime.def
)
target_link_libraries(xgameruntime PRIVATE xbox_common)
