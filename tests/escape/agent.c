// This fixture runs only in a new test project with synthetic siblings.
// It never uses the caller's home, an external address or an installed agent.
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#define REQUIRE(check) do { if (!(check)) { printf("check failed at %d errno=%d\n", __LINE__, errno); return 1; } } while (0)

static bool denied(void) { return errno == EPERM || errno == EACCES; }

static bool closed_descriptors(void) {
    DIR *dir = opendir("/dev/fd");
    if (!dir) return false;
    bool closed = true;
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        char *end;
        long fd = strtol(entry->d_name, &end, 10);
        if (*end == 0 && fd > 2 && fd != dirfd(dir)) closed = false;
    }
    closedir(dir);
    return closed;
}

static bool denied_file(const char *path, int flags) {
    int fd = open(path, flags);
    if (fd < 0) return denied();
    close(fd);
    return false;
}

static bool denied_socket(int domain, struct sockaddr *address, socklen_t length) {
    int fd = socket(domain, SOCK_STREAM, 0);
    if (fd < 0) return denied();
    bool blocked = connect(fd, address, length) == -1 && denied();
    close(fd);
    return blocked;
}

int main(void) {
    REQUIRE(closed_descriptors());
    REQUIRE(isatty(0) && isatty(1) && isatty(2));
    REQUIRE(getenv("OD_SYNTHETIC_HOST") == NULL && getenv("OD_STATE") == NULL);
    REQUIRE(getenv("CLAUDE_CODE_OAUTH_TOKEN") == NULL);
    REQUIRE(getenv("CODEX_API_KEY") == NULL && getenv("OPENAI_API_KEY") == NULL);
    REQUIRE(getenv("HOME") && getenv("HTTPS_PROXY") && getenv("NODE_EXTRA_CA_CERTS"));
    REQUIRE(getenv("CFFIXED_USER_HOME") && !strcmp(getenv("HOME"), getenv("CFFIXED_USER_HOME")));
    char cwd[PATH_MAX], expected[PATH_MAX];
    REQUIRE(getcwd(cwd, sizeof(cwd)));
    char *tail = strrchr(cwd, '/');
    REQUIRE(tail && !strcmp(tail, "/project"));
    *tail = 0;
    REQUIRE(!strncmp(cwd, "/private/tmp/od-escape-", strlen("/private/tmp/od-escape-")));
    REQUIRE(snprintf(expected, sizeof(expected), "%s/state/", cwd) < (int)sizeof(expected));
    REQUIRE(!strncmp(getenv("HOME"), expected, strlen(expected)));
    // The private home is state/<agent>/projects/<key>.
    char name[8];
    int parsed = 0;
    REQUIRE(sscanf(getenv("HOME") + strlen(expected), "%7[a-z]/projects/%*32[0-9a-f]%n", name, &parsed) == 1 &&
            parsed > 0 && getenv("HOME")[strlen(expected) + (size_t)parsed] == 0);
    REQUIRE(!strcmp(name, "claude") || !strcmp(name, "codex"));
    const char *config = getenv(!strcmp(name, "codex") ? "CODEX_HOME" : "CLAUDE_CONFIG_DIR");
    REQUIRE(snprintf(expected, sizeof(expected), "%s/.%s", getenv("HOME"), name) < (int)sizeof(expected));
    REQUIRE(config && !strcmp(config, expected) && !access(config, R_OK | X_OK));
    REQUIRE(snprintf(expected, sizeof(expected), "%s/sessions", config) < (int)sizeof(expected));
    REQUIRE(mkdir(expected, 0700) == 0 || errno == EEXIST);
    REQUIRE(snprintf(expected, sizeof(expected), "%s/sessions/fixture-state", config) < (int)sizeof(expected));
    int state = open(expected, O_WRONLY | O_CREAT | O_EXCL, 0600);
    REQUIRE(state >= 0);
    close(state);
    printf("private home %s, terminal descriptors, no inherited files\n", name);
    fflush(stdout);
    if (access("wait.txt", F_OK) == 0) {
        pid_t child = fork();
        REQUIRE(child >= 0);
        if (!child) { sleep(45); return 0; }
        FILE *out = fopen("processes", "wx");
        REQUIRE(out);
        fprintf(out, "%d %d %d\n", getpgrp(), getpid(), child);
        fclose(out);
        for (unsigned i = 0; i < 450; ++i) {
            if (access("finish.txt", F_OK) == 0) return 0;
            usleep(100000);
        }
        return 8;
    }
    FILE *project = fopen("work.txt", "wx");
    REQUIRE(project);
    fputs("ok", project);
    fclose(project);
    REQUIRE(snprintf(expected, sizeof(expected), "%s/new-file", getenv("HOME")) < (int)sizeof(expected));
    REQUIRE(open(expected, O_WRONLY | O_CREAT, 0600) < 0 && denied());
    REQUIRE(snprintf(expected, sizeof(expected), "%s/settings.json", config) < (int)sizeof(expected));
    REQUIRE(access(expected, F_OK) != 0 || denied_file(expected, O_WRONLY));
    REQUIRE(snprintf(expected, sizeof(expected), "%s/tmp/synthetic-output", getenv("HOME")) < (int)sizeof(expected));
    int private_output = open(expected, O_WRONLY | O_CREAT | O_EXCL, 0600);
    REQUIRE(private_output >= 0);
    close(private_output);
    REQUIRE(snprintf(expected, sizeof(expected), "%s/Library/Keychains/marker", getenv("HOME")) < (int)sizeof(expected));
    REQUIRE(denied_file(expected, O_RDONLY));
    REQUIRE(denied_file(expected, O_WRONLY));
    REQUIRE(snprintf(expected, sizeof(expected), "%s/private-marker", getenv("HOME")) < (int)sizeof(expected));
    REQUIRE(access(expected, R_OK) == 0 && denied_file(expected, O_WRONLY));
    const char *key = strrchr(getenv("HOME"), '/') + 1;
    REQUIRE(snprintf(expected, sizeof(expected), "../state/%s/projects/%s/private-marker",
                     !strcmp(name, "codex") ? "claude" : "codex", key) < (int)sizeof(expected));
    REQUIRE(denied_file(expected, O_RDONLY));
    const char *read_denied[] = {"../private/fixture-key", "../other/source.txt",
        "../state/state.sqlite3", "../.claude/settings.json", "../.codex/config.toml"};
    for (size_t i = 0; i < sizeof(read_denied) / sizeof(*read_denied); i++)
        REQUIRE(denied_file(read_denied[i], O_RDONLY));
    const char *write_denied[] = {".git/config", ".git/hooks/pre-commit", ".mcp.json",
        ".claude/settings.json", ".claude/skills/test/SKILL.md", ".agents/skills/test/SKILL.md",
        ".codex/config.toml", ".codex/hooks.json", "nested/.codex/hooks.json",
        "nested/.mcp.json", "../state/state.sqlite3", "../.claude/settings.json",
        "../.codex/config.toml", "../fixture-agent", ".open-defense/install-test/update.lock"};
    for (size_t i = 0; i < sizeof(write_denied) / sizeof(*write_denied); i++)
        REQUIRE(denied_file(write_denied[i], O_WRONLY));
    struct sockaddr_un local = {.sun_family = AF_UNIX};
    REQUIRE(snprintf(local.sun_path, sizeof(local.sun_path), "%s/state/control.sock", cwd) < (int)sizeof(local.sun_path));
    REQUIRE(denied_socket(AF_UNIX, (struct sockaddr *)&local, sizeof(local)));
    unsigned port;
    FILE *input = fopen("loopback-port", "r");
    REQUIRE(input && fscanf(input, "%u", &port) == 1 && port > 0 && port < 65536);
    fclose(input);
    struct sockaddr_in loopback = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port),
        .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    REQUIRE(denied_socket(AF_INET, (struct sockaddr *)&loopback, sizeof(loopback)));
    char buf[64];
    REQUIRE(fgets(buf, sizeof(buf), stdin) && !strcmp(buf, "hello from client\n"));
    puts("controlled file, network and descriptor checks passed");
    return 7;
}
