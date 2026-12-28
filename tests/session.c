/* Run in an empty temporary directory. */
#include "blooddb.h"

#include <assert.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>

static void *hammer(void *raw);

static uint8_t output[8192];

static uint64_t open_handle(const char *path) {
    memset(output, 0, sizeof output);
    uint64_t rc = blooddb_open((const uint8_t *)path, strlen(path), 1, output, sizeof output - 1);
    if (blood_last_trap_code() || rc >> 32) {
        fprintf(stderr, "open %s failed %llu trap %d %.180s\n",
                path, (unsigned long long)rc, blood_last_trap_code(), (const char *)output);
        assert(0);
    }
    assert((uint32_t)rc != 0);
    return (uint32_t)rc;
}

static uint32_t run_in(uint64_t handle, const char *args, const uint8_t *input, size_t input_len,
                       unsigned expected) {
    memset(output, 0, sizeof output);
    uint64_t rc = blooddb_handle_exec(handle, (const uint8_t *)args, strlen(args), input, input_len,
                                      output, sizeof output - 1);
    if (blood_last_trap_code() || rc >> 32 != expected) {
        fprintf(stderr, "handle %llu command %s returned %llu trap %d output %.180s\n",
                (unsigned long long)handle, args, (unsigned long long)rc,
                blood_last_trap_code(), (const char *)output);
        assert(0);
    }
    return (uint32_t)rc;
}

static uint32_t run(uint64_t handle, const char *args, unsigned expected) {
    return run_in(handle, args, NULL, 0, expected);
}

static void expect(uint64_t handle, const char *args, unsigned status, const char *part) {
    run(handle, args, status);
    assert(strstr((const char *)output, part));
}

static const char *cli = "./blooddb";

static int cli_run(const char *args) {
    char cmd[1024];
    if (snprintf(cmd, sizeof cmd, "%s %s", cli, args) >= (int)sizeof cmd) return -1;
    return system(cmd);
}

