CXX ?= g++
CXXFLAGS ?= -O3 -std=c++20 -Wall -Wextra

all: router

router: main.cpp router.cpp router.hpp
	$(CXX) $(CXXFLAGS) -o router main.cpp router.cpp

clean:
	rm -f router
