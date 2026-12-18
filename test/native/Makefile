CXX ?= g++
CXXFLAGS ?= -std=c++17 -O1 -g -Wall -Wextra -Werror -I../../src
OUT ?= build

all: $(OUT)/test_core $(OUT)/tapsight-sim

$(OUT):
	mkdir -p $(OUT)

$(OUT)/test_core: test_core.cpp ../../src/tapsight_core.cpp ../../src/tapsight_core.h | $(OUT)
	$(CXX) $(CXXFLAGS) -fsanitize=address,undefined -o $@ test_core.cpp ../../src/tapsight_core.cpp

$(OUT)/tapsight-sim: sim.cpp ../../src/tapsight_core.cpp ../../src/tapsight_core.h | $(OUT)
	$(CXX) $(CXXFLAGS) -o $@ sim.cpp ../../src/tapsight_core.cpp

test: $(OUT)/test_core
	./$(OUT)/test_core

sim: $(OUT)/tapsight-sim

clean:
	rm -rf $(OUT)

.PHONY: all test sim clean
