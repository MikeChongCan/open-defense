// Stop the real store code with SIGKILL during its first start.
#include <signal.h>
#include <sqlite3.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static const char *stage;

static int crash_exec(sqlite3 *db, const char *sql, int (*row)(void *, int, char **, char **),
                      void *data, char **error)
{
    int schema = strncmp(sql, "CREATE TABLE revision", 21) == 0;
    if (schema && strcmp(stage, "before") == 0) kill(getpid(), SIGKILL);
    // Write the changed pages early, so that a journal and a partial file remain.
    if (schema && strcmp(stage, "spilled") == 0)
        sqlite3_exec(db, "PRAGMA cache_size=1; PRAGMA cache_spill=1;", NULL, NULL, NULL);
    int result = sqlite3_exec(db, sql, row, data, error);
    if (schema && strcmp(stage, "spilled") == 0) {
        sqlite3_exec(db, "CREATE TABLE filler(data BLOB) STRICT;"
                         "INSERT INTO filler VALUES(randomblob(200000));", NULL, NULL, NULL);
        sqlite3_db_cacheflush(db);
    }
    if (schema && strcmp(stage, "complete") != 0) kill(getpid(), SIGKILL);
    return result;
}

static int crash_rename(int from, const char *old, int to, const char *name, unsigned flags)
{
    if (strcmp(stage, "complete") == 0) kill(getpid(), SIGKILL);
    return renameatx_np(from, old, to, name, flags);
}

#define sqlite3_exec crash_exec
#define renameatx_np crash_rename
#include "../../source/packages/store/store.c"

int main(int argc, char **argv)
{
    if (argc != 3) return 2;
    stage = argv[1];
    bool ok = od_store_open((const uint8_t *)argv[2], strlen(argv[2]));
    od_store_close();
    return ok ? 0 : 1;
}
