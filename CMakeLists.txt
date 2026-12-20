# ESP-IDF component. Arduino and PlatformIO users ignore this file.
idf_component_register(
  SRCS "src/tapsight_core.cpp"
  INCLUDE_DIRS "src"
  REQUIRES driver esp_timer)

if(CONFIG_TAPSIGHT_ENABLE)
  target_compile_definitions(${COMPONENT_LIB} PUBLIC TAPSIGHT_ENABLE)
endif()
