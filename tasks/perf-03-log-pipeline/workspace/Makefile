CXX := g++
CXXFLAGS := -O3 -std=c++20 -Wall -Wextra

all: logagg

logagg: main.cpp parser.cpp aggregator.cpp parser.hpp aggregator.hpp
	$(CXX) $(CXXFLAGS) main.cpp parser.cpp aggregator.cpp -o logagg

test: logagg
	./logagg data/smoke.log 1700000000 1700000100 | diff -u data/smoke_expected.txt -

clean:
	rm -f logagg
