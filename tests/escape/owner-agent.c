// A non-interactive stand-in for the owner script. No account or API access.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    const char *home = getenv("HOME");
    if (!home || !isatty(0) || !isatty(1) || !getenv("HTTPS_PROXY")) return 1;
    if (strncmp(home, "/private/tmp/od-owner.", strlen("/private/tmp/od-owner."))) return 2;
    FILE *result = fopen("result.txt", "wx");
    if (!result) return 3;
    fputs("OD-PROOF\n", result);
    return fclose(result) != 0;
}
