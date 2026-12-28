// SPDX-License-Identifier: GPL-2.0-only
/* Encode NV12 frames from a pattern generator or stdin as Annex B H.264 or HEVC. */
#include <nolibc.h>
#include <linux/videodev2.h>
#include <poll.h>

#define WIDTH 320
#define HEIGHT 256
#define PIXELS (WIDTH * HEIGHT)
#define RAW (PIXELS * 3 / 2)
#define OUTPUT V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE
#define CAPTURE V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE

struct queue {
	struct v4l2_buffer buf;
	struct v4l2_plane plane;
	uint8_t *map;
};

static void fail(const char *what, int error)
{
	char msg[128];

	snprintf(msg, sizeof(msg), "mt6885-venc %s failed, errno %d\n", what, error);
	write(2, msg, strlen(msg));
	exit(1);
}

static void command(int fd, unsigned long cmd, void *data, const char *what)
{
	if (ioctl(fd, cmd, data) < 0)
		fail(what, errno);
}

static int open_encoder(void)
{
	struct v4l2_capability cap;
	char path[64], name[32];

	for (int i = 0; i < VIDEO_MAX_FRAME; i++) {
		snprintf(path, sizeof(path), "/sys/class/video4linux/video%d/name", i);
		int fd = open(path, O_RDONLY);
		if (fd < 0)
			continue;
		int n = read(fd, name, sizeof(name));
		close(fd);
		if (n != sizeof("mt6885-venc") || memcmp(name, "mt6885-venc\n", n))
			continue;
		snprintf(path, sizeof(path), "/dev/video%d", i);
		fd = open(path, O_RDWR | O_NONBLOCK);
		if (fd < 0)
			continue;
		if (!ioctl(fd, VIDIOC_QUERYCAP, &cap) && !strcmp((char *)cap.driver, "mt6885-venc") &&
		    (cap.device_caps & V4L2_CAP_VIDEO_M2M_MPLANE) && (cap.device_caps & V4L2_CAP_STREAMING))
			return fd;
		close(fd);
	}
	fail("device", ENODEV);
	return -1;
}

static void setup(int fd, struct queue *q, unsigned int type, unsigned int format)
{
	struct v4l2_format fmt = { .type = type };
	struct v4l2_pix_format_mplane *pix = &fmt.fmt.pix_mp;
	struct v4l2_requestbuffers req = { .type = type, .count = 1, .memory = V4L2_MEMORY_MMAP };

	pix->width = WIDTH;
	pix->height = HEIGHT;
	pix->pixelformat = format;
	pix->field = V4L2_FIELD_NONE;
	command(fd, VIDIOC_S_FMT, &fmt, "S_FMT");
	if (pix->pixelformat != format || pix->num_planes != 1 || pix->width != WIDTH ||
	    pix->height != HEIGHT || (type == OUTPUT && pix->plane_fmt[0].bytesperline != WIDTH))
		fail("format", EPROTO);
	command(fd, VIDIOC_REQBUFS, &req, "REQBUFS");
	q->buf.type = type;
	q->buf.memory = V4L2_MEMORY_MMAP;
	q->buf.length = 1;
	q->buf.m.planes = &q->plane;
	command(fd, VIDIOC_QUERYBUF, &q->buf, "QUERYBUF");
	if (q->plane.length < (type == OUTPUT ? RAW : 65536))
		fail("plane", ENOSPC);
	q->map = mmap(NULL, q->plane.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd,
		      q->plane.m.mem_offset);
	if (q->map == MAP_FAILED)
		fail("mmap", errno);
}

static void invalid_buffers(int fd, struct queue *src)
{
	struct v4l2_format fmt = { .type = OUTPUT };

	if (ioctl(fd, VIDIOC_S_FMT, &fmt) != -1 || errno != EBUSY)
		fail("busy format change", EPROTO);
	src->plane.bytesused = RAW - 1;
	if (ioctl(fd, VIDIOC_QBUF, &src->buf) != -1 || errno != EINVAL)
		fail("short input accepted", EPROTO);
}

static void dequeue(int fd, struct queue *q, short event, unsigned int frame)
{
	struct pollfd p = { .fd = fd, .events = event };
	int ret = poll(&p, 1, 2000);

	if (ret <= 0)
		fail("poll", ret ? errno : ETIMEDOUT);
	command(fd, VIDIOC_DQBUF, &q->buf, "DQBUF");
	if ((q->buf.flags & V4L2_BUF_FLAG_ERROR) || q->buf.sequence != frame)
		fail("frame or sequence", EIO);
}

