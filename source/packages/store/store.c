#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <sqlite3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static sqlite3 *db;

static const char schema[] =
    "CREATE TABLE revision(id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL CHECK(value>=0)) STRICT;"
    "INSERT INTO revision VALUES(1,0);"
    "CREATE TABLE policy(agent INTEGER PRIMARY KEY CHECK(agent IN (1,2)),"
    "mode INTEGER NOT NULL CHECK(mode IN (0,1))) STRICT;"
    "INSERT INTO policy VALUES(1,1),(2,1);"
    "CREATE TABLE session(id INTEGER PRIMARY KEY, agent INTEGER NOT NULL REFERENCES policy(agent),"
    "started_at INTEGER NOT NULL, ended_at INTEGER, exit_code INTEGER) STRICT;"
    "CREATE TABLE fact(id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES session(id),"
    "kind INTEGER NOT NULL CHECK(kind IN (1,2,3)), allowed INTEGER NOT NULL CHECK(allowed IN (0,1)),"
    "recorded_at INTEGER NOT NULL) STRICT;"
    "PRAGMA user_version=1;";

static bool exec_sql(const char *sql)
{
    return sqlite3_exec(db, sql, NULL, NULL, NULL) == SQLITE_OK;
}

static int64_t scalar(const char *sql, int inputs, int64_t first)
{
    sqlite3_stmt *stmt = NULL;
    int64_t value = -1;
    if (sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK &&
        (!inputs || sqlite3_bind_int64(stmt, 1, first) == SQLITE_OK) &&
        sqlite3_step(stmt) == SQLITE_ROW &&
        sqlite3_column_type(stmt, 0) == SQLITE_INTEGER) {
        value = sqlite3_column_int64(stmt, 0);
        if (sqlite3_step(stmt) != SQLITE_DONE) {
            value = -1;
        }
    }
    return sqlite3_finalize(stmt) == SQLITE_OK ? value : -1;
}

static bool write_row(const char *sql, int count, const int64_t *values)
{
    sqlite3_stmt *stmt = NULL;
    bool ok = sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK;
    for (int i = 0; ok && i < count; ++i) {
        ok = sqlite3_bind_int64(stmt, i + 1, values[i]) == SQLITE_OK;
    }
    ok = ok && sqlite3_step(stmt) == SQLITE_DONE && sqlite3_changes(db) == 1;
    return sqlite3_finalize(stmt) == SQLITE_OK && ok;
}

static bool private_file(const struct stat *st)
{
    return S_ISREG(st->st_mode) && st->st_uid == geteuid() && st->st_nlink == 1 &&
           (st->st_mode & 07777) == 0600;
}

static bool check_sidecars(int dir, const char *name, bool fresh)
{
    const char *suffixes[] = {"-journal", "-wal", "-shm"};
    for (size_t i = 0; i < sizeof(suffixes) / sizeof(suffixes[0]); ++i) {
        char filename[NAME_MAX + 1];
        struct stat st;
        int len = snprintf(filename, sizeof(filename), "%s%s", name, suffixes[i]);
        if (len < 0 || (size_t)len >= sizeof(filename)) {
            return false;
        }
        if (fstatat(dir, filename, &st, AT_SYMLINK_NOFOLLOW) == 0) {
            // Only a rollback journal can exist after interruption.
            if (fresh || i != 0 || !private_file(&st)) {
                return false;
            }
        } else if (errno != ENOENT) {
            return false;
        }
    }
    return true;
}

// The exclusive startup transaction either adds every field and index, or none.
// Old records contain no proof of a successful sandbox start or of the target.
static bool metadata(void)
{
    int64_t version = scalar("PRAGMA user_version", 0, 0);
    if (version == 1 && !exec_sql(
        "ALTER TABLE session ADD COLUMN project TEXT NOT NULL DEFAULT '';"
        "ALTER TABLE session ADD COLUMN containment INTEGER NOT NULL DEFAULT -1 CHECK(containment BETWEEN -1 AND 1);"
        "ALTER TABLE fact ADD COLUMN host TEXT NOT NULL DEFAULT '';"
        "ALTER TABLE fact ADD COLUMN method TEXT NOT NULL DEFAULT '';"
        "ALTER TABLE fact ADD COLUMN source INTEGER NOT NULL DEFAULT 0 CHECK(source BETWEEN 0 AND 2);"
        "CREATE INDEX by_session ON fact(session_id,id);"
        "CREATE INDEX denied ON fact(session_id,id) WHERE allowed=0;"
        "CREATE INDEX gaps ON fact(session_id,id) WHERE source=0 OR host='' OR method='';"
        "PRAGMA user_version=2;")) return false;
    return (version == 1 || version == 2) &&
           exec_sql("SELECT project,containment FROM session LIMIT 0;"
                    "SELECT host,method,source FROM fact LIMIT 0;");
}

