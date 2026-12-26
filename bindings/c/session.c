/* Host-side native session table. Blood 0.0.23 cannot keep engine objects
   alive across @export calls, so each handle owns a worker thread that
   caches verified state and releases the file lock between commands. */
#if defined(__APPLE__)
#define _DARWIN_C_SOURCE
#else
#define _DEFAULT_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

extern int32_t blood_thread_enter(void);
extern void blood_thread_leave(void);
extern uint32_t blooddb_session_main(const uint8_t *path_ptr, size_t path_len,
                                     uint32_t buffered, int32_t cmd_fd, int32_t res_fd);

enum {
    MAX_SESSIONS = 128,
    FRAME_LIMIT = 64 * 1024 * 1024,
    CLOSE_FRAME = 0xffffffffu,
    SLOT_BITS = 8,
    SLOT_MASK = 0xffu
};

struct session {
    int live;
    int closing;
    int poisoned;
    int in_flight;
    int sync_ready;
    uint32_t generation;
    int cmd_wr;
    int res_rd;
    pthread_t thread;
    pthread_mutex_t lock;
    pthread_cond_t idle;
};

static struct session sessions[MAX_SESSIONS];
static pthread_mutex_t table_lock = PTHREAD_MUTEX_INITIALIZER;
static uint32_t next_generation = 1;

static uint64_t pack(uint32_t status, uint32_t size) {
    return ((uint64_t)status << 32) | size;
}

static uint64_t fail_diag(uint32_t status, const char *code, const char *message,
                          uint8_t *output, size_t capacity) {
    char buf[256];
    int n = snprintf(buf, sizeof buf, "{\"error\":{\"code\":\"%s\",\"message\":\"%s\"}}", code, message);
    if (n < 0) n = 0;
    else if ((size_t)n >= sizeof buf) n = (int)sizeof buf - 1;
    if (output && (size_t)n <= capacity) memcpy(output, buf, (size_t)n);
    return pack(status, (uint32_t)n);
}

static int set_cloexec(int fd) {
    int flags = fcntl(fd, F_GETFD);
    if (flags < 0) return -1;
    return fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
}

static int prepare_socket(int fd) {
    if (set_cloexec(fd)) return -1;
#ifdef SO_NOSIGPIPE
    int one = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one)) return -1;
#endif
    return 0;
}

static int write_all(int fd, const void *buf, size_t n) {
    const uint8_t *p = buf;
    while (n) {
#ifdef MSG_NOSIGNAL
        ssize_t w = send(fd, p, n, MSG_NOSIGNAL);
#else
        ssize_t w = send(fd, p, n, 0);
#endif
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return -1;
        p += (size_t)w;
        n -= (size_t)w;
    }
    return 0;
}

static int read_all(int fd, void *buf, size_t n) {
    uint8_t *p = buf;
    while (n) {
        ssize_t r = recv(fd, p, n, 0);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return -1;
        p += (size_t)r;
        n -= (size_t)r;
    }
    return 0;
}

static int write_u32(int fd, uint32_t n) {
    uint8_t b[4] = { (uint8_t)n, (uint8_t)(n >> 8), (uint8_t)(n >> 16), (uint8_t)(n >> 24) };
    return write_all(fd, b, 4);
}

