// SPDX-License-Identifier: GPL-2.0-only
// Native AArch64 validation for the opt-in MT6885 APU profile.

#include "mt6885-apu.h"
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
_Static_assert(sizeof(struct mt6885_apu_model_run) == 64, "request size");
_Static_assert(offsetof(struct mt6885_apu_model_run, input) == 8,
               "input offset");
_Static_assert(offsetof(struct mt6885_apu_model_run, output) == 16,
               "output offset");
_Static_assert(offsetof(struct mt6885_apu_model_run, elapsed_ns) == 32,
               "time offset");
_Static_assert(offsetof(struct mt6885_apu_model_run, reserved) == 48,
               "reserved offset");
_Static_assert(MT6885_APU_RUN_FIXED_MODEL == 0xc040b705UL, "ioctl number");
static unsigned checks;
static void require(int condition, const char *message) {
  if (!condition) {
    fprintf(stderr, "FAIL %s errno=%d\n", message, errno);
    exit(1);
  }
  checks++;
}
static struct mt6885_apu_model_run make_request(void *in, void *out) {
  struct mt6885_apu_model_run request = {
      .model_id = MT6885_APU_MODEL_PORTRAIT,
      .input = (uintptr_t)in,
      .output = (uintptr_t)out,
      .input_bytes = MT6885_APU_MODEL_INPUT_BYTES,
      .output_bytes = MT6885_APU_MODEL_OUTPUT_BYTES,
  };
  return request;
}
static void rejected(int fd, struct mt6885_apu_model_run *request, int error,
                     const char *name) {
  errno = 0;
  require(ioctl(fd, MT6885_APU_RUN_FIXED_MODEL, request) == -1 &&
              errno == error,
          name);
}
static void suspended(void) {
  char state[32] = {0};
  int fd = open(
      "/sys/bus/platform/devices/19036000.accelerator/power/runtime_status",
      O_RDONLY);
  require(fd >= 0 && read(fd, state, sizeof(state) - 1) > 0 &&
              !strcmp(state, "suspended\n"),
          "runtime suspend");
  close(fd);
}
int main(void) {
  int fd = open("/dev/apusys", O_RDONLY);
  require(fd >= 0, "open");
  unsigned char *input = calloc(1, MT6885_APU_MODEL_INPUT_BYTES);
  unsigned char *output = malloc(MT6885_APU_MODEL_OUTPUT_BYTES);
  unsigned char *first = malloc(MT6885_APU_MODEL_OUTPUT_BYTES);
  require(input && output && first, "allocations");
  struct mt6885_apu_info info;
  require(ioctl(fd, MT6885_APU_GET_INFO, &info) == 0 &&
              (info.capabilities & MT6885_APU_CAP_FIXED_MODEL) &&
              !(info.capabilities & MT6885_APU_CAP_INFERENCE),
          "bounded capability");
  struct mt6885_apu_model_run request = make_request(input, output);
  request.flags = 1;
  rejected(fd, &request, EINVAL, "unknown flags");
  request = make_request(input, output);
  request.model_id = 0;
  rejected(fd, &request, EINVAL, "zero model");
  request.model_id = 3;
  rejected(fd, &request, EINVAL, "unknown model");
  request = make_request(input, output);
  request.input_bytes--;
  rejected(fd, &request, EINVAL, "input length");
  request = make_request(input, output);
  request.output_bytes++;
  rejected(fd, &request, EINVAL, "output length");
  request = make_request(input, output);
  request.elapsed_ns = 1;
  rejected(fd, &request, EINVAL, "initial timestamp");
  request = make_request(input, output);
  request.completed_id = 1;
  rejected(fd, &request, EINVAL, "initial ID");
  request = make_request(input, output);
  request.interrupts = 1;
  rejected(fd, &request, EINVAL, "initial IRQ count");
  for (unsigned i = 0; i < 4; i++) {
    request = make_request(input, output);
    request.reserved[i] = 1;
    rejected(fd, &request, EINVAL, "reserved field");
  }
  request = make_request(input, output);
  request.input = 0;
  rejected(fd, &request, EFAULT, "null input");
  request = make_request(input, output);
  request.output = UINT64_MAX;
  rejected(fd, &request, EFAULT, "output range");
  request = make_request(input, output);
  request.input = 1;
  rejected(fd, &request, EFAULT, "unmapped input");
  rejected(fd, NULL, EFAULT, "unmapped request");
  request = make_request(input, output);
  require(ioctl(fd, MT6885_APU_RUN_FIXED_MODEL ^ (1UL << 16), &request) == -1 &&
              errno == ENOTTY,
          "wrong ioctl size");
  suspended();
  /* The kernel must free and suspend normally after a completed DMA with
   * EFAULT. */
  request = make_request(input, output);
  request.output = 1;
  rejected(fd, &request, EFAULT, "unmapped output after completion");
  suspended();
  request = make_request(input, output);
  require(ioctl(fd, MT6885_APU_RUN_FIXED_MODEL, &request) == 0 &&
              request.completed_id == 73 && request.interrupts == 1 &&
              request.elapsed_ns > 0,
          "successful completion after faults");
  memcpy(first, output, MT6885_APU_MODEL_OUTPUT_BYTES);
  suspended();
  /* Input is copied before output, including overlapping user buffers. */
  request = make_request(input, input);
  require(ioctl(fd, MT6885_APU_RUN_FIXED_MODEL, &request) == 0 &&
              !memcmp(first, input, MT6885_APU_MODEL_OUTPUT_BYTES),
          "overlapping user buffers");
  memset(input, 0, MT6885_APU_MODEL_INPUT_BYTES);
  pid_t child = fork();
  require(child >= 0, "fork permission check");
  if (!child) {
    if (setgroups(0, NULL) || setgid(65534) || setuid(65534))
      _exit(2);
    request = make_request(input, output);
    errno = 0;
    _exit(ioctl(fd, MT6885_APU_RUN_FIXED_MODEL, &request) == -1 &&
                  errno == EPERM
              ? 0
              : 3);
  }
  int status;
  require(waitpid(child, &status, 0) == child && WIFEXITED(status) &&
              WEXITSTATUS(status) == 0,
          "inherited descriptor rejects unprivileged ioctl");
  /* Independent processes are serialized and retain exact output through PM
   * cycles. */
  child = fork();
  require(child >= 0, "fork concurrent test");
  for (unsigned i = 0; i < 5; i++) {
    request = make_request(input, output);
    if (ioctl(fd, MT6885_APU_RUN_FIXED_MODEL, &request) ||
        memcmp(first, output, MT6885_APU_MODEL_OUTPUT_BYTES)) {
      if (!child)
        _exit(4);
      require(0, "concurrent result");
    }
  }
  if (!child)
    _exit(0);
  require(waitpid(child, &status, 0) == child && WIFEXITED(status) &&
              WEXITSTATUS(status) == 0,
          "concurrent callers");
  suspended();
  printf(
      "PASS %u native ABI, error recovery, permission and concurrency checks\n",
      checks);
  close(fd);
  free(input);
  free(output);
  free(first);
  return 0;
}
