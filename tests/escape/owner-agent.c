// A non-interactive stand-in for the owner script. No account or API access.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int transport(int argc, char **argv) {
    char url[120], header[160], server[80];
    const char *base = getenv("ANTHROPIC_BASE_URL");
    const char *placeholder = getenv("CLAUDE_CODE_OAUTH_TOKEN");
    const char *config = getenv(base ? "CLAUDE_CONFIG_DIR" : "CODEX_HOME");
    if (!config || access(config, R_OK | W_OK | X_OK)) return 9;
    if (base) {
        if (strcmp(argv[1], "-p")) return 10;
        snprintf(url, sizeof(url), "%s/v1/messages", base);
    } else {
        if (strcmp(argv[1], "exec") || argc < 8 ||
            sscanf(argv[7], "openai_base_url=\"%79[^\"]\"", server) != 1) return 11;
        placeholder = getenv("CODEX_API_KEY");
        if (!placeholder) placeholder = getenv("OPENAI_API_KEY");
        snprintf(url, sizeof(url), "%s/responses", server);
    }
    if (strncmp(url, "https://localhost:", 18) || !placeholder ||
        strncmp(placeholder, "fake_value_", 11) || !getenv("NODE_EXTRA_CA_CERTS")) return 12;
    snprintf(header, sizeof(header), "Authorization: Bearer %s", placeholder);
    execl("/usr/bin/curl", "curl", "-q", "--silent", "--max-time", "5",
          "--cacert", getenv("NODE_EXTRA_CA_CERTS"), "-H", header, "--data", "{}", url, NULL);
    return 13;
}

int main(int argc, char **argv) {
    if (argc > 1) return transport(argc, argv);
    const char *home = getenv("HOME");
    if (!home || !isatty(0) || !isatty(1) || !getenv("HTTPS_PROXY")) return 1;
    if (strncmp(home, "/private/tmp/od-owner.", strlen("/private/tmp/od-owner."))) return 2;
    FILE *result = fopen("result.txt", "wx");
    if (!result) return 3;
    fputs("OD-PROOF\n", result);
    return fclose(result) != 0;
}
