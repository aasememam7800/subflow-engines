# Media Player Engine native core. libmpv is loaded dynamically at
# runtime, so building needs no libmpv headers or import library. — سراج
cmake_minimum_required(VERSION 3.20)
project(sardoon_player CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(sardoon_player SHARED src/player.cpp)
target_include_directories(sardoon_player PUBLIC include)
if(UNIX AND NOT APPLE)
  target_link_libraries(sardoon_player PRIVATE dl)
endif()

enable_testing()
add_executable(test_player_native tests/test_player_native.cpp src/player.cpp)
target_include_directories(test_player_native PRIVATE include)
target_compile_definitions(test_player_native PRIVATE SP_TEST_FAKE)
if(UNIX AND NOT APPLE)
  target_link_libraries(test_player_native PRIVATE dl)
endif()
add_test(NAME player_native COMMAND test_player_native)
