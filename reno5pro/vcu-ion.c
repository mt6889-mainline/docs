// SPDX-License-Identifier: GPL-2.0-only
/* ARM32 adapter for the CPH2201 vpud service's private ION work buffers. */
#include <errno.h>
#include <fcntl.h>
#include <linux/mtk-vcu.h>
#include <linux/videodev2.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

/* Each client owns a separate VCU file and its own set of coherent buffers.
 * Shares are private mmap selectors. They are never exported as dma-bufs.
 */
struct buffer {
	int client;
	int share;
	int source;
	struct mtk_vcu_memory mem;
};

static struct buffer pool[512];
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static struct buffer *lookup(int client, unsigned int handle)
{
	if (!handle || handle > sizeof(pool) / sizeof(*pool))
		return NULL;
	struct buffer *b = &pool[handle - 1];

	return b->mem.len && b->client == client ? b : NULL;
}

int mt_ion_open(const char *name)
{
	return open("/dev/vcu", O_RDWR | O_CLOEXEC);
}

int mt_ion_close(int client)
{
	pthread_mutex_lock(&lock);
	for (unsigned int i = 0; i < sizeof(pool) / sizeof(*pool); i++) {
		struct buffer *b = &pool[i];

		if (b->mem.len && b->client == client) {
			if (b->share >= 0)
				close(b->share);
			*b = (struct buffer){};
		}
	}
	int ret = close(client);
	pthread_mutex_unlock(&lock);
	return ret;
}

int ion_alloc(int client, size_t size, size_t align, unsigned int heaps,
	      unsigned int flags, int *handle)
{
	struct mtk_vcu_memory mem = { .len = size };
	int ret = -ENOSPC;

	if (!handle || !size || align > (size_t)getpagesize() || (align & (align - 1)))
		return -EINVAL;
	/* Camera heap, with the optional cached and explicit sync flags. */
	if (heaps != 0x1000 || (flags & ~3U))
		return -EOPNOTSUPP;
	pthread_mutex_lock(&lock);
	for (unsigned int i = 0; i < sizeof(pool) / sizeof(*pool); i++) {
		if (pool[i].mem.len)
			continue;
		if (ioctl(client, MTK_VCU_MVA_ALLOC, &mem)) {
			ret = -errno;
			break;
		}
		pool[i] = (struct buffer){ client, -1, client, mem };
		*handle = i + 1;
		ret = 0;
		break;
	}
	pthread_mutex_unlock(&lock);
	return ret;
}

int ion_alloc_camera(int client, size_t size, size_t align, unsigned int flags, int *handle)
{
	return ion_alloc(client, size, align, 0x1000, flags, handle);
}

/* Only these boot-time test fixtures may be imported. The service holds the
 * original VCU file descriptions until exit, including after ion_free().
 */
static struct mtk_vcu_test_buffer fixtures[4] = {
	[0 ... 3] = { .fd = -1 },
};