// The page reader uses the same single-writer connection.
sqlite3 *od_store_database(void) { return db; }

void od_store_close(void)
{
    if (db != NULL) {
        sqlite3_close(db);
        db = NULL;
    }
}

static bool open_file(const char *filename)
{
    // Use the rollback journal for crash recovery and sync the full commit on macOS.
    return sqlite3_open_v2(filename, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOFOLLOW, NULL) == SQLITE_OK &&
           sqlite3_db_config(db, SQLITE_DBCONFIG_DEFENSIVE, 1, NULL) == SQLITE_OK &&
           exec_sql("PRAGMA trusted_schema=OFF; PRAGMA locking_mode=EXCLUSIVE; PRAGMA journal_mode=DELETE;"
                    "PRAGMA foreign_keys=ON; PRAGMA synchronous=EXTRA; PRAGMA fullfsync=ON; BEGIN EXCLUSIVE;");
}

// Build a new database under another name. The real name appears only after the
// schema is on disk. So a file with the real name is never an unfinished start,
// and a leftover with the other name never holds a decision.
static bool create(int dir, const char *folder, const char *name)
{
    char stage[NAME_MAX + 1], journal[NAME_MAX + 1], filename[PATH_MAX];
    int len = snprintf(journal, sizeof(journal), "%s.new-journal", name);
    int full = snprintf(filename, sizeof(filename), "%s/%s.new", folder, name);
    if (len < 0 || (size_t)len >= sizeof(journal) || full < 0 || (size_t)full >= sizeof(filename)) {
        return false;
    }
    snprintf(stage, sizeof(stage), "%s.new", name);
    if ((unlinkat(dir, stage, 0) != 0 && errno != ENOENT) ||
        (unlinkat(dir, journal, 0) != 0 && errno != ENOENT)) {
        return false;
    }
    int fd = openat(dir, stage, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0 || close(fd) != 0) {
        return false;
    }
    bool ok = open_file(filename) && exec_sql(schema) && exec_sql("COMMIT;");
    ok = sqlite3_close(db) == SQLITE_OK && ok;
    db = NULL;
    return ok && renameatx_np(dir, stage, dir, name, RENAME_EXCL) == 0 && fcntl(dir, F_FULLFSYNC) == 0;
}

static bool invalid;

// True if the last open found a database that is empty, damaged or from another version.
bool od_store_invalid(void)
{
    return invalid;
}

bool od_store_open(const uint8_t *path, size_t len)
{
    invalid = false;
    if (db != NULL || len == 0 || len >= PATH_MAX || path[0] != '/' ||
        memchr(path, '\0', len) != NULL) {
        return false;
    }
    char parent[PATH_MAX];
    memcpy(parent, path, len);
    parent[len] = '\0';
    char *name = strrchr(parent, '/');
    *name++ = '\0';
    if (parent[0] == '\0' || name[0] == '\0' ||
        strcmp(name, ".") == 0 || strcmp(name, "..") == 0) {
        return false;
    }

    int dir = open(parent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    char folder[PATH_MAX], filename[PATH_MAX];
    bool ready = dir >= 0 && fstat(dir, &st) == 0 && st.st_uid == geteuid() &&
                 (st.st_mode & 07777) == 0700 &&
                 fcntl(dir, F_GETPATH, folder) == 0;
    if (ready) {
        bool fresh = fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) != 0;
        ready = (!fresh || errno == ENOENT) && check_sidecars(dir, name, fresh) &&
                (!fresh || create(dir, folder, name)) &&
                fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) == 0 && private_file(&st);
        int size = snprintf(filename, sizeof(filename), "%s/%s", folder, name);
        ready = ready && size > 0 && (size_t)size < sizeof(filename);
    }
    if (dir >= 0) {
        close(dir);
    }
    if (!ready) {
        return false;
    }

    // Check the size first. SQLite would delete the journal of an empty file.
    invalid = st.st_size == 0;
    bool ok = !invalid && open_file(filename) &&
              metadata() &&
              scalar("SELECT value FROM revision WHERE id=1", 0, 0) >= 0 &&
              scalar("SELECT count(*) FROM policy WHERE agent IN (1,2) AND mode IN (0,1)", 0, 0) == 2 &&
              exec_sql("UPDATE session SET ended_at=unixepoch() WHERE ended_at IS NULL; COMMIT;");
    if (!ok) {
        invalid = true;
        od_store_close();
    }
    return ok;
}

