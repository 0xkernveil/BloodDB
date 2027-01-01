/* Run in an empty temporary directory with no blooddb executable on PATH. */
#include "blooddb.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint8_t output[8192];

static uint32_t run(const char *args, const void *input, size_t n, unsigned expected) {
    memset(output, 0, sizeof output);
    uint64_t rc = blooddb_exec((const uint8_t *)args, strlen(args), input, n, 0, output, sizeof output - 1);
    if (blood_last_trap_code() || rc >> 32 != expected) {
        fprintf(stderr, "command %s returned %llu, trap %d, output %.180s\n",
                args, (unsigned long long)rc, blood_last_trap_code(), (const char *)output);
        assert(0);
    }
    assert((uint32_t)rc < sizeof output);
    return (uint32_t)rc;
}

static void expect(const char *args, unsigned status, const char *part) {
    run(args, NULL, 0, status);
    assert(strstr((const char *)output, part));
}

int main(void) {
    assert(blood_thread_enter() == 0);
    expect("[\"init\",\"ffi.bdb\"]", 0, "\"latest_rev\":0");
    expect("[\"init\",\"ffi.bdb\"]", 2, "ERR_ALREADY_EXISTS");
    expect("[\"put\",\"ffi.bdb\",\"task\",\"{\\\"n\\\":1.2300}\"]", 0, "\"rev\":1");
    expect("[\"snapshot\",\"ffi.bdb\",\"create\",\"backup\"]", 0, "\"rev\":1");
    expect("[\"branch\",\"ffi.bdb\",\"create\",\"work\"]", 0, "\"rev\":1");
    const uint8_t data[] = {0, 0xff, 0, 1, 0x80};
    run("[\"put\",\"ffi.bdb\",\"task\",\"--type\",\"bytes\",\"--stdin\",\"--branch\",\"work\"]",
        data, sizeof data, 0);
    expect("[\"get-many\",\"ffi.bdb\",\"--branches\",\"main,work\",\"--keys\",\"task,absent\"]",
           0, "\"kind\":\"json\",\"doc\":{\"n\":1.2300}");
    assert(strstr((const char *)output, "\"kind\":\"bytes\",\"base64\":\"AP8AAYA=\""));
    assert(strstr((const char *)output, "\"key\":\"absent\",\"found\":false}"));
    expect("[\"get-many\",\"ffi.bdb\",\"--branches-prefix\",\"wor\",\"--keys\",\"task\"]",
           0, "\"branch\":\"work\",\"commit\":4");
    expect("[\"get-many\",\"ffi.bdb\",\"--branches\",\"unknown\",\"--keys\",\"task\"]",
           3, "ERR_NOT_FOUND");
    expect("[\"get-many\",\"ffi.bdb\",\"--branches\",\"main\",\"--keys\",\"a\\u0000b\"]",
           2, "ERR_INVALID_ARG");
    expect("[\"changes\",\"ffi.bdb\",\"--branch\",\"work\",\"--since\",\"1\"]", 0, "\"cursor\":4");
    uint8_t bundle[sizeof output];
    uint32_t len = run("[\"bundle-create\",\"ffi.bdb\",\"work\"]", NULL, 0, 0);
    memcpy(bundle, output, len);
    run("[\"bundle-inspect\",\"unused.bdb\"]", bundle, len, 0);
    assert(strstr((const char *)output, "\"bytes\":1"));
    run("[\"bundle-apply\",\"ffi.bdb\",\"--dry-run\"]", bundle, len, 0);
    assert(strstr((const char *)output, "\"dry_run\":true"));
    expect("[\"merge\",\"ffi.bdb\",\"work\"]", 0, "\"changes\":1");
    uint32_t n = run("[\"get\",\"ffi.bdb\",\"task\",\"--raw\"]", NULL, 0, 0);
    assert(n == sizeof data && memcmp(data, output, n) == 0);
    expect("[\"get\",\"ffi.bdb\",\"task\",\"--snapshot\",\"backup\"]", 0, "1.2300");
    expect("[\"get\",\"ffi.bdb\",\"missing\"]", 3, "ERR_NOT_FOUND");
    expect("[\"verify\",\"ffi.bdb\"]", 0, "\"ok\":true");
    const char *query = "[\"get\",\"ffi.bdb\",\"task\",\"--raw\"]";
    uint8_t small[] = {0x45};
    uint64_t count = blooddb_exec((const uint8_t *)query, strlen(query), NULL, 0, 1, small, sizeof small);
    assert(count == sizeof data && small[0] == 0x45);
    expect("[]", 2, "ERR_INVALID_ARG");
    expect("[\"init\",\"memory.bdb\",\"--memory\"]", 0, "\"latest_rev\":0");
    const float vec[] = {0.25f, -0.5f, 0.25f, 0.5f};
    run("[\"vector\",\"memory.bdb\",\"put\",\"v\",\"--f32le\"]", vec, sizeof vec, 0);
    expect("[\"vector\",\"memory.bdb\",\"search\",\"--id\",\"v\"]", 0, "\"score\":1");
    expect("[\"edge\",\"memory.bdb\",\"add\",\"v\",\"ref\",\"w\"]", 0, "\"rev\":2");
    expect("[\"edge\",\"memory.bdb\",\"list\",\"w\",\"--incoming\"]", 0, "\"from\":\"v\"");
    expect("[\"verify\",\"memory.bdb\"]", 0, "\"ok\":true");
    expect("[\"put\",\"memory.bdb\",\"v\",\"--type\",\"text\",\"blooddb_exec\"]", 0, "\"rev\":3");
    expect("[\"search\",\"memory.bdb\",\"--text\",\"BLOODDB_EXEC\",\"--vector\",\"[1,0,0,0]\"]",
           0, "\"text_rank\":1");
    assert(strstr((const char *)output, "\"vector_rank\":1"));
    expect("[\"search-diff\",\"memory.bdb\",\"--from\",\"rev:2\",\"--to\",\"rev:3\","
           "\"--text\",\"blooddb_exec\"]", 0, "\"entered\":1");
    const char suite[] = "{\"id\":\"q\",\"text\":\"blooddb_exec\",\"relevant\":[\"v\"]}";
    run("[\"eval\",\"memory.bdb\",\"--suite-stdin\",\"--compare\",\"rev:2\",\"rev:3\"]",
        suite, sizeof suite - 1, 0);
    assert(strstr((const char *)output, "\"delta_recall\":1"));
    expect("[\"put\",\"memory.bdb\",\"v\",\"{\\\"s\\\":\\\"token\\\",\\\"n\\\":2}\"]", 0, "\"rev\":4");
    expect("[\"put\",\"memory.bdb\",\"w\",\"{\\\"n\\\":3}\"]", 0, "\"rev\":5");
    expect("[\"context\",\"memory.bdb\",\"--text\",\"token\",\"--id\",\"v\",\"--explain\","
           "\"--where\",\"n>=2\",\"--where\",\"n<4\",\"--relation\",\"ref\"]", 0, "\"hop\":1");
    assert(strstr((const char *)output, "\"tf\":1,\"df\":1"));
    assert(strstr((const char *)output, "\"cosine\":1"));
    expect("[\"vector\",\"memory.bdb\",\"search\",\"--id\",\"v\",\"--where\",\"n<2\"]", 0, "\"hits\":[]");
    expect("[\"blame\",\"memory.bdb\",\"v\"]", 0, "\"field\":\"n\",\"rev\":4,\"commit\":4");
    blood_thread_leave();
    puts("PASS embedded native ABI, snapshot, scoped merge, raw bytes and output capacity");
    return 0;
}
