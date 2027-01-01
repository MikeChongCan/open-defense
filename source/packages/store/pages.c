// Keyset reads on the daemon's connection. No offsets, dynamic SQL or retained cursors.
#include <sqlite3.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

extern sqlite3 *od_store_database(void);

static int label(sqlite3_stmt *stmt, int column, uint8_t *out, size_t size)
{
    const unsigned char *s = sqlite3_column_text(stmt, column);
    int n = sqlite3_column_bytes(stmt, column);
    if (!s || n < 0 || (size_t)n > size || memchr(s, 0, n)) return -1;
    if (n) memcpy(out, s, n);
    return n;
}

static bool identity(sqlite3_stmt *stmt, uint64_t *id, uint64_t *time)
{
    int64_t key = sqlite3_column_int64(stmt, 0);
    int64_t at = sqlite3_column_int64(stmt, 1);
    if (key < 1 || at < 0) return false;
    *id = (uint64_t)key;
    *time = (uint64_t)at;
    return true;
}

int32_t od_store_session(uint64_t before, uint64_t *id, uint64_t *time, int32_t *agent,
                         int32_t *containment, int32_t *state, uint8_t *project, size_t size)
{
    sqlite3 *db = od_store_database();
    if (!db || before > INT64_MAX) return -1;
    sqlite3_stmt *stmt = NULL;
    const char *sql = "SELECT id,started_at,agent,containment,"
        " CASE WHEN ended_at IS NULL THEN 0 WHEN exit_code IS NULL THEN 1"
        " WHEN exit_code=0 THEN 2 ELSE 3 END,project"
        " FROM session WHERE id<=?1 ORDER BY id DESC LIMIT 1";
    int n = -1;
    if (sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK &&
        sqlite3_bind_int64(stmt, 1, before ? (int64_t)before - 1 : INT64_MAX) == SQLITE_OK) {
        int step = sqlite3_step(stmt);
        if (step == SQLITE_DONE) n = -2;
        if (step == SQLITE_ROW && identity(stmt, id, time)) {
            *agent = sqlite3_column_int(stmt, 2);
            *containment = sqlite3_column_int(stmt, 3);
            *state = sqlite3_column_int(stmt, 4);
            n = label(stmt, 5, project, size);
        }
    }
    return sqlite3_finalize(stmt) == SQLITE_OK ? n : -1;
}

int32_t od_store_event(uint64_t session, uint64_t before, int32_t filter, uint64_t *id,
                       uint64_t *time, int32_t *decision, int32_t *source,
                       uint8_t *host, size_t size, uint8_t *method, size_t capacity)
{
    sqlite3 *db = od_store_database();
    if (!db || !session || session > INT64_MAX || before > INT64_MAX ||
        filter < 0 || filter > 2 || !capacity) return -1;
    sqlite3_stmt *stmt = NULL;
#define EVENTS "SELECT id,recorded_at,allowed,source,host,method FROM fact WHERE session_id=?1 AND id<=?2 "
#define ORDER " ORDER BY id DESC LIMIT 1"
    static const char *sql[] = {
        EVENTS ORDER,
        EVENTS "AND allowed=0" ORDER,
        EVENTS "AND (source=0 OR host='' OR method='')" ORDER
    };
    int n = -1;
    if (sqlite3_prepare_v2(db, sql[filter], -1, &stmt, NULL) == SQLITE_OK &&
        sqlite3_bind_int64(stmt, 1, (int64_t)session) == SQLITE_OK &&
        sqlite3_bind_int64(stmt, 2, before ? (int64_t)before - 1 : INT64_MAX) == SQLITE_OK) {
        int step = sqlite3_step(stmt);
        if (step == SQLITE_DONE) n = -2;
        if (step == SQLITE_ROW && identity(stmt, id, time)) {
            *decision = sqlite3_column_int(stmt, 2);
            *source = sqlite3_column_int(stmt, 3);
            int m = label(stmt, 5, method, capacity - 1);
            if (m >= 0) {
                method[m] = 0;
                n = label(stmt, 4, host, size);
            }
        }
    }
    return sqlite3_finalize(stmt) == SQLITE_OK ? n : -1;
}