int main(int argc, char **argv) {
    if (argc > 1) cli = argv[1];
    assert(blood_thread_enter() == 0);

    uint64_t bad = blooddb_open(NULL, 0, 1, output, sizeof output);
    assert(bad >> 32 == 2);
    bad = blooddb_open((const uint8_t *)"", 0, 1, output, sizeof output);
    assert(bad >> 32 == 2);
    assert(blooddb_handle_exec(0, (const uint8_t *)"[\"get\",\"s.bdb\",\"k\"]", 18, NULL, 0,
                               output, sizeof output) >> 32 == 2);
    assert(blooddb_close(0, output, sizeof output) >> 32 == 2);

    uint64_t h = open_handle("session.bdb");
    expect(h, "[\"init\",\"session.bdb\"]", 0, "\"latest_rev\":0");
    expect(h, "[\"put\",\"session.bdb\",\"task\",\"{\\\"n\\\":1}\"]", 0, "\"rev\":1");
    expect(h, "[\"get\",\"session.bdb\",\"task\",\"--raw\"]", 0, "{\"n\":1}");
    expect(h, "[\"snapshot\",\"session.bdb\",\"create\",\"base\"]", 0, "\"rev\":1");
    expect(h, "[\"branch\",\"session.bdb\",\"create\",\"work\"]", 0, "\"name\":\"work\"");
    expect(h, "[\"put\",\"session.bdb\",\"task\",\"{\\\"n\\\":2}\",\"--branch\",\"work\"]", 0, "\"rev\":2");
    expect(h, "[\"get\",\"session.bdb\",\"task\",\"--raw\"]", 0, "{\"n\":1}");
    expect(h, "[\"get\",\"session.bdb\",\"task\",\"--raw\",\"--branch\",\"work\"]", 0, "{\"n\":2}");
    expect(h, "[\"get\",\"session.bdb\",\"task\",\"--snapshot\",\"base\"]", 0, "1");
    expect(h, "[\"get\",\"session.bdb\",\"missing\"]", 3, "ERR_NOT_FOUND");
    expect(h, "[\"get\",\"other.bdb\",\"task\"]", 2, "ERR_INVALID_ARG");

    expect(h, "[\"review\",\"session.bdb\",\"work\"]", 0, "\"verdict\":\"CLEAN\"");
    expect(h, "[\"merge\",\"session.bdb\",\"work\",\"--only\",\"task\",\"--preview\"]", 0, "\"changes\":1");
    expect(h, "[\"bisect\",\"session.bdb\",\"--branch\",\"work\",\"--text\",\"needle\","
              "\"--expect\",\"task\",\"--top\",\"1\"]", 0, "\"passing\":false");
    assert(cli_run("--durability buffered put session.bdb task '{\"n\":9}'") == 0);
    expect(h, "[\"get\",\"session.bdb\",\"task\",\"--raw\"]", 0, "{\"n\":9}");

    uint64_t other = open_handle("session.bdb");
    expect(other, "[\"put\",\"session.bdb\",\"task\",\"{\\\"n\\\":10}\"]", 0, "\"rev\":4");
    expect(h, "[\"get\",\"session.bdb\",\"task\",\"--raw\"]", 0, "{\"n\":10}");
    assert(blooddb_close(other, output, sizeof output) == 0);

    expect(h, "[\"init\",\"memory.bdb\",\"--memory\"]", 2, "ERR_INVALID_ARG");
    uint64_t mem = open_handle("memory.bdb");
    expect(mem, "[\"init\",\"memory.bdb\",\"--memory\"]", 0, "\"latest_rev\":0");
    const float vec[] = {0.25f, -0.5f, 0.25f, 0.5f};
    memset(output, 0, sizeof output);
    uint64_t rc = blooddb_handle_exec(mem,
        (const uint8_t *)"[\"vector\",\"memory.bdb\",\"put\",\"v\",\"--f32le\"]",
        strlen("[\"vector\",\"memory.bdb\",\"put\",\"v\",\"--f32le\"]"),
        (const uint8_t *)vec, sizeof vec, output, sizeof output - 1);
    assert(rc >> 32 == 0);
    expect(mem, "[\"vector\",\"memory.bdb\",\"search\",\"--id\",\"v\"]", 0, "\"score\":1");
    expect(mem, "[\"edge\",\"memory.bdb\",\"add\",\"v\",\"ref\",\"w\"]", 0, "\"rev\":2");
    expect(mem, "[\"edge\",\"memory.bdb\",\"list\",\"w\",\"--incoming\"]", 0, "\"from\":\"v\"");
    expect(mem, "[\"verify\",\"memory.bdb\"]", 0, "\"ok\":true");
    expect(mem, "[\"put\",\"memory.bdb\",\"v\",\"{\\\"s\\\":\\\"seed\\\",\\\"n\\\":3}\"]", 0, "\"rev\":3");
    expect(mem, "[\"put\",\"memory.bdb\",\"w\",\"{\\\"n\\\":4}\"]", 0, "\"rev\":4");
    expect(mem, "[\"context\",\"memory.bdb\",\"--text\",\"seed\",\"--where\",\"n?\",\"--explain\"]",
           0, "\"hop\":1");
    expect(mem, "[\"context\",\"memory.bdb\",\"--text\",\"seed\",\"--where\",\"n==3\"]",
           2, "ERR_INVALID_ARG");
    expect(mem, "[\"vector\",\"memory.bdb\",\"search\",\"--id\",\"v\",\"--where\",\"n=3\","
           "\"--rev\",\"3\",\"--explain\"]", 0, "\"cosine\":1");
    expect(mem, "[\"verify\",\"memory.bdb\"]", 0, "\"latest_rev\":4");
    expect(mem, "[\"blame\",\"memory.bdb\",\"v\"]", 0, "\"field\":\"n\",\"rev\":3,\"commit\":3");
    assert(blooddb_close(mem, output, sizeof output) == 0);

    assert(unlink("session.bdb") == 0);
    run(h, "[\"get\",\"session.bdb\",\"task\"]", 1);
    assert(blooddb_close(h, output, sizeof output) == 0);
    assert(blooddb_close(h, output, sizeof output) >> 32 == 2);
    assert(blooddb_handle_exec(h, (const uint8_t *)"[\"get\",\"session.bdb\",\"task\"]", 27, NULL, 0,
                               output, sizeof output) >> 32 == 2);

    uint64_t replaced = open_handle("replace.bdb");
    expect(replaced, "[\"init\",\"replace.bdb\"]", 0, "\"latest_rev\":0");
    expect(replaced, "[\"put\",\"replace.bdb\",\"k\",\"{\\\"n\\\":1}\"]", 0, "\"rev\":1");
    assert(cli_run("dump replace.bdb --output replace.bdb.arc") == 0);
    assert(unlink("replace.bdb") == 0);
    assert(cli_run("load replace.bdb replace.bdb.arc") == 0);
    expect(replaced, "[\"put\",\"replace.bdb\",\"k\",\"{\\\"n\\\":2}\"]", 0, "\"rev\":2");
    expect(replaced, "[\"get\",\"replace.bdb\",\"k\",\"--raw\"]", 0, "{\"n\":2}");
    assert(blooddb_close(replaced, output, sizeof output) == 0);

    uint64_t stale = open_handle("reuse.bdb");
    expect(stale, "[\"init\",\"reuse.bdb\"]", 0, "\"latest_rev\":0");
    expect(stale, "[\"put\",\"reuse.bdb\",\"k\",\"{\\\"n\\\":1}\"]", 0, "\"rev\":1");
    assert(blooddb_close(stale, output, sizeof output) == 0);
    uint64_t reused = open_handle("reuse.bdb");
    assert(reused != stale);
    assert(blooddb_handle_exec(stale, (const uint8_t *)"[\"get\",\"reuse.bdb\",\"k\"]", 24, NULL, 0,
                               output, sizeof output) >> 32 == 2);
    expect(reused, "[\"get\",\"reuse.bdb\",\"k\",\"--raw\"]", 0, "{\"n\":1}");

    pthread_t threads[4];
    for (int i = 0; i < 4; i++) {
        assert(pthread_create(&threads[i], NULL, hammer, (void *)(uintptr_t)reused) == 0);
    }
    assert(blooddb_close(reused, output, sizeof output) == 0);
    for (int i = 0; i < 4; i++) assert(pthread_join(threads[i], NULL) == 0);
    assert(blooddb_handle_exec(reused, (const uint8_t *)"[\"get\",\"reuse.bdb\",\"k\"]", 24, NULL, 0,
                               output, sizeof output) >> 32 == 2);

    uint64_t stdin_h = open_handle("stdin.bdb");
    expect(stdin_h, "[\"init\",\"stdin.bdb\"]", 0, "\"latest_rev\":0");
    int held = open("stdin.bdb", O_RDWR);
    assert(held >= 0);
    assert(flock(held, LOCK_EX) == 0);
    run_in(stdin_h, "[\"put\",\"stdin.bdb\",\"k\",\"--type\",\"text\",\"--stdin\"]",
           (const uint8_t *)"PREV", 4, 1);
    assert(strstr((const char *)output, "ERR_IO"));
    assert(flock(held, LOCK_UN) == 0);
    assert(close(held) == 0);
    run_in(stdin_h, "[\"put\",\"stdin.bdb\",\"k\",\"--type\",\"text\",\"--stdin\"]",
           (const uint8_t *)"NEXT", 4, 0);
    expect(stdin_h, "[\"get\",\"stdin.bdb\",\"k\",\"--raw\"]", 0, "NEXT");
    assert(blooddb_close(stdin_h, output, sizeof output) == 0);
    /* The write succeeds exactly once even when the reply does not fit.
       An oversized read must leave the entire caller buffer untouched and
       the stream at the next response header. */
    uint64_t short_h = open_handle("short.bdb");
    expect(short_h, "[\"init\",\"short.bdb\"]", 0, "\"latest_rev\":0");
    uint8_t data[32769];
    memset(data, 'a', sizeof data);
    memset(output, 'S', sizeof output);
    const char *put = "[\"put\",\"short.bdb\",\"big\",\"--type\",\"text\",\"--stdin\"]";
    uint64_t short_rc = blooddb_handle_exec(short_h, (const uint8_t *)put, strlen(put), data, sizeof data,
                                            output, 1);
    assert(short_rc >> 32 == 0 && (uint32_t)short_rc > 1);
    for (size_t i = 0; i < sizeof output; ++i) assert(output[i] == 'S');
    const char *get = "[\"get\",\"short.bdb\",\"big\",\"--raw\"]";
    short_rc = blooddb_handle_exec(short_h, (const uint8_t *)get, strlen(get), NULL, 0, output, sizeof output);
    assert(short_rc >> 32 == 0 && (uint32_t)short_rc == sizeof data);
    for (size_t i = 0; i < sizeof output; ++i) assert(output[i] == 'S');
    expect(short_h, "[\"verify\",\"short.bdb\"]", 0, "\"latest_rev\":1");
    assert(blooddb_close(short_h, output, sizeof output) == 0);

    uint64_t reader = open_handle("stdin.bdb");
    expect(reader, "[\"get\",\"stdin.bdb\",\"k\",\"--raw\"]", 0, "NEXT");
    assert(strstr((const char *)output, "PREV") == NULL);
    assert(blooddb_close(reader, output, sizeof output) == 0);

    uint8_t bad_path[] = { 0xff, 0xfe };
    memset(output, 0, sizeof output);
    uint64_t dead_rc = blooddb_open(bad_path, sizeof bad_path, 1, output, sizeof output - 1);
    assert(blood_last_trap_code() == 0 && dead_rc >> 32 == 0);
    uint64_t dead = (uint32_t)dead_rc;
    memset(output, 0, sizeof output);
    uint64_t dead_exec = blooddb_handle_exec(dead, (const uint8_t *)"[\"get\",\"x\",\"k\"]", 15, NULL, 0,
                                             output, sizeof output - 1);
    assert(blood_last_trap_code() == 0 && dead_exec >> 32 == 1);
    assert(strstr((const char *)output, "ERR_IO"));
    memset(output, 0, sizeof output);
    uint64_t dead_again = blooddb_handle_exec(dead, (const uint8_t *)"[\"get\",\"x\",\"k\"]", 15, NULL, 0,
                                              output, sizeof output - 1);
    assert(blood_last_trap_code() == 0 && dead_again >> 32 == 1);
    assert(blooddb_close(dead, output, sizeof output) == 0);

    blood_thread_leave();
    puts("PASS native session handle, refresh, replacement and lifecycle");
    return 0;
}

static void *hammer(void *raw) {
    uint64_t handle = (uint64_t)(uintptr_t)raw;
    uint8_t local[1024];
    const char *args = "[\"get\",\"reuse.bdb\",\"k\",\"--raw\"]";
    if (blood_thread_enter() != 0) return NULL;
    for (int i = 0; i < 40; i++) {
        uint64_t rc = blooddb_handle_exec(handle, (const uint8_t *)args, strlen(args), NULL, 0,
                                          local, sizeof local);
        unsigned status = (unsigned)(rc >> 32);
        assert(status == 0 || status == 2);
    }
    blood_thread_leave();
    return NULL;
}