static int register_fixture(unsigned int role, const char *path, uint32_t fourcc)
{
	struct mtk_vcu_test_buffer buf = { .mem.len = 65536, .role = role, .fourcc = fourcc };
	int ret;

	if (role == MTK_VCU_TEST_LUMA || role == MTK_VCU_TEST_CHROMA)
		buf.mem.len = role == MTK_VCU_TEST_LUMA ? 320 * 256 : 320 * 128;
	buf.fd = mt_ion_open("test");
	if (buf.fd < 0)
		return -errno;
	if (ioctl(buf.fd, MTK_VCU_MVA_ALLOC, &buf.mem)) {
		ret = -errno;
		goto fail;
	}
	if (role != MTK_VCU_TEST_OUTPUT) {
		int input = path ? open(path, O_RDONLY | O_CLOEXEC) : -1;
		if (path && input < 0) {
			ret = -errno;
			goto fail;
		}
		void *data = mmap64(NULL, buf.mem.len, PROT_READ | PROT_WRITE, MAP_SHARED,
				    buf.fd, MTK_VCU_MVA_BASE + buf.mem.iova);
		if (data == MAP_FAILED) {
			ret = -errno;
			if (input >= 0)
				close(input);
			goto fail;
		}
		ssize_t n = buf.mem.len;
		if (path) {
			n = read(input, data, buf.mem.len);
			close(input);
		} else {
			/* Limited-range gray NV12, with separate Y and UV planes. */
			memset(data, role == MTK_VCU_TEST_LUMA ? 126 : 128, buf.mem.len);
		}
		munmap(data, buf.mem.len);
		if (n <= 0 || (path && n >= (ssize_t)buf.mem.len)) {
			ret = -EINVAL;
			goto fail;
		}
		buf.bytesused = n;
		if (ioctl(buf.fd, MTK_VCU_CACHE_FLUSH, &buf.mem)) {
			ret = -errno;
			goto fail;
		}
	}
	if (ioctl(buf.fd, MTK_VCU_TEST_BUFFER, &buf)) {
		ret = -errno;
		goto fail;
	}
	fixtures[role] = buf;
	return 0;
fail:
	close(buf.fd);
	return ret;
}

__attribute__((constructor)) static void prepare_fixtures(void)
{
	if (!getenv("VCU_TEST_HEADERS"))
		return;
	const char *codec = getenv("VCU_TEST_CODEC");
	const char *input = "/vendor/etc/vcu-test.264";
	uint32_t fourcc = 0;

	if (codec && !strcmp(codec, "hevc")) {
		input = "/vendor/etc/vcu-test.hevc";
		fourcc = V4L2_PIX_FMT_HEVC;
	} else if (codec && !strcmp(codec, "vp9")) {
		input = "/vendor/etc/vcu-test.vp9";
		fourcc = V4L2_PIX_FMT_VP9;
	} else if (codec && strcmp(codec, "h264")) {
		_exit(1);
	}
	int ret = register_fixture(MTK_VCU_TEST_INPUT, input, fourcc);
	if (!ret && fourcc != V4L2_PIX_FMT_VP9)
		ret = register_fixture(MTK_VCU_TEST_OUTPUT, NULL, 0);
	if (!ret && fourcc != V4L2_PIX_FMT_VP9 && getenv("VCU_INSPECT_NV12")) {
		ret = register_fixture(MTK_VCU_TEST_LUMA, NULL, 0);
		if (!ret)
			ret = register_fixture(MTK_VCU_TEST_CHROMA, NULL, 0);
	}
	if (ret) {
		fprintf(stderr, "VCU test setup failed (%d)\n", ret);
		_exit(1);
	}
}

int ion_import(int client, int fd, int *handle)
{
	int ret = -ENOSPC;
	const struct mtk_vcu_test_buffer *buf;

	if (fd < 0 || !handle)
		return -EINVAL;
	buf = NULL;
	for (unsigned int i = 0; i < sizeof(fixtures) / sizeof(*fixtures); i++) {
		if (fd == fixtures[i].fd) {
			buf = &fixtures[i];
			break;
		}
	}
	if (!buf)
		return -EBADF;
	pthread_mutex_lock(&lock);
	for (unsigned int i = 0; i < sizeof(pool) / sizeof(*pool); i++) {
		if (pool[i].mem.len)
			continue;
		pool[i] = (struct buffer){ client, -1, fd, buf->mem };
		*handle = i + 1;
		ret = 0;
		break;
	}
	pthread_mutex_unlock(&lock);
	return ret;
}

int ion_share(int client, int handle, int *fd)
{
	int ret = -EINVAL;

	pthread_mutex_lock(&lock);
	struct buffer *b = lookup(client, handle);
	if (b && fd && b->share < 0) {
		b->share = fcntl(b->source, F_DUPFD_CLOEXEC, 3);
		if (b->share < 0)
			ret = -errno;
		else {
			*fd = b->share;
			ret = 0;
		}
	}
	pthread_mutex_unlock(&lock);
	return ret;
}