static int read_u32(int fd, uint32_t *n) {
    uint8_t b[4];
    if (read_all(fd, b, 4)) return -1;
    *n = (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
    return 0;
}

static void close_fd(int *fd) {
    if (*fd >= 0) {
        shutdown(*fd, SHUT_RDWR);
        close(*fd);
        *fd = -1;
    }
}

static void poison_locked(struct session *s) {
    s->poisoned = 1;
    close_fd(&s->cmd_wr);
    close_fd(&s->res_rd);
}

struct worker_args {
    uint8_t *path;
    size_t path_len;
    uint32_t buffered;
    int cmd_rd;
    int res_wr;
};

static void *worker_main(void *raw) {
    struct worker_args *args = raw;
    if (blood_thread_enter() == 0) {
        (void)blooddb_session_main(args->path, args->path_len, args->buffered, args->cmd_rd, args->res_wr);
        blood_thread_leave();
    }
    close(args->cmd_rd);
    close(args->res_wr);
    free(args->path);
    free(args);
    return NULL;
}

static uint32_t encode_handle(int slot, uint32_t generation) {
    return (generation << SLOT_BITS) | (uint32_t)(slot + 1);
}

static int decode_slot(uint64_t handle, uint32_t *generation) {
    uint32_t raw = (uint32_t)handle;
    uint32_t slot = raw & SLOT_MASK;
    if (handle == 0 || handle != raw || slot == 0 || slot > MAX_SESSIONS) return -1;
    *generation = raw >> SLOT_BITS;
    return (int)slot - 1;
}

static struct session *lookup_locked(uint64_t handle) {
    uint32_t generation = 0;
    int slot = decode_slot(handle, &generation);
    if (slot < 0) return NULL;
    struct session *s = &sessions[slot];
    if (!s->live || s->closing || s->generation != generation) return NULL;
    return s;
}

static uint32_t alloc_generation(void) {
    uint32_t generation = next_generation++;
    if (next_generation == 0 || (next_generation >> (32 - SLOT_BITS)) != 0) next_generation = 1;
    if (generation == 0) generation = next_generation++;
    return generation;
}

static int open_pair(int pair[2]) {
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair)) return -1;
    if (prepare_socket(pair[0]) || prepare_socket(pair[1])) {
        close(pair[0]);
        close(pair[1]);
        pair[0] = pair[1] = -1;
        return -1;
    }
    return 0;
}

uint64_t bdb_host_open(const uint8_t *path, size_t path_len, uint32_t buffered,
                       uint8_t *output, size_t capacity) {
    if (!path || path_len == 0 || path_len > 4096 || buffered > 1 || memchr(path, 0, path_len)) {
        return fail_diag(2, "ERR_INVALID_ARG", "Invalid arguments. Run blooddb --help", output, capacity);
    }
    int cmd[2] = { -1, -1 }, res[2] = { -1, -1 };
    if (open_pair(cmd) || open_pair(res)) {
        if (cmd[0] >= 0) { close(cmd[0]); close(cmd[1]); }
        if (res[0] >= 0) { close(res[0]); close(res[1]); }
        return fail_diag(1, "ERR_IO", "File, lock, sync or stream operation failed", output, capacity);
    }
    struct worker_args *args = calloc(1, sizeof *args);
    uint8_t *copy = malloc(path_len);
    if (!args || !copy) {
        free(args); free(copy);
        close(cmd[0]); close(cmd[1]); close(res[0]); close(res[1]);
        return fail_diag(1, "ERR_IO", "File, lock, sync or stream operation failed", output, capacity);
    }
    memcpy(copy, path, path_len);
    args->path = copy;
    args->path_len = path_len;
    args->buffered = buffered;
    args->cmd_rd = cmd[0];
    args->res_wr = res[1];

    pthread_mutex_lock(&table_lock);
    int slot = -1;
    for (int i = 0; i < MAX_SESSIONS; i++) {
        if (!sessions[i].live && !sessions[i].closing) { slot = i; break; }
    }
    if (slot < 0) {
        pthread_mutex_unlock(&table_lock);
        free(args); free(copy);
        close(cmd[0]); close(cmd[1]); close(res[0]); close(res[1]);
        return fail_diag(1, "ERR_IO", "File, lock, sync or stream operation failed", output, capacity);
    }
    struct session *s = &sessions[slot];
    if (!s->sync_ready) {
        pthread_mutex_init(&s->lock, NULL);
        pthread_cond_init(&s->idle, NULL);
        s->sync_ready = 1;
    }
    s->generation = alloc_generation();
    s->cmd_wr = cmd[1];
    s->res_rd = res[0];
    s->in_flight = 0;
    s->closing = 0;
    s->poisoned = 0;
    if (pthread_create(&s->thread, NULL, worker_main, args) != 0) {
        s->generation = 0;
        pthread_mutex_unlock(&table_lock);
        free(args); free(copy);
        close(cmd[0]); close(cmd[1]); close(res[0]); close(res[1]);
        return fail_diag(1, "ERR_IO", "File, lock, sync or stream operation failed", output, capacity);
    }
    s->live = 1;
    uint32_t handle = encode_handle(slot, s->generation);
    pthread_mutex_unlock(&table_lock);
    return pack(0, handle);
}

