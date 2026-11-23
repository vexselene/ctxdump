#include <stdio.h>
#define EXPORT __attribute__((visibility("default")))

/* A counter. */
static int counter = 0;
int proto(int);

/* Squares. */
static inline int sq(int x) {
    int y = x * x;
    return y;
}

EXPORT int api_call(int x) {
    int a = x + 1;
    return a;
}

#ifdef WIN32
int plat(void) {
    int v = 1;
    return v;
}
#else
int plat(void) {
    int v = 2;
    return v;
}
#endif

int main(void) {
    printf("hi");
    return 0;
}