int ion_share_close(int client, int fd)
{
	int ret = -EBADF;

	pthread_mutex_lock(&lock);
	for (unsigned int i = 0; i < sizeof(pool) / sizeof(*pool); i++) {
		struct buffer *b = &pool[i];

		if (fd >= 0 && b->mem.len && b->client == client && b->share == fd) {
			b->share = -1;
			ret = close(fd);
			if (!b->mem.tag)
				*b = (struct buffer){};
			break;
		}
	}
	pthread_mutex_unlock(&lock);
	return ret;
}

int ion_free(int client, int handle)
{
	int ret = -EINVAL;

	pthread_mutex_lock(&lock);
	struct buffer *b = lookup(client, handle);
	if (b && b->mem.tag) {
		if (b->source == client && ioctl(client, MTK_VCU_MVA_FREE, &b->mem))
			ret = -errno;
		else {
			b->mem.tag = 0;
			if (b->share < 0)
				*b = (struct buffer){};
			ret = 0;
		}
	}
	pthread_mutex_unlock(&lock);
	return ret;
}

void *ion_mmap(int client, void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
	void *mapping = MAP_FAILED;

	errno = EINVAL;
	if (fd < 0 || off || flags != MAP_SHARED || (prot & ~(PROT_READ | PROT_WRITE)))
		return MAP_FAILED;
	pthread_mutex_lock(&lock);
	for (unsigned int i = 0; i < sizeof(pool) / sizeof(*pool); i++) {
		const struct buffer *b = &pool[i];

		if (b->mem.tag && b->client == client && b->share == fd && len <= b->mem.len) {
			mapping = mmap64(addr, len, prot, flags, fd, MTK_VCU_MVA_BASE + b->mem.iova);
			break;
		}
	}
	pthread_mutex_unlock(&lock);
	return mapping;
}

/* MT6885 ION_MM_GET_IOVA and ION_SYS_CACHE_SYNC, ARM EABI layout. */
struct ion_request {
	uint32_t op, pad, handle;
	union {
		struct {
			uint32_t port, secure, coherent, start, end;
			uint64_t address;
			uint32_t len;
		} __attribute__((packed)) mm;
		struct {
			uint32_t va, len, type;
		} sync;
	};
};

_Static_assert(__builtin_offsetof(struct ion_request, mm.address) == 32, "ION address");
_Static_assert(__builtin_offsetof(struct ion_request, sync.type) == 20, "ION cache op");
_Static_assert(sizeof(struct mtk_vcu_memory) == 32, "VCU buffer");

int ion_custom_ioctl(int client, unsigned int group, struct ion_request *req)
{
	int ret = -EOPNOTSUPP;

	if (!req)
		return -EINVAL;
	pthread_mutex_lock(&lock);
	struct buffer *b = lookup(client, req->handle);
	if (!b || !b->mem.tag) {
		ret = -ENOENT;
	} else if (group == 1 && req->op == 8 && !req->mm.secure && !req->mm.start &&
		   !req->mm.end && (req->mm.port == 0x80 || req->mm.port == 0xe4)) {
		req->mm.address = b->mem.iova;
		req->mm.len = b->mem.len;
		ret = 0;
	} else if (group == 0 && req->op == 0 && req->sync.type <= 2 &&
		   req->sync.len <= b->mem.len) {
		/* Coherent memory. Order accesses for clean, invalidate or both. */
		ret = 0;
		if (req->sync.type != 1 && ioctl(b->source, MTK_VCU_CACHE_FLUSH, &b->mem))
			ret = -errno;
		if (!ret && req->sync.type && ioctl(b->source, MTK_VCU_CACHE_INVALIDATE, &b->mem))
			ret = -errno;
	}
	pthread_mutex_unlock(&lock);
	return ret;
}
