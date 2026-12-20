// Built with GCC 14: gcc -std=c23 -O2 -shared-libgcc gcc14.c -Wl,--no-as-needed -lgcc_s. Needs GCC_14.0.0.
#include <stdio.h>
int main(int argc, char **argv) {
    volatile _BitInt(256) a = argc * 1000003;
    volatile _BitInt(256) b = argc + 6;
    printf("%d\n", (int)(a / b));
    return 0;
}
