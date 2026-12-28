# The third CAN node of `run.py canshare`, for an RP2040 (a Raspberry Pi Pico). It runs from RAM, so the flash of the Pico is not written.
#   PICO_SDK_PATH=... cmake -B build -DPICO_BOARD=pico && cmake --build build
# Hold BOOTSEL while plugging the Pico in and copy build/thirdnode.uf2 to it. Without BOOTSEL its old program is back.
cmake_minimum_required(VERSION 3.13)
include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)
project(thirdnode C CXX ASM)
set(CMAKE_CXX_STANDARD 17)
pico_sdk_init()
include(FetchContent)
# can2040, a CAN controller in software by Kevin O'Connor (GPL-3.0), fetched and not kept here
FetchContent_Declare(can2040 GIT_REPOSITORY https://github.com/KevinOConnor/can2040 GIT_TAG 90515f53ce89442f1bcc3033aae222e9eb77818c)
FetchContent_GetProperties(can2040)
if(NOT can2040_POPULATED)
  FetchContent_Populate(can2040)
endif()
add_executable(thirdnode node.cpp ${can2040_SOURCE_DIR}/src/can2040.c)
target_include_directories(thirdnode PRIVATE ../escbench ${can2040_SOURCE_DIR}/src ${PICO_SDK_PATH}/src/rp2_common/cmsis/stub/CMSIS/Device/RP2040/Include)
target_compile_options(thirdnode PRIVATE -O2 -Wall)
target_link_libraries(thirdnode pico_stdlib pico_multicore hardware_pio hardware_irq pico_util cmsis_core)
pico_enable_stdio_usb(thirdnode 1)
pico_enable_stdio_uart(thirdnode 0)
pico_set_binary_type(thirdnode no_flash)
pico_add_extra_outputs(thirdnode)