int32_t od_store_policy(int32_t agent)
{
    if (db == NULL || (agent != 1 && agent != 2)) {
        return -1;
    }
    int64_t mode = scalar("SELECT mode FROM policy WHERE agent=?1", 1, agent);
    return mode == 0 || mode == 1 ? (int32_t)mode : -1;
}

int64_t od_store_revision(void)
{
    return db == NULL ? -1 : scalar("SELECT value FROM revision WHERE id=1", 0, 0);
}

bool od_store_confirm(int32_t agent, int32_t mode, int64_t expected)
{
    if (db == NULL || (agent != 1 && agent != 2) || (mode != 0 && mode != 1) ||
        expected < 0 || expected == INT64_MAX || !exec_sql("BEGIN IMMEDIATE;")) {
        return false;
    }
    if (write_row("UPDATE revision SET value=value+1 WHERE id=1 AND value=?1", 1, (int64_t[]){expected}) &&
        write_row("UPDATE policy SET mode=?2 WHERE agent=?1", 2, (int64_t[]){agent, mode}) &&
        exec_sql("COMMIT;")) {
        return true;
    }
    if (!sqlite3_get_autocommit(db) && !exec_sql("ROLLBACK;")) {
        od_store_close();
    }
    return false;
}

int64_t od_store_begin(int32_t agent, const uint8_t *project, size_t n, bool plain)
{
    if (!db || (agent != 1 && agent != 2) || n > 130) return -1;
    sqlite3_stmt *stmt = NULL;
    bool ok = sqlite3_prepare_v2(db, "INSERT INTO session(agent,started_at,project,containment)"
                                " VALUES(?1,unixepoch(),?2,?3)", -1, &stmt, NULL) == SQLITE_OK &&
              sqlite3_bind_int(stmt, 1, agent) == SQLITE_OK &&
              sqlite3_bind_text(stmt, 2, n ? (const char *)project : "", (int)n, SQLITE_STATIC) == SQLITE_OK &&
              sqlite3_bind_int(stmt, 3, plain ? 0 : -1) == SQLITE_OK &&
              sqlite3_step(stmt) == SQLITE_DONE && sqlite3_changes(db) == 1;
    return sqlite3_finalize(stmt) == SQLITE_OK && ok ? sqlite3_last_insert_rowid(db) : -1;
}

bool od_store_started(int64_t session)
{
    return db && session > 0 &&
           write_row("UPDATE session SET containment=1 WHERE id=?1 AND containment=-1 AND ended_at IS NULL",
                     1, &session);
}

bool od_store_fact(int64_t session, int32_t kind, bool allowed, const uint8_t *host, size_t n,
                   const uint8_t *method, size_t m)
{
    if (!db || session <= 0 || kind < 1 || kind > 3 || n > 253 || m > 12) return false;
    sqlite3_stmt *stmt = NULL;
    const char *sql = "INSERT INTO fact(session_id,kind,allowed,recorded_at,host,method,source)"
                      " SELECT id,?2,?3,unixepoch(),?4,?5,1 FROM session"
                      " WHERE id=?1 AND ended_at IS NULL AND containment=1";
    bool ok = sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK &&
              sqlite3_bind_int64(stmt, 1, session) == SQLITE_OK &&
              sqlite3_bind_int(stmt, 2, kind) == SQLITE_OK &&
              sqlite3_bind_int(stmt, 3, allowed) == SQLITE_OK &&
              sqlite3_bind_text(stmt, 4, n ? (const char *)host : "", (int)n, SQLITE_STATIC) == SQLITE_OK &&
              sqlite3_bind_text(stmt, 5, m ? (const char *)method : "", (int)m, SQLITE_STATIC) == SQLITE_OK &&
              sqlite3_step(stmt) == SQLITE_DONE && sqlite3_changes(db) == 1;
    return sqlite3_finalize(stmt) == SQLITE_OK && ok;
}

bool od_store_end_session(int64_t session, int32_t code)
{
    return db && session > 0 && code >= -1 && code <= 255 &&
           write_row("UPDATE session SET ended_at=unixepoch(), exit_code=nullif(?2,-1)"
                     " WHERE id=?1 AND ended_at IS NULL", 2, (int64_t[]){session, code});
}
