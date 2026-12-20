// Built with GCC 14 (Debian 13): g++ -std=c++20 -O2 cxxabi.cpp. Needs CXXABI_1.3.15, GLIBCXX_3.4.31.
#include <cstdio>
#include <format>
#include <stdexcept>
#include <string>
// noexcept + a throwing call: GCC 14 emits __cxa_call_terminate (CXXABI_1.3.15)
static void risky(int n) { if (n > 99) throw std::runtime_error("big"); }
static std::string greet(int n) noexcept { risky(n); return std::format("hello {}", n); }
int main(int argc, char**) { std::puts(greet(argc).c_str()); }