uint64_t bdb_host_exec(uint64_t handle, const uint8_t *argv, size_t argv_len,
                       const uint8_t *input, size_t input_len,
                       uint8_t *output, size_t capacity) {
    if ((!argv && argv_len) || (!input && input_len) || (!output && capacity) ||
        argv_len > FRAME_LIMIT || input_len > FRAME_LIMIT) {
        return fail_diag(2, "ERR_INVALID_ARG", "Invalid arguments. Run blooddb --help", output, capacity);
    }
    pthread_mutex_lock(&table_lock);
    struct session *s = lookup_locked(handle);
    if (!s) {
        pthread_mutex_unlock(&table_lock);
        return fail_diag(2, "ERR_INVALID_ARG", "Invalid arguments. Run blooddb --help", output, capacity);
    }
    if (s->poisoned) {
        pthread_mutex_unlock(&table_lock);
        return fail_diag(1, "ERR_IO", "File, lock, sync or stream operation failed", output, capacity);
    }
    s->in_flight++;
    pthread_mutex_unlock(&table_lock);

    pthread_mutex_lock(&s->lock);
    int io = s->poisoned || s->cmd_wr < 0 || s->res_rd < 0 ||
             write_u32(s->cmd_wr, (uint32_t)argv_len) ||
             (argv_len && write_all(s->cmd_wr, argv, argv_len)) ||
             write_u32(s->cmd_wr, (uint32_t)input_len) ||
             (input_len && write_all(s->cmd_wr, input, input_len));
    uint32_t status = 1, size = 0;
    uint8_t *payload = NULL;
    if (!io && !read_u32(s->res_rd, &status) && !read_u32(s->res_rd, &size) && size <= FRAME_LIMIT) {
        payload = size ? malloc(size) : NULL;
        if (size && !payload) io = 1;
        else if (size && read_all(s->res_rd, payload, size)) io = 1;
    } else if (!io) {
        io = 1;
    }
    if (io) poison_locked(s);
    pthread_mutex_unlock(&s->lock);

    pthread_mutex_lock(&table_lock);
    if (io) s->poisoned = 1;
    s->in_flight--;
    if (s->in_flight == 0) pthread_cond_broadcast(&s->idle);
    pthread_mutex_unlock(&table_lock);

    if (io) {
        free(payload);
        return fail_diag(1, "ERR_IO", "File, lock, sync or stream operation failed", output, capacity);
    }
    if (size <= capacity && output && size) memcpy(output, payload, size);
    free(payload);
    return pack(status, size);
}

uint64_t bdb_host_close(uint64_t handle, uint8_t *output, size_t capacity) {
    pthread_mutex_lock(&table_lock);
    struct session *s = lookup_locked(handle);
    if (!s) {
        pthread_mutex_unlock(&table_lock);
        return fail_diag(2, "ERR_INVALID_ARG", "Invalid arguments. Run blooddb --help", output, capacity);
    }
    s->closing = 1;
    while (s->in_flight > 0) pthread_cond_wait(&s->idle, &table_lock);
    s->live = 0;
    pthread_mutex_lock(&s->lock);
    if (!s->poisoned && s->cmd_wr >= 0) (void)write_u32(s->cmd_wr, CLOSE_FRAME);
    close_fd(&s->cmd_wr);
    close_fd(&s->res_rd);
    pthread_t thread = s->thread;
    pthread_mutex_unlock(&s->lock);
    pthread_mutex_unlock(&table_lock);
    pthread_join(thread, NULL);
    pthread_mutex_lock(&table_lock);
    pthread_cond_destroy(&s->idle);
    pthread_mutex_destroy(&s->lock);
    s->sync_ready = 0;
    s->closing = 0;
    s->poisoned = 0;
    s->cmd_wr = -1;
    s->res_rd = -1;
    pthread_mutex_unlock(&table_lock);
    return 0;
}
