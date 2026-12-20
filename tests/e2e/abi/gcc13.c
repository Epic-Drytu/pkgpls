// Built with GCC 14: gcc -O2 -shared-libgcc gcc13.c -Wl,--no-as-needed -lgcc_s. Needs GCC_13.0.0.
#include <stdio.h>
int main(int argc, char **argv) {
    volatile _Float16 h = (_Float16)(argc * 1.5f);
    volatile __bf16 b = (__bf16)(argc * 2.5f);
    printf("%g %g\n", (double)(float)h, (double)(float)b);
    return 0;
}