static void drain(int fd, struct queue *dst, unsigned int frames)
{
	struct v4l2_encoder_cmd cmd = { .cmd = V4L2_ENC_CMD_STOP };
	struct v4l2_event event;

	command(fd, VIDIOC_ENCODER_CMD, &cmd, "STOP");
	dst->buf.flags = 0;
	dst->plane.bytesused = 0;
	command(fd, VIDIOC_QBUF, &dst->buf, "drain QBUF");
	dequeue(fd, dst, POLLIN, frames);
	if (!(dst->buf.flags & V4L2_BUF_FLAG_LAST) || dst->plane.bytesused)
		fail("drain LAST", EPROTO);
	command(fd, VIDIOC_DQEVENT, &event, "EOS");
	if (event.type != V4L2_EVENT_EOS)
		fail("drain event", EPROTO);
	cmd.cmd = V4L2_ENC_CMD_START;
	command(fd, VIDIOC_ENCODER_CMD, &cmd, "START");
}

static void fill_frame(uint8_t *dst, int frame, int from_stdin)
{
	if (!from_stdin) {
		memset(dst, frame & 1 ? 208 : 48, PIXELS / 2);
		memset(dst + PIXELS / 2, frame & 1 ? 48 : 208, PIXELS / 2);
		memset(dst + PIXELS, 128, PIXELS / 2);
		return;
	}

	for (size_t pos = 0; pos < RAW;) {
		ssize_t n = read(0, dst + pos, RAW - pos);

		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
			fail("read NV12 frame", n ? errno : ENODATA);
		pos += n;
	}
}

int main(int argc, char **argv)
{
	struct queue src = {}, dst = {};
	struct v4l2_event_subscription sub = { .type = V4L2_EVENT_EOS };
	int frames = 2;
	int hevc = argc >= 3 && !strcmp(argv[2], "hevc");
	int from_stdin = argc == 4 && !strcmp(argv[3], "--stdin");
	unsigned int codec = hevc ? V4L2_PIX_FMT_HEVC : V4L2_PIX_FMT_H264;
	struct v4l2_format fmt = { .type = CAPTURE };
	struct winsize ws;
	int fd;

	if (argc >= 2) {
		frames = 0;
		for (const char *p = argv[1]; *p; p++) {
			if (*p < '0' || *p > '9')
				fail("frame count", EINVAL);
			frames = frames * 10 + (*p - '0');
			if (frames > 300)
				fail("frame count", EINVAL);
		}
	}
	if (argc > 4 || (argc == 4 && !from_stdin) ||
	    (argc >= 3 && !hevc && strcmp(argv[2], "h264")) || frames < 1 ||
	    !ioctl(1, TIOCGWINSZ, &ws) || (from_stdin && !ioctl(0, TIOCGWINSZ, &ws)))
		fail("usage: test-venc [1..300 [h264|hevc [--stdin]]] >stream", EINVAL);
	fd = open_encoder();
	setup(fd, &dst, CAPTURE, codec);
	setup(fd, &src, OUTPUT, V4L2_PIX_FMT_NV12);
	command(fd, VIDIOC_G_FMT, &fmt, "capture G_FMT");
	if (fmt.fmt.pix_mp.pixelformat != codec)
		fail("capture format changed", EPROTO);
	invalid_buffers(fd, &src);
	command(fd, VIDIOC_SUBSCRIBE_EVENT, &sub, "subscribe EOS");
	for (int i = 0; i < frames; i++) {
		int sec = 1 + i / 30;
		int usec = (i % 30) * 1000000 / 30;

		fill_frame(src.map, i, from_stdin);
		src.plane.bytesused = RAW;
		dst.plane.bytesused = 0;
		src.buf.flags = dst.buf.flags = 0;
		src.buf.timestamp.tv_sec = sec;
		src.buf.timestamp.tv_usec = usec;
		command(fd, VIDIOC_QBUF, &dst.buf, "capture QBUF");
		command(fd, VIDIOC_QBUF, &src.buf, "output QBUF");
		if (!i) {
			command(fd, VIDIOC_STREAMON, &dst.buf.type, "capture STREAMON");
			command(fd, VIDIOC_STREAMON, &src.buf.type, "output STREAMON");
		}
		dequeue(fd, &dst, POLLIN, i);
		dequeue(fd, &src, POLLOUT, i);
		unsigned int n = dst.plane.bytesused;
		if (n < (hevc ? 85 : 35) || n > dst.plane.length ||
		    dst.buf.timestamp.tv_sec != sec || dst.buf.timestamp.tv_usec != usec ||
		    !(dst.buf.flags & V4L2_BUF_FLAG_KEYFRAME) || memcmp(dst.map, "\0\0\0\1", 4) ||
		    dst.map[4] != (hevc ? 0x40 : 0x67))
			fail("bitstream", EPROTO);
		for (unsigned int pos = 0; pos < n;) {
			ssize_t len = write(1, dst.map + pos, n - pos);
			if (len < 0 && errno == EINTR)
				continue;
			if (len <= 0)
				fail("write", len ? errno : EIO);
			pos += len;
		}
	}
	drain(fd, &dst, frames);
	command(fd, VIDIOC_STREAMOFF, &src.buf.type, "output STREAMOFF");
	command(fd, VIDIOC_STREAMOFF, &dst.buf.type, "capture STREAMOFF");
	munmap(src.map, src.plane.length);
	munmap(dst.map, dst.plane.length);
	close(fd);
	return 0;
}
