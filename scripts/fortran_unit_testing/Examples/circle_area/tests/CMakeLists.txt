cmake_minimum_required(VERSION 3.14)

list(APPEND CMAKE_MODULE_PATH ${CIME_CMAKE_MODULE_DIRECTORY})
include(CIME_initial_setup)

project(circle_area_tests Fortran C)

include(CIME_utils)

add_subdirectory(../src circle)

add_subdirectory(CTest)

add_subdirectory(pFUnit)
