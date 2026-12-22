// Warm read-only handle for B3 and B6. Synthetic ASCII IDs only. Output is
// consumed and verified outside the query timer by run_native.py.
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static sqlite3 *db;

static void check(int ok) {
    if (!ok) {
        fprintf(stderr, "sqlite read failed: %s\n", db ? sqlite3_errmsg(db) : "open");
        exit(1);
    }
}

static long long nanos(void) {
    struct timespec t;
    check(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    long long t = nanos();
    check(sqlite3_open_v2(argv[1], &db, SQLITE_OPEN_READONLY, NULL) == SQLITE_OK);
    // Materialize the schema and establish a read transaction. No data scan.
    check(sqlite3_exec(db, "BEGIN; SELECT name FROM sqlite_schema LIMIT 1;",
                       NULL, NULL, NULL) == SQLITE_OK);
    printf("%lld\n", nanos() - t);

    sqlite3_stmt *stmt = NULL;
    check(sqlite3_prepare_v2(db,
        "SELECT rev,json(doc) FROM doc_history WHERE id=?1 ORDER BY rev DESC LIMIT 1",
        -1, &stmt, NULL) == SQLITE_OK);
    char id[128];
    while (fgets(id, sizeof id, stdin)) {
        id[strcspn(id, "\n")] = '\0';
        t = nanos();
        check(sqlite3_bind_text(stmt, 1, id, -1, SQLITE_STATIC) == SQLITE_OK);
        int rc = sqlite3_step(stmt);
        check(rc == SQLITE_ROW || rc == SQLITE_DONE);
        int rev = rc == SQLITE_ROW ? sqlite3_column_int(stmt, 0) : 0;
        const char *doc = rev ? (const char *)sqlite3_column_text(stmt, 1) : "null";
        check(doc != NULL);
        long long ns = nanos() - t;
        printf("[%lld,%d,%s]\n", ns, rev, doc);
        check(sqlite3_reset(stmt) == SQLITE_OK);
        check(sqlite3_clear_bindings(stmt) == SQLITE_OK);
    }
    check(!ferror(stdin));
    check(sqlite3_finalize(stmt) == SQLITE_OK);
    check(sqlite3_close(db) == SQLITE_OK);
    return 0;
}
