// Measurement-only SQLite JSONB history baseline, for generated valid fixtures.
// Usage: sqlite_native NEW_DB docs|history OFF|NORMAL|FULL_FULLFSYNC BATCH < rows
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static sqlite3 *db;

static void check(int ok, const char *where) {
    if (!ok) {
        fprintf(stderr, "%s: %s\n", where, db ? sqlite3_errmsg(db) : "invalid input");
        exit(1);
    }
}

static void sql(const char *s) {
    check(sqlite3_exec(db, s, NULL, NULL, NULL) == SQLITE_OK, s);
}

static int scalar(const char *s) {
    sqlite3_stmt *stmt = NULL;
    check(sqlite3_prepare_v2(db, s, -1, &stmt, NULL) == SQLITE_OK, s);
    check(sqlite3_step(stmt) == SQLITE_ROW, s);
    int val = sqlite3_column_int(stmt, 0);
    check(sqlite3_finalize(stmt) == SQLITE_OK, s);
    return val;
}

static long long footprint(const char *file) {
    const char *suffix[] = {"", "-wal", "-shm"};
    long long total = 0;
    for (int i = 0; i < 3; i++) {
        char *name = sqlite3_mprintf("%s%s", file, suffix[i]);
        struct stat st;
        check(name != NULL, "filename");
        if (!stat(name, &st)) total += st.st_size;
        sqlite3_free(name);
    }
    return total;
}

static double seconds(void) {
    struct timespec t;
    check(clock_gettime(CLOCK_MONOTONIC, &t) == 0, "monotonic clock");
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

int main(int argc, char **argv) {
    if (argc != 5 || access(argv[1], F_OK) == 0) return 2;
    int history = !strcmp(argv[2], "history");
    int batch = atoi(argv[4]);
    if ((!history && strcmp(argv[2], "docs")) || batch < 1) return 2;
    check(sqlite3_open(argv[1], &db) == SQLITE_OK, "open");
    sql("PRAGMA journal_mode=WAL;");
    if (!strcmp(argv[3], "FULL_FULLFSYNC")) sql("PRAGMA synchronous=FULL; PRAGMA fullfsync=ON;");
    else if (!strcmp(argv[3], "NORMAL")) sql("PRAGMA synchronous=NORMAL; PRAGMA fullfsync=OFF;");
    else if (!strcmp(argv[3], "OFF")) sql("PRAGMA synchronous=OFF; PRAGMA fullfsync=OFF;");
    else return 2;

    check(scalar("SELECT journal_mode='wal' FROM pragma_journal_mode") == 1, "WAL");
    int sync = scalar("PRAGMA synchronous");
    int full = scalar("PRAGMA fullfsync");
    int checkpoint = scalar("PRAGMA checkpoint_fullfsync");
    sql("CREATE TABLE doc_history(rev INTEGER PRIMARY KEY,id TEXT NOT NULL,"
        "deleted INTEGER NOT NULL,doc BLOB);"
        "CREATE INDEX idx_doc_history_id_rev ON doc_history(id,rev);");
    const char *stmt_sql = history
        ? "INSERT INTO doc_history VALUES(?1,json_extract(?2,'$.id'),"
          "json_extract(?2,'$.op')='delete',jsonb_extract(?2,'$.doc'))"
        : "INSERT INTO doc_history VALUES(?1,json_extract(?2,'$.id'),0,jsonb(?2))";
    sqlite3_stmt *insert = NULL;
    check(sqlite3_prepare_v2(db, stmt_sql, -1, &insert, NULL) == SQLITE_OK, "prepare");
    char *line = NULL;
    size_t cap = 0;
    int rev = 0;
    ssize_t len;
    double start = seconds();
    while ((len = getline(&line, &cap, stdin)) >= 0) {
        if (len && line[len-1] == '\n') len--;
        if (!len || len > 16777216) return 2;
        if (rev % batch == 0) sql("BEGIN");
        check(sqlite3_bind_int(insert, 1, ++rev) == SQLITE_OK, "revision");
        check(sqlite3_bind_text(insert, 2, line, (int)len, SQLITE_STATIC) == SQLITE_OK, "JSON");
        check(sqlite3_step(insert) == SQLITE_DONE, "insert");
        check(sqlite3_reset(insert) == SQLITE_OK, "reset");
        check(sqlite3_clear_bindings(insert) == SQLITE_OK, "unbind");
        if (rev % batch == 0) sql("COMMIT");
    }
    check(!ferror(stdin), "input");
    if (rev % batch) sql("COMMIT");
    double elapsed = seconds() - start;
    free(line);
    check(sqlite3_finalize(insert) == SQLITE_OK, "finalize");
    long long active = footprint(argv[1]);
    check(sqlite3_close(db) == SQLITE_OK, "close");
    db = NULL;
    printf("{\"rows\":%d,\"write_s\":%.9f,\"sqlite\":\"%s\",\"active\":%lld,"
           "\"closed\":%lld,\"journal_mode\":\"wal\",\"synchronous\":%d,"
           "\"fullfsync\":%d,\"checkpoint_fullfsync\":%d}\n", rev, elapsed,
           sqlite3_libversion(), active, footprint(argv[1]), sync, full, checkpoint);
    return 0;
}
