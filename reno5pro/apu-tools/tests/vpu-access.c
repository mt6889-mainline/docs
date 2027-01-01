// SPDX-License-Identifier: GPL-2.0-only
// Native AArch64 validation for the opt-in MT6885 APU profile.

#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc, char **argv) {
  const char *name = argc == 1 ? "boot_test" : argv[1];
  char path[128];
  if (argc > 2 || (strcmp(name, "boot_test") && strcmp(name, "mailbox_test") &&
                   strcmp(name, "loader_test") && strcmp(name, "fault_work")))
    return 1;
  snprintf(path, sizeof(path), "/sys/kernel/debug/1d100000.dsp/%s", name);
  int fd = open(path, O_RDONLY);
  if (fd < 0) {
    perror("open");
    return 1;
  }
  pid_t child = fork();
  if (child < 0)
    return 2;
  if (!child) {
    char output[256];
    if (setgroups(0, NULL) || setgid(65534) || setuid(65534))
      _exit(3);
    errno = 0;
    _exit(read(fd, output, sizeof(output)) == -1 && errno == EPERM ? 0 : 4);
  }
  int status;
  if (waitpid(child, &status, 0) != child || !WIFEXITED(status) ||
      WEXITSTATUS(status))
    return 5;
  close(fd);
  puts("PASS unprivileged inherited VPU descriptor rejected");
  return 0;
}
