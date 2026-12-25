cmake_minimum_required(VERSION 3.7)

project(pt2-clone)

find_package(SDL2 REQUIRED)
if(NOT DEFINED CMAKE_RUNTIME_OUTPUT_DIRECTORY)
	set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${pt2-clone_SOURCE_DIR}/release/other/")
endif()

if((CMAKE_CXX_COMPILER_ID MATCHES "Clang") OR (CMAKE_CXX_COMPILER_ID MATCHES "GNU"))
	add_compile_options(-O3)
	add_compile_options(-ffast-math)
endif()

file(GLOB pt2-clone_SRC
	"${pt2-clone_SOURCE_DIR}/src/*.c"
	"${pt2-clone_SOURCE_DIR}/src/modloaders/*.c"
	"${pt2-clone_SOURCE_DIR}/src/smploaders/*.c"
	"${pt2-clone_SOURCE_DIR}/src/gfx/*.c"
)

option(PT2_MCP_API "Build the local JSON API used by the MCP server (POSIX only)" OFF)
if(PT2_MCP_API)
	file(GLOB pt2-api_SRC "${pt2-clone_SOURCE_DIR}/src/api/*.c" "${pt2-clone_SOURCE_DIR}/src/api/third_party/*.c")
	set_source_files_properties(${pt2-api_SRC} PROPERTIES COMPILE_OPTIONS "-fno-fast-math")
	add_definitions(-DPT2_MCP_API -DCJSON_NESTING_LIMIT=16)
endif()

add_executable(pt2-clone ${pt2-clone_SRC} ${pt2-api_SRC})
target_include_directories(pt2-clone SYSTEM PRIVATE ${SDL2_INCLUDE_DIRS})

if("${SDL2_LIBRARIES}" STREQUAL "")
	message(WARNING "SDL2_LIBRARIES wasn't set, manually setting to SDL2::SDL2")
	set(SDL2_LIBRARIES "SDL2::SDL2")
endif()

target_link_libraries(pt2-clone PRIVATE m ${SDL2_LIBRARIES})
install(TARGETS pt2-clone RUNTIME DESTINATION bin)
