# Runs tapsight_lvgl.h against a real LVGL on the computer:
#   make LVGL=/path/to/lvgl test
# (CI clones LVGL v9.2.2 and v8.3.11 next to it; SWAP=1 tests LVGL 8's
# LV_COLOR_16_SWAP.)
LVGL ?= lvgl
CC ?= gcc
CXX ?= g++
DEPTH ?= 16
OUT ?= build/$(DEPTH)
SWAP ?= 0
DEFS = -DARDUINO=10819 -DLV_CONF_SKIP -DLV_COLOR_DEPTH=$(DEPTH) -DLV_COLOR_16_SWAP=$(SWAP) -DLV_MEM_SIZE=262144U -DLV_USE_LOG=0 -DTAPSIGHT_ENABLE
CFLAGS = -O1 -g $(DEFS) -I$(LVGL)
CXXFLAGS = -std=c++17 -O1 -g -Wall -Wextra $(DEFS) -I$(LVGL) -Istub -I../../src

LV_SRC := $(shell find $(LVGL)/src -name '*.c' 2>/dev/null)
LV_OBJ := $(patsubst $(LVGL)/%.c,$(OUT)/lv/%.o,$(LV_SRC))

$(OUT)/lv/%.o: $(LVGL)/%.c
	@mkdir -p $(dir $@)
	@$(CC) $(CFLAGS) -c $< -o $@

$(OUT)/liblvgl.a: $(LV_OBJ)
	@ar rcs $@ $^

$(OUT)/test_lvgl: test_lvgl.cpp ../../src/tapsight_core.cpp ../../src/tapsight_lvgl.h ../../src/tapsight.h ../../src/tapsight_pixels.h $(OUT)/liblvgl.a
	$(CXX) $(CXXFLAGS) -o $@ test_lvgl.cpp ../../src/tapsight_core.cpp $(OUT)/liblvgl.a -lm

test: $(OUT)/test_lvgl
	$(OUT)/test_lvgl

clean:
	rm -rf $(OUT)

.PHONY: test clean